"""
知识库 Milvus 集合初始化 + 示例数据灌输 + 检索验证

用法（在仓库根目录运行）:
  conda activate agent
  python scripts/setup_knowledge_base.py init       # 建 collection + index
  python scripts/setup_knowledge_base.py seed        # 灌示例数据（需 embedding 模型）
  python scripts/setup_knowledge_base.py stats       # 看数据量
  python scripts/setup_knowledge_base.py query "年假怎么算"
  python scripts/setup_knowledge_base.py drop        # 删 collection（危险，需 --yes）

依赖：
  pymilvus >= 2.4
  sentence-transformers
  本地 bge-large-zh 模型（路径见 .env: EMBEDDING_MODEL_PATH）
  若本地模型缺失，会 fallback 到 HuggingFace 在线 BAAI/bge-large-zh-v1.5（首次需联网）
"""
import os
import sys
import argparse
import json
from datetime import datetime

# ─────────────────────────────────────────────
# 路径处理：和 web/app.py 保持一致
# 1. 让脚本能 import Agentic_AI/ 下的模块
# 2. CWD 切到 Agentic_AI/，让相对路径的模型/配置能解析
# 3. 显式 load 根 .env
# ─────────────────────────────────────────────
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, '..'))
AGENTIC_DIR = os.path.join(ROOT_DIR, 'Agentic_AI')

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT_DIR, '.env'))

if AGENTIC_DIR not in sys.path:
    sys.path.insert(0, AGENTIC_DIR)
os.chdir(AGENTIC_DIR)

# 现在可以 import 业务模块
from my_config import agent_config  # noqa: E402


# ═════════════════════════════════════════════
# 配置
# ═════════════════════════════════════════════
COLLECTION_NAME = "knowledge_base"   # 跟用户原代码的 'default' 区分
EMBEDDING_DIM = 1024                 # bge-large-zh 维度


# ═════════════════════════════════════════════
# Milvus 客户端
# ═════════════════════════════════════════════
def get_client():
    import pymilvus
    from pymilvus import MilvusClient
    client = MilvusClient(
        uri=agent_config.uri,
        token=agent_config.token,
        db_name=agent_config.db_name,
    )
    return client


# ═════════════════════════════════════════════
# Embedding 模型（带 fallback）
# ═════════════════════════════════════════════
def get_embedder():
    """加载 embedding 模型。

    优先用 .env 里 EMBEDDING_MODEL_PATH 的本地模型；
    路径不存在时 fallback 到 HuggingFace 在线 BAAI/bge-large-zh-v1.5。
    """
    from pymilvus.model.dense import SentenceTransformerEmbeddingFunction

    local_path = agent_config.embedding_model_path
    if local_path and os.path.isdir(local_path):
        print(f"[embed] 加载本地模型: {local_path}")
        return SentenceTransformerEmbeddingFunction(model_name=local_path)

    fallback = "BAAI/bge-large-zh-v1.5"
    print(f"[embed] 本地路径不存在: {local_path}")
    print(f"[embed] fallback 到 HuggingFace 在线: {fallback}（首次会下载，约 1.3GB）")
    return SentenceTransformerEmbeddingFunction(model_name=fallback)


# ═════════════════════════════════════════════
# init: 建 collection + index
# ═════════════════════════════════════════════
def cmd_init(args):
    from pymilvus import MilvusClient, CollectionSchema, FieldSchema, DataType

    client = get_client()

    # 已存在则跳过（除非 --force）
    if client.has_collection(COLLECTION_NAME):
        if not args.force:
            print(f"[init] collection '{COLLECTION_NAME}' 已存在，跳过。")
            print(f"[init] 用 --force 可 drop 重建（会丢数据）")
            return
        print(f"[init] --force，drop 旧 collection")
        client.drop_collection(COLLECTION_NAME)

    # 字段定义（参见对话里给出的 schema 设计）
    fields = [
        FieldSchema(name="pk",          dtype=DataType.INT64,    is_primary=True, auto_id=True),
        FieldSchema(name="vector",      dtype=DataType.FLOAT_VECTOR, dim=EMBEDDING_DIM),
        FieldSchema(name="text",        dtype=DataType.VARCHAR,  max_length=65535),
        FieldSchema(name="doc_title",   dtype=DataType.VARCHAR,  max_length=256),
        FieldSchema(name="section",     dtype=DataType.VARCHAR,  max_length=256),
        FieldSchema(name="doc_type",    dtype=DataType.VARCHAR,  max_length=64),
        FieldSchema(name="version",     dtype=DataType.VARCHAR,  max_length=32),
        FieldSchema(name="updated_at",  dtype=DataType.VARCHAR,  max_length=32),
        FieldSchema(name="chunk_index", dtype=DataType.INT64),
        FieldSchema(name="source_path", dtype=DataType.VARCHAR,  max_length=512),
    ]
    schema = CollectionSchema(
        fields=fields,
        description="企业知识库：员工手册、HR 政策、行政通知等结构化文档",
        enable_dynamic_field=False,
    )

    client.create_collection(collection_name=COLLECTION_NAME, schema=schema)
    print(f"[init] collection '{COLLECTION_NAME}' 已创建")

    # 索引：向量 HNSW + IP；doc_type 倒排（用于 filter 缩小检索范围）
    index_params = MilvusClient.prepare_index_params()
    index_params.add_index(
        field_name="vector",
        index_type="HNSW",
        metric_type="IP",
        params={"M": 16, "efConstruction": 200},
    )
    index_params.add_index(
        field_name="doc_type",
        index_type="INVERTED",
    )
    index_params.add_index(
        field_name="version",
        index_type="INVERTED",
    )
    client.create_index(collection_name=COLLECTION_NAME, index_params=index_params)
    print(f"[init] 索引已建：vector(HNSW/IP) + doc_type(INVERTED) + version(INVERTED)")

    # 加载到内存（必须 load 才能检索）
    client.load_collection(COLLECTION_NAME)
    print(f"[init] collection 已 load，可检索")


# ═════════════════════════════════════════════
# 示例数据（覆盖 schema 的全部字段 + 多种 doc_type）
# ═════════════════════════════════════════════
SAMPLE_DOCS = [
    # —— 《员工手册V2.3》——
    {
        "text": "年假按工龄累计：1-3年享5天，3-10年享10天，10年以上享15天。年假当年有效，未休部分不结转下一年度，但可折算成工资补偿。",
        "doc_title": "员工手册V2.3", "section": "第三章 年假",
        "doc_type": "员工手册", "version": "V2.3",
        "updated_at": "2024-03-15T00:00:00",
        "chunk_index": 0, "source_path": "/docs/员工手册V2.3.pdf",
    },
    {
        "text": "考勤制度：工作日 9:00-18:00，午休 12:00-13:00。迟到 15 分钟内不计，超过按小时扣工资。月累计迟到 3 次以上扣绩效。",
        "doc_title": "员工手册V2.3", "section": "第五章 考勤",
        "doc_type": "员工手册", "version": "V2.3",
        "updated_at": "2024-03-15T00:00:00",
        "chunk_index": 1, "source_path": "/docs/员工手册V2.3.pdf",
    },
    {
        "text": "报销流程：填写《费用报销单》→ 部门负责人审批 → 财务审核 → 出纳付款。差旅报销需附行程单和发票，3 个工作日内到账。",
        "doc_title": "员工手册V2.3", "section": "第七章 报销",
        "doc_type": "员工手册", "version": "V2.3",
        "updated_at": "2024-03-15T00:00:00",
        "chunk_index": 2, "source_path": "/docs/员工手册V2.3.pdf",
    },
    {
        "text": "入职手续：新员工需提交身份证复印件、学历证明、银行卡信息、体检报告。HR 在 3 个工作日内完成系统建档，并安排入职培训。",
        "doc_title": "员工手册V2.3", "section": "第一章 入职",
        "doc_type": "员工手册", "version": "V2.3",
        "updated_at": "2024-03-15T00:00:00",
        "chunk_index": 3, "source_path": "/docs/员工手册V2.3.pdf",
    },

    # —— 《HR政策2024版》——
    {
        "text": "新入职员工按当年剩余月份折算年假。例如 7 月入职的工龄 5 年员工，当年剩余 6 个月，年假 = 10 × 6/12 = 5 天。",
        "doc_title": "HR政策2024版", "section": "年假折算",
        "doc_type": "HR政策", "version": "2024版",
        "updated_at": "2024-01-10T00:00:00",
        "chunk_index": 0, "source_path": "/docs/HR政策2024版.docx",
    },
    {
        "text": "年度调薪窗口为每年 4 月，调薪依据：上年度绩效评分（占 60%）+ 岗位市场分位值（占 30%）+ 司龄（占 10%）。",
        "doc_title": "HR政策2024版", "section": "薪酬调整",
        "doc_type": "HR政策", "version": "2024版",
        "updated_at": "2024-01-10T00:00:00",
        "chunk_index": 1, "source_path": "/docs/HR政策2024版.docx",
    },

    # —— 《行政通知2024-08》——
    {
        "text": "2024 年中秋节放假安排：9 月 15 日至 17 日放假调休，共 3 天。9 月 14 日（星期六）上班。请各部门提前安排好工作。",
        "doc_title": "行政通知2024-08", "section": "节假日安排",
        "doc_type": "行政通知", "version": "2024-08",
        "updated_at": "2024-08-20T00:00:00",
        "chunk_index": 0, "source_path": "/docs/行政通知2024-08.docx",
    },
]


def cmd_seed(args):
    client = get_client()
    if not client.has_collection(COLLECTION_NAME):
        print(f"[seed] collection '{COLLECTION_NAME}' 不存在，请先跑: python scripts/setup_knowledge_base.py init")
        sys.exit(1)

    embedder = get_embedder()
    texts = [d["text"] for d in SAMPLE_DOCS]
    print(f"[seed] 编码 {len(texts)} 条 chunk ...")
    vectors = embedder.encode_documents(texts).tolist()
    print(f"[seed] 编码完成，向量维度: {len(vectors[0])}")

    # 组装 insert 数据
    data = []
    for doc, vec in zip(SAMPLE_DOCS, vectors):
        row = dict(doc)
        row["vector"] = vec
        data.append(row)

    result = client.insert(collection_name=COLLECTION_NAME, data=data)
    print(f"[seed] 插入完成，insert count: {result.get('insert_count', '?')}")


# ═════════════════════════════════════════════
# stats: 看数据量
# ═════════════════════════════════════════════
def cmd_stats(args):
    client = get_client()
    if not client.has_collection(COLLECTION_NAME):
        print(f"[stats] collection '{COLLECTION_NAME}' 不存在")
        return

    stats = client.get_collection_stats(COLLECTION_NAME)
    print(f"[stats] collection: {COLLECTION_NAME}")
    print(f"[stats] row_count: {stats.get('row_count', '?')}")

    desc = client.describe_collection(COLLECTION_NAME)
    print(f"[stats] fields:")
    for f in desc.get("fields", []):
        print(f"           - {f.get('name')}: {f.get('type')}")

    indexes = client.list_indexes(COLLECTION_NAME)
    print(f"[stats] indexes: {indexes}")


# ═════════════════════════════════════════════
# query: 测试检索（先 ANN 后 rerank）
# ═════════════════════════════════════════════
def cmd_query(args):
    client = get_client()
    if not client.has_collection(COLLECTION_NAME):
        print(f"[query] collection '{COLLECTION_NAME}' 不存在")
        sys.exit(1)

    embedder = get_embedder()

    query = args.text
    print(f"[query] 问题: {query}")
    qvec = embedder.encode_queries([query]).tolist()[0]

    # 第 1 阶段：ANN top-K
    ann_k = args.ann_k
    results = client.search(
        collection_name=COLLECTION_NAME,
        data=[qvec],
        anns_field="vector",
        limit=ann_k,
        output_fields=["text", "doc_title", "section", "doc_type", "version", "chunk_index"],
    )
    hits = results[0]
    print(f"[query] ANN top-{ann_k}: {len(hits)} 条")

    if not hits:
        print("[query] 无结果")
        return

    # 第 2 阶段：rerank
    pairs = [[query, h["entity"]["text"]] for h in hits]
    try:
        from sentence_transformers import CrossEncoder
        reranker = CrossEncoder(agent_config.rerank_model_path or "BAAI/bge-reranker-base")
        scores = reranker.predict(pairs).tolist()
        for h, s in zip(hits, scores):
            h["rerank_score"] = float(s)
        hits.sort(key=lambda x: x["rerank_score"], reverse=True)
        print(f"[query] rerank 完成")
    except Exception as e:
        print(f"[query] rerank 跳过（{e}），用 ANN 分排序")

    # 展示 top-N
    top_n = args.top_n
    print(f"\n===== Top-{top_n} 结果 =====")
    for i, h in enumerate(hits[:top_n], 1):
        ent = h["entity"]
        score = h.get("rerank_score", h.get("distance", 0))
        print(f"\n[{i}] score={score:.4f}")
        print(f"    doc_title : {ent.get('doc_title')}")
        print(f"    section   : {ent.get('section')}")
        print(f"    version   : {ent.get('version')}")
        print(f"    text      : {ent.get('text')[:100]}...")


# ═════════════════════════════════════════════
# drop
# ═════════════════════════════════════════════
def cmd_drop(args):
    if not args.yes:
        print(f"[drop] 这会永久删除 collection '{COLLECTION_NAME}' 及其所有数据。")
        confirm = input("确认删除？输入 yes 继续: ").strip().lower()
        if confirm != "yes":
            print("[drop] 已取消")
            return
    client = get_client()
    if client.has_collection(COLLECTION_NAME):
        client.drop_collection(COLLECTION_NAME)
        print(f"[drop] 已删除 '{COLLECTION_NAME}'")
    else:
        print(f"[drop] collection 不存在")


# ═════════════════════════════════════════════
# argparse
# ═════════════════════════════════════════════
def build_parser():
    p = argparse.ArgumentParser(
        prog="setup_knowledge_base",
        description="Milvus 知识库集合：建表 / 灌数据 / 查询 / 统计 / 删除",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="建 collection + index")
    pi.add_argument("--force", action="store_true", help="若已存在则 drop 重建")
    pi.set_defaults(func=cmd_init)

    ps = sub.add_parser("seed", help="灌示例数据")
    ps.set_defaults(func=cmd_seed)

    pt = sub.add_parser("stats", help="看数据量 / schema / index")
    pt.set_defaults(func=cmd_stats)

    pq = sub.add_parser("query", help="检索测试")
    pq.add_argument("text", help="查询问题")
    pq.add_argument("--ann-k", type=int, default=10, help="ANN 召回数 (default 10)")
    pq.add_argument("--top-n", type=int, default=3, help="展示前 N 条 (default 3)")
    pq.set_defaults(func=cmd_query)

    pd = sub.add_parser("drop", help="删 collection（危险）")
    pd.add_argument("--yes", action="store_true", help="跳过确认")
    pd.set_defaults(func=cmd_drop)

    return p


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
