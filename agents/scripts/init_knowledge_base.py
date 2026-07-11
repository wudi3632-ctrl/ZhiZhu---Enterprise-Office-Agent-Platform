"""
Milvus 知识库集合初始化 - 建 collection + 索引 + load
（与 init_milvus.py 同目录，但只管 knowledge_base 这一个集合，
 给 Knowledge_Base_Agent 用；不灌数据、不依赖 embedding 模型）

运行前确认:
  1. Milvus 服务已启动(默认 http://localhost:19530)
  2. .env 里 URI / TOKEN / DB_NAME 已填

运行方式（cwd 任意）:
    python Agentic_AI/scripts/init_knowledge_base.py
"""

import sys
from pathlib import Path

from dotenv import load_dotenv
from pymilvus import MilvusClient, DataType

# 让脚本能 import 项目根的 my_config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from my_config import agent_config  # noqa: E402

load_dotenv()

# ============ Milvus 配置 ============
MILVUS_URI    = getattr(agent_config, "uri",     None) or "http://localhost:19530"
MILVUS_TOKEN  = getattr(agent_config, "token",   None) or "root:Milvus"
MILVUS_DB     = getattr(agent_config, "db_name", None) or "default"

COLLECTION_NAME = "knowledge_base"
EMBEDDING_DIM   = 768    # bge-large-zh-v1.5 维度（建表时不需要加载模型，维度写死即可）


# ============ schema 定义 ============
def build_knowledge_base_schema():
    """
    知识库 schema 设计（详见上一轮分析）：

      pk          INT64              自增主键
      vector      FLOAT_VECTOR(1024) bge-large-zh 向量
      text        VARCHAR(65535)     chunk 原文
      doc_title   VARCHAR(256)       来源文档名  → schema.doc_title
      section     VARCHAR(256)       来源章节    → schema.section
      doc_type    VARCHAR(64)        文档类型，scalar filter 用
      version     VARCHAR(32)        版本/期号，prompt「更新日期更近优先」靠它
      updated_at  VARCHAR(32)        ISO 时间
      chunk_index INT64              chunk 在原文中的顺序
      source_path VARCHAR(512)       原始文件路径，回溯用
    """
    schema = MilvusClient.create_schema(auto_id=True, enable_dynamic_field=False)
    schema.add_field("pk",          DataType.INT64,        is_primary=True, auto_id=True)
    schema.add_field("vector",      DataType.FLOAT_VECTOR, dim=EMBEDDING_DIM)
    schema.add_field("text",        DataType.VARCHAR,      max_length=65535)
    schema.add_field("doc_title",   DataType.VARCHAR,      max_length=256)
    schema.add_field("section",     DataType.VARCHAR,      max_length=256)
    schema.add_field("doc_type",    DataType.VARCHAR,      max_length=64)
    schema.add_field("version",     DataType.VARCHAR,      max_length=32)
    schema.add_field("updated_at",  DataType.VARCHAR,      max_length=32)
    schema.add_field("chunk_index", DataType.INT64)
    schema.add_field("source_path", DataType.VARCHAR,      max_length=512)
    return schema


def create_collection():
    client = MilvusClient(uri=MILVUS_URI, token=MILVUS_TOKEN, db_name=MILVUS_DB)
    print(f"[INFO] 已连接 Milvus: {MILVUS_URI}")

    # 已存在则跳过（避免误删数据）
    if client.has_collection(COLLECTION_NAME):
        print(f"[INFO] collection '{COLLECTION_NAME}' 已存在，跳过。")
        print(f"[INFO] 如需重建：先在 Milvus 客户端里 drop_collection('{COLLECTION_NAME}') 再跑本脚本。")
        return

    # 索引：向量 HNSW/IP（bge 已归一化，IP≈COSINE 且更快）+ 标量字段 INVERTED（Milvus 2.4+）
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
        schema=build_knowledge_base_schema(),
        index_params=index_params,
    )
    print(f"[INFO] collection '{COLLECTION_NAME}' 已创建，共 10 个字段")
    print(f"[INFO] 索引已建: vector(HNSW/IP) + doc_type(INVERTED) + version(INVERTED)")

    # load 到内存（必须 load 才能检索）
    client.load_collection(COLLECTION_NAME)
    print(f"[INFO] collection 已 load，可检索")


if __name__ == "__main__":
    print("=" * 60)
    print("Milvus 知识库集合初始化 - knowledge_base")
    print("=" * 60)
    create_collection()
    print("\n[完成] 后续写数据用 Knowledge_Base_Agent 或 seed 脚本")
