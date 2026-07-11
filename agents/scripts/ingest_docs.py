"""
知识库离线入库脚本
- 输入：Agentic_AI/docs/*.docx
- 流程：解析 DOCX → 按章节切分 chunk → bge-large-zh-v1.5 向量化 → 写入 Milvus knowledge_base
- 字段对齐 RetrievedDoc schema（与 init_knowledge_base.py / Knowledge_Base_Agent.py 一致）：
    text / doc_title / section / doc_type / version / updated_at / chunk_index / source_path

特性：
  · 按文档顺序遍历 paragraph + table（保留表格语义）
  · 按 level-1 标题切章节，章节名写入 section 字段
  · 表格自动转 markdown，独立成 chunk 避免被截断
  · 幂等：同 doc_title 的旧 chunks 自动清掉再写
  · 支持 --dry-run 只看切片结果不写入
  · 支持 --doc 指定单篇文件

前置条件：
  1. Milvus 服务已启动，且已跑过 init_knowledge_base.py 创建 collection
  2. .env 里 EMBEDDING_MODEL_PATH / URI / TOKEN / DB_NAME 已填

运行：
    python Agentic_AI/scripts/ingest_docs.py             # 正式入库
    python Agentic_AI/scripts/ingest_docs.py --dry-run   # 只切分不写入
    python Agentic_AI/scripts/ingest_docs.py --doc 员工手册V2.3.docx
"""
import sys
import os
import re
import time
import argparse
from pathlib import Path
from typing import List, Dict, Any, Optional

# 让脚本能 import 项目根的 my_config（与 init_knowledge_base.py 一致）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
load_dotenv()

from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table
from docx.oxml.ns import qn
from pymilvus import MilvusClient, DataType
from pymilvus.model.dense import SentenceTransformerEmbeddingFunction

from my_config import agent_config  # noqa: E402


# ─────────────────────────────────────────────
# 配置
# ─────────────────────────────────────────────
DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
COLLECTION_NAME = "knowledge_base"

# 切片大小（中文字符数；bge-large-zh-v1.5 上限 512 token，1 汉字 ≈ 1 token）
CHUNK_MIN_CHARS = 150       # 低于此长度的 chunk 合并到上一个
CHUNK_MAX_CHARS = 500       # 超过此长度强制切分，避免被 embedding 截断
TABLE_MIN_CHARS = 80        # 短表格不单独成 chunk，并入上文
INSERT_BATCH_SIZE = 32      # Milvus insert 批次

# 每篇文档的元数据映射（必须与 supervisor prompt 示例一致）
DOC_META: Dict[str, Dict[str, str]] = {
    "员工手册V2.3.docx": {
        "doc_title":  "员工手册V2.3",
        "doc_type":   "员工手册",
        "version":    "V2.3",
        "updated_at": "2024-03-15",
    },
    "HR政策2024版.docx": {
        "doc_title":  "HR政策2024版",
        "doc_type":   "HR政策",
        "version":    "2024版",
        "updated_at": "2024-01-10",
    },
    "行政通知-办公规范.docx": {
        "doc_title":  "行政通知-办公规范",
        "doc_type":   "行政通知",
        "version":    "2024-08",
        "updated_at": "2024-08-01",
    },
    "新员工入职指南.docx": {
        "doc_title":  "新员工入职指南",
        "doc_type":   "入职手续",
        "version":    "2024版",
        "updated_at": "2024-06-20",
    },
}

# level-1 章节正则（中文文档典型格式）
LEVEL1_PATTERNS = [
    re.compile(r'^\s*第[一二三四五六七八九十百]+章'),       # 第一章 xx
    re.compile(r'^\s*第[一二三四五六七八九十百]+节'),       # 第一节 xx
    re.compile(r'^\s*(附则|前言|序言|总则|目录)\s*$'),      # 附则
]


# ─────────────────────────────────────────────
# 1. DOCX 按文档顺序遍历（paragraph + table 混排）
# ─────────────────────────────────────────────
def iter_block_items(doc) -> Any:
    """按文档顺序产出 Paragraph / Table 对象

    python-docx 的 doc.paragraphs / doc.tables 是分开的两份列表，
    丢了原文顺序。这里直接遍历 body 子元素，按真实顺序拿到段+表。
    """
    parent = doc.element.body
    for child in parent.iterchildren():
        if child.tag == qn('w:p'):
            yield Paragraph(child, doc)
        elif child.tag == qn('w:tbl'):
            yield Table(child, doc)


def table_to_markdown(table: Table) -> str:
    """把 python-docx Table 转成 markdown 表格字符串"""
    rows = []
    for row in table.rows:
        cells = [cell.text.strip().replace('\n', ' ') for cell in row.cells]
        rows.append("| " + " | ".join(cells) + " |")
    if len(rows) >= 2:
        n_cols = rows[0].count("|") - 1
        rows.insert(1, "| " + " | ".join(["---"] * n_cols) + " |")
    return "\n".join(rows)


# ─────────────────────────────────────────────
# 2. 章节检测
# ─────────────────────────────────────────────
def detect_section(para: Paragraph) -> Optional[str]:
    """如果该段是 level-1 标题，返回标题文本；否则 None

    双重判定：先看 style 名（Heading 1 / 标题 1），
    style 缺失时用中文章节正则兜底。
    """
    text = (para.text or '').strip()
    if not text:
        return None
    style_name = (para.style.name if para.style else '') or ''
    if style_name.startswith('Heading 1') or style_name.startswith('标题 1'):
        return text
    for pat in LEVEL1_PATTERNS:
        if pat.match(text):
            return text
    return None


# ─────────────────────────────────────────────
# 3. chunk 切分
# ─────────────────────────────────────────────
def chunk_document(doc_path: Path) -> List[Dict[str, Any]]:
    """切分一篇 docx，返回 chunk 列表

    每个 chunk dict 含字段：
      text, section, chunk_index, doc_title, doc_type, version, updated_at, source_path
    不含 vector（向量化在主流程里做）
    """
    meta = DOC_META.get(doc_path.name)
    if meta is None:
        raise ValueError(
            f"未在 DOC_META 中配置文档元数据：{doc_path.name}\n"
            f"请在脚本顶部 DOC_META 补充该文件的 doc_title/doc_type/version/updated_at"
        )

    doc = Document(str(doc_path))

    cur_section = "封面/前言"        # 进入第一章前的内容归这里
    buffer_lines: List[str] = []
    buffer_chars = 0
    chunks: List[Dict[str, Any]] = []

    def flush():
        nonlocal buffer_lines, buffer_chars
        if not buffer_lines:
            return
        body = "\n".join(buffer_lines).strip()
        if not body:
            buffer_lines = []
            buffer_chars = 0
            return
        # 给 chunk 加章节标题前缀，方便 embedding 模型理解上下文
        # 形如：「# 第三章 年假制度\n\n正文...」
        text = f"# {cur_section}\n\n{body}"
        chunks.append({"text": text, "section": cur_section})
        buffer_lines = []
        buffer_chars = 0

    for block in iter_block_items(doc):
        # ── Paragraph ──
        if isinstance(block, Paragraph):
            text = (block.text or '').strip()
            if not text:
                continue

            # 章节切换：先 flush 当前 buffer，再更新 section
            sec = detect_section(block)
            if sec:
                flush()
                cur_section = sec
                # 章节标题本身放进新章节的 buffer 开头
                buffer_lines.append(text)
                buffer_chars += len(text)
                continue

            buffer_lines.append(text)
            buffer_chars += len(text)

            if buffer_chars >= CHUNK_MAX_CHARS:
                flush()

        # ── Table ──
        elif isinstance(block, Table):
            md = table_to_markdown(block)
            if not md.strip():
                continue
            # 长表格独立成 chunk；短表格并入当前 buffer（保留段落-表格关联性）
            if len(md) >= TABLE_MIN_CHARS:
                flush()
                chunks.append({
                    "text": f"# {cur_section}\n\n{md}",
                    "section": cur_section,
                })
            else:
                buffer_lines.append(md)
                buffer_chars += len(md)
                if buffer_chars >= CHUNK_MAX_CHARS:
                    flush()

    flush()  # 收尾

    # 合并过短 chunk 到上一个（避免 chunk 太碎影响检索召回）
    merged: List[Dict[str, Any]] = []
    for ck in chunks:
        if merged and len(ck["text"]) < CHUNK_MIN_CHARS:
            # 注意：合并后字符数可能超 MAX，但合并场景一般少见且差距不大，不强切
            merged[-1]["text"] = merged[-1]["text"] + "\n\n" + ck["text"].split("\n\n", 1)[-1]
        else:
            merged.append(ck)

    # 打 chunk_index（按文档内顺序，0 起）
    for i, ck in enumerate(merged):
        ck["chunk_index"] = i
        ck.update(meta)
        ck["source_path"] = f"docs/{doc_path.name}"

    return merged


# ─────────────────────────────────────────────
# 4. Milvus 连接 & 写入
# ─────────────────────────────────────────────
def connect_milvus() -> MilvusClient:
    client = MilvusClient(
        uri=agent_config.uri,
        token=agent_config.token,
        db_name=agent_config.db_name,
    )
    if not client.has_collection(COLLECTION_NAME):
        raise RuntimeError(
            f"collection '{COLLECTION_NAME}' 不存在。\n"
            f"请先执行：python Agentic_AI/scripts/init_knowledge_base.py"
        )
    return client


def get_model_dim(embedder) -> int:
    """用一段测试文本编码，探测模型实际输出维度"""
    vec = embedder(["测试"])
    return len(vec[0])


def get_collection_dim(client: MilvusClient) -> int:
    """读 Milvus collection 的 vector 字段维度"""
    desc = client.describe_collection(COLLECTION_NAME)
    for f in desc['fields']:
        if f['name'] == 'vector':
            return int(f['params'].get('dim', 0))
    raise RuntimeError(f"collection '{COLLECTION_NAME}' 没有 vector 字段")


def recreate_collection(client: MilvusClient, dim: int):
    """按指定维度重建 collection（破坏性操作，会丢失现有数据！）

    schema 与 init_knowledge_base.py 保持一致，仅 dim 不同。
    """
    if client.has_collection(COLLECTION_NAME):
        client.drop_collection(COLLECTION_NAME)
        print(f"   ✓ 旧 collection 已 drop")

    schema = MilvusClient.create_schema(auto_id=True, enable_dynamic_field=False)
    schema.add_field("pk",          DataType.INT64,        is_primary=True, auto_id=True)
    schema.add_field("vector",      DataType.FLOAT_VECTOR, dim=dim)
    schema.add_field("text",        DataType.VARCHAR,      max_length=65535)
    schema.add_field("doc_title",   DataType.VARCHAR,      max_length=256)
    schema.add_field("section",     DataType.VARCHAR,      max_length=256)
    schema.add_field("doc_type",    DataType.VARCHAR,      max_length=64)
    schema.add_field("version",     DataType.VARCHAR,      max_length=32)
    schema.add_field("updated_at",  DataType.VARCHAR,      max_length=32)
    schema.add_field("chunk_index", DataType.INT64)
    schema.add_field("source_path", DataType.VARCHAR,      max_length=512)

    index_params = client.prepare_index_params()
    index_params.add_index(
        field_name="vector",
        index_type="HNSW",
        metric_type="IP",
        params={"M": 16, "efConstruction": 200},
    )
    index_params.add_index(field_name="doc_type", index_type="INVERTED")
    index_params.add_index(field_name="version", index_type="INVERTED")

    client.create_collection(
        collection_name=COLLECTION_NAME,
        schema=schema,
        index_params=index_params,
    )
    client.load_collection(COLLECTION_NAME)
    print(f"   ✓ collection 已按 dim={dim} 重建（HNSW/IP + doc_type/version INVERTED）")


def ensure_dim_match(client: MilvusClient, embedder, allow_recreate: bool) -> None:
    """维度一致性检查：

    - 模型维度 vs collection 维度匹配 → 直接返回
    - 不匹配 + collection 为空 → 自动重建（无数据损失）
    - 不匹配 + collection 有数据 + allow_recreate=True → 重建（删数据）
    - 不匹配 + collection 有数据 + allow_recreate=False → 报错退出
    """
    model_dim = get_model_dim(embedder)
    col_dim = get_collection_dim(client)
    print(f"[INFO] 模型维度 = {model_dim}, collection 维度 = {col_dim}")
    if model_dim == col_dim:
        return

    print(f"[WARN] 维度不匹配！模型产 {model_dim} 维，collection 要 {col_dim} 维")
    stats = client.get_collection_stats(COLLECTION_NAME)
    row_count = int(stats.get('row_count', 0))

    if row_count > 0 and not allow_recreate:
        print(f"[ERROR] collection 现有 {row_count} 条数据，需手动确认才能重建。")
        print(f"        解决方案（任选其一）：")
        print(f"          1. 加 --recreate-collection 标志强制按模型维度 {model_dim} 重建")
        print(f"          2. 下载真正的 bge-large-zh-v1.5（1024-dim）替换模型文件")
        sys.exit(1)

    if row_count > 0:
        print(f"[WARN] --recreate-collection 已启用，将删除 {row_count} 条现有数据")
    else:
        print(f"[INFO] collection 为空，可安全重建")
    recreate_collection(client, model_dim)


def embed_chunks(chunks: List[Dict[str, Any]], embedder) -> List[List[float]]:
    """批量向量化 chunk 文本

    兼容多版本 pymilvus API：
      - 老版本：embedder._encode_documents(texts)
      - 新版本：embedder._encode_document(texts)  (singular)
      - 公共 API：embedder(texts)  ← 最稳定
    """
    texts = [ck["text"] for ck in chunks]
    # 优先用公共 __call__，所有版本都有
    vectors = embedder(texts)
    return [list(v) for v in vectors]


def delete_existing(client: MilvusClient, doc_title: str):
    """删除同 doc_title 的旧 chunks（保证可重复入库不重复）"""
    client.delete(
        collection_name=COLLECTION_NAME,
        filter=f'doc_title == "{doc_title}"',
    )


def insert_chunks(client: MilvusClient, chunks: List[Dict[str, Any]], vectors: List[List[float]]):
    """分批写入 Milvus"""
    n = len(chunks)
    for i in range(0, n, INSERT_BATCH_SIZE):
        batch_chunks = chunks[i:i + INSERT_BATCH_SIZE]
        batch_vectors = vectors[i:i + INSERT_BATCH_SIZE]
        data = []
        for ck, vec in zip(batch_chunks, batch_vectors):
            data.append({
                "vector":      vec,
                "text":        ck["text"],
                "doc_title":   ck["doc_title"],
                "section":     ck["section"],
                "doc_type":    ck["doc_type"],
                "version":     ck["version"],
                "updated_at":  ck["updated_at"],
                "chunk_index": ck["chunk_index"],
                "source_path": ck["source_path"],
            })
        client.insert(collection_name=COLLECTION_NAME, data=data)


# ─────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="离线知识库入库：DOCX → 向量化 → Milvus")
    parser.add_argument("--dry-run", action="store_true", help="只切分不写入，预览 chunks")
    parser.add_argument("--doc", default=None,
                        help="只处理指定 .docx 文件名（含扩展名），例如：员工手册V2.3.docx")
    parser.add_argument("--recreate-collection", action="store_true",
                        help="当 embedding 模型维度与 collection 不匹配时，强制按模型维度重建 collection（会删除现有数据）")
    args = parser.parse_args()

    print("=" * 64)
    print("知识库离线入库：DOCX → 切片 → 向量化 → Milvus")
    print("=" * 64)
    print(f"[INFO] docs 目录：{DOCS_DIR}")
    if not DOCS_DIR.exists():
        print(f"[ERROR] docs 目录不存在：{DOCS_DIR}")
        print("        请先执行 generate_prototype_docs.py 生成文档")
        sys.exit(1)

    # 1. 枚举文档
    doc_files = sorted(p for p in DOCS_DIR.glob("*.docx") if not p.name.startswith("~"))
    if args.doc:
        doc_files = [p for p in doc_files if p.name == args.doc]
        if not doc_files:
            print(f"[ERROR] --doc 指定的文件不存在：{args.doc}")
            sys.exit(1)
    if not doc_files:
        print(f"[ERROR] docs 目录下没有 .docx 文件：{DOCS_DIR}")
        sys.exit(1)

    print(f"[INFO] 待处理文档：{len(doc_files)} 篇")
    for p in doc_files:
        meta = DOC_META.get(p.name, {})
        print(f"  - {p.name:<28} → doc_type={meta.get('doc_type', '?'):<8} "
              f"version={meta.get('version', '?')}")

    # 2. 切分
    print("\n[阶段 1/3] 切片...")
    per_doc: List[tuple] = []  # [(path, chunks), ...]
    all_chunks: List[Dict[str, Any]] = []
    for p in doc_files:
        try:
            chunks = chunk_document(p)
        except Exception as e:
            print(f"[ERROR] {p.name} 切分失败：{e}")
            continue
        per_doc.append((p, chunks))
        all_chunks.extend(chunks)
        # 切片大小统计
        sizes = [len(c["text"]) for c in chunks]
        avg = sum(sizes) / len(sizes) if sizes else 0
        print(f"  {p.name:<28} {len(chunks):>3} chunks | "
              f"avg={avg:.0f} 字 | min={min(sizes) if sizes else 0} | max={max(sizes) if sizes else 0}")

    print(f"\n[INFO] 共产出 {len(all_chunks)} 个 chunks")
    if not all_chunks:
        print("[ERROR] 没有产出任何 chunk，检查 docs 目录内容")
        sys.exit(1)

    # dry-run 模式：打印前 3 个样例，不写 Milvus
    if args.dry_run:
        print("\n" + "=" * 64)
        print("DRY-RUN：前 3 个 chunk 样例（不写入 Milvus）")
        print("=" * 64)
        for ck in all_chunks[:3]:
            print(f"\n--- 《{ck['doc_title']}》 chunk[{ck['chunk_index']}] ---")
            print(f"  section:     {ck['section']}")
            print(f"  doc_type:    {ck['doc_type']}")
            print(f"  version:     {ck['version']}  updated_at: {ck['updated_at']}")
            print(f"  source_path: {ck['source_path']}")
            print(f"  text ({len(ck['text'])} 字):")
            preview = ck['text'][:400] + ("..." if len(ck['text']) > 400 else "")
            for line in preview.split("\n"):
                print(f"    {line}")
        print("\n[DRY-RUN] 未写入。如需正式入库，去掉 --dry-run 再跑一次。")
        return

    # 3. 连接 Milvus
    print("\n[阶段 2/3] 连接 Milvus + 加载 embedding 模型...")
    client = connect_milvus()
    print(f"[OK] Milvus 已连接：{agent_config.uri} / db={agent_config.db_name}")

    # embedding 模型路径在 .env 里是相对路径（./models/xxx），
    # 当 cwd 不在 Agentic_AI/ 时会找不到，这里统一解析成绝对路径
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    embed_model_path = agent_config.embedding_model_path
    if not os.path.isabs(embed_model_path):
        embed_model_path = str((PROJECT_ROOT / embed_model_path).resolve())
    if not Path(embed_model_path).exists():
        print(f"[ERROR] embedding 模型路径不存在：{embed_model_path}")
        print(f"        请检查 .env 里 EMBEDDING_MODEL_PATH 配置")
        sys.exit(1)

    t0 = time.time()
    embedder = SentenceTransformerEmbeddingFunction(embed_model_path)
    print(f"[OK] embedding 模型加载完成，耗时 {time.time()-t0:.1f}s")
    print(f"     路径：{embed_model_path}")

    # 4. 逐文档：清旧 → 向量化 → 写入
    print("\n[阶段 3/3] 入库（每篇文档：清旧 → 向量化 → 写入）...")
    total_inserted = 0
    for p, chunks in per_doc:
        doc_title = chunks[0]["doc_title"]
        print(f"\n→ {p.name}  ({len(chunks)} chunks)")

        # 清旧
        try:
            delete_existing(client, doc_title)
            print(f"   ✓ 清除旧 chunks（filter: doc_title == \"{doc_title}\"）")
        except Exception as e:
            print(f"   [WARN] 清旧失败（可忽略，首次入库时本就无旧数据）：{e}")

        # 向量化
        t0 = time.time()
        vectors = embed_chunks(chunks, embedder)
        print(f"   ✓ 向量化完成，{len(vectors)} 条 vector，耗时 {time.time()-t0:.1f}s")

        # 写入
        t0 = time.time()
        insert_chunks(client, chunks, vectors)
        print(f"   ✓ 写入完成，耗时 {time.time()-t0:.1f}s")
        total_inserted += len(chunks)

    # 5. flush + 统计
    try:
        client.flush(COLLECTION_NAME)
    except Exception as e:
        print(f"[WARN] flush 失败（可忽略，Milvus 后台会自动 flush）：{e}")

    try:
        stats = client.get_collection_stats(COLLECTION_NAME)
        row_count = stats.get('row_count', '?')
        print(f"\n[验证] collection '{COLLECTION_NAME}' 当前 row_count = {row_count}")
    except Exception as e:
        print(f"[WARN] get_collection_stats 失败：{e}")

    print("\n" + "=" * 64)
    print(f"[完成] 本次入库 {total_inserted} 个 chunks")
    print("       启动 web 后可测试：python web/app.py")
    print("       然后问「公司年假制度是怎样的？」即可验证知识库检索")
    print("=" * 64)


if __name__ == "__main__":
    main()
