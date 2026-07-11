"""
Milvus 向量数据库初始化脚本(本地模型版)
- 使用本地 bge-large-zh-v1.5 生成 embedding(替代智谱 API,避免 429)
- 使用本地 bge-reranker-v2-m3 对检索结果二次精排
- 创建「岗位库 job_positions」和「简历库 resumes」两个集合
- 写入示例数据,供 HR_Email_Agent 的 RAG 匹配使用

运行前确认:
  1. Milvus 服务已启动(默认 localhost:19530)
  2. 本地 model 目录下有 bge-large-zh-v1.5 和 bge-reranker-v2-m3
"""

import json
import sys
from pathlib import Path

import requests  # 保留,后续可能用到
from dotenv import load_dotenv
from pymilvus import DataType, MilvusClient
from sentence_transformers import SentenceTransformer
from transformers import AutoModelForSequenceClassification, AutoTokenizer

# 让脚本能导入项目根的 my_config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from my_config import agent_config  # noqa: E402

load_dotenv()

# ============ 路径配置 ============
PROJECT_ROOT = Path(__file__).resolve().parent.parent
EMBEDDING_MODEL_PATH = str(PROJECT_ROOT / "models" / "bge-large-zh-v1.5")
RERANKER_MODEL_PATH  = str(PROJECT_ROOT / "models" / "bge-reranker-v2-m3")

# ============ Milvus 配置 ============
MILVUS_URI    = getattr(agent_config, "uri",     None) or "http://localhost:19530"
MILVUS_TOKEN  = getattr(agent_config, "token",   None) or "root:Milvus"
MILVUS_DB     = getattr(agent_config, "db_name", None) or "default"

JOB_COLLECTION     = "job_positions"
RESUME_COLLECTION  = "resumes"


# ============ 本地模型加载 ============
print("[INFO] 正在加载本地 Embedding 模型 bge-large-zh-v1.5 ...")
embedder = SentenceTransformer(
    EMBEDDING_MODEL_PATH,
    device="cpu",    # 如有 GPU 可改为 "cuda"
)

# 动态获取 embedding 维度(更稳健,不依赖手动查 config)
EMBEDDING_DIM = embedder.get_sentence_embedding_dimension()
print(f"[INFO] Embedding 维度: {EMBEDDING_DIM}")

# BGE 中文检索模型的 query 需要加特殊前缀
BGE_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章:"


print("[INFO] 正在加载本地 Reranker 模型 bge-reranker-v2-m3 ...")
reranker_tokenizer = AutoTokenizer.from_pretrained(RERANKER_MODEL_PATH)
reranker_model = AutoModelForSequenceClassification.from_pretrained(RERANKER_MODEL_PATH)
print("[INFO] Reranker 加载完成")


# ============ Milvus 连接 ============
client = MilvusClient(uri=MILVUS_URI, token=MILVUS_TOKEN, db_name=MILVUS_DB)
print(f"[INFO] 已连接 Milvus: {MILVUS_URI}")


# ============ Embedding / Rerank 函数 ============
def encode(text: str, is_query: bool = False) -> list[float]:
    """
    用本地 BGE 模型生成向量。
    is_query=True 时拼接 BGE 官方推荐的 query 前缀(提升检索效果)。
    """
    if is_query:
        text = BGE_QUERY_INSTRUCTION + text
    vec = embedder.encode(text, normalize_embeddings=True)
    return vec.tolist()


def encode_batch(texts: list[str], is_query: bool = False) -> list[list[float]]:
    """批量向量化,比循环快很多"""
    if is_query:
        texts = [BGE_QUERY_INSTRUCTION + t for t in texts]
    vecs = embedder.encode(texts, normalize_embeddings=True, batch_size=8)
    return vecs.tolist()


def rerank(query: str, docs: list[str], top_k: int = None) -> list[tuple[int, float]]:
    """
    用 bge-reranker-v2-m3 对候选文档做二次精排。
    返回 [(原始索引, rerank_score), ...] 按分数降序。
    """
    pairs = [(query, doc) for doc in docs]
    import torch
    with torch.no_grad():
        inputs = reranker_tokenizer(
            pairs, padding=True, truncation=True, max_length=512, return_tensors="pt"
        )
        scores = reranker_model(**inputs).logits.squeeze(-1).tolist()
    idx_score = list(enumerate(scores))
    idx_score.sort(key=lambda x: x[1], reverse=True)
    if top_k:
        idx_score = idx_score[:top_k]
    return idx_score


# ============ 集合 schema 定义 ============
def build_job_schema():
    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id",              DataType.INT64,       is_primary=True)
    schema.add_field("vector",          DataType.FLOAT_VECTOR, dim=EMBEDDING_DIM)
    schema.add_field("job_title",       DataType.VARCHAR,     max_length=100)
    schema.add_field("department",      DataType.VARCHAR,     max_length=100)
    schema.add_field("required_skills", DataType.VARCHAR,     max_length=500)
    schema.add_field("min_years",       DataType.INT64)
    schema.add_field("required_degree", DataType.VARCHAR,     max_length=20)
    schema.add_field("job_description", DataType.VARCHAR,     max_length=2000)
    schema.add_field("status",          DataType.VARCHAR,     max_length=20)
    schema.add_field("create_time",     DataType.VARCHAR,     max_length=30)
    return schema


def build_resume_schema():
    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id",                  DataType.INT64,       is_primary=True)
    schema.add_field("vector",              DataType.FLOAT_VECTOR, dim=EMBEDDING_DIM)
    schema.add_field("name",                DataType.VARCHAR,     max_length=50)
    schema.add_field("skills",              DataType.VARCHAR,     max_length=500)
    schema.add_field("years_of_experience", DataType.INT64)
    schema.add_field("degree",              DataType.VARCHAR,     max_length=20)
    schema.add_field("project_experience",  DataType.VARCHAR,     max_length=2000)
    schema.add_field("job_intention",       DataType.VARCHAR,     max_length=100)
    schema.add_field("source_email",        DataType.VARCHAR,     max_length=100)
    schema.add_field("parse_time",          DataType.VARCHAR,     max_length=30)
    return schema


def create_collection(name: str, schema):
    if client.has_collection(name):
        client.drop_collection(name)
        print(f"[INFO] 旧集合 {name} 已删除")
    index_params = client.prepare_index_params()
    index_params.add_index(
        field_name="vector",
        index_type="IVF_FLAT",
        metric_type="COSINE",
        params={"nlist": 128},
    )
    client.create_collection(
        collection_name=name,
        schema=schema,
        index_params=index_params,
    )
    print(f"[INFO] 集合 {name} 创建成功")


# ============ 示例数据 ============
SAMPLE_JOBS = [
    # ============ 技术部 - 后端 / 服务端 ============
    {
        "id": 1,
        "job_title": "Python后端工程师",
        "department": "技术部",
        "required_skills": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责公司核心业务系统的后端开发,使用 Python + FastAPI 构建 RESTful API 服务,"
                           "基于 PostgreSQL 设计数据模型,使用 Redis 做缓存与消息队列。"
                           "要求熟悉 Docker 容器化部署,有微服务架构经验优先。",
        "status": "open",
        "create_time": "2025-03-01",
    },
    {
        "id": 2,
        "job_title": "Java高级工程师",
        "department": "技术部",
        "required_skills": ["Java", "Spring Boot", "Spring Cloud", "MySQL", "Redis", "Kafka"],
        "min_years": 5,
        "required_degree": "本科",
        "job_description": "负责公司核心交易系统的架构设计与开发,基于 Spring Cloud 构建微服务体系。"
                           "要求精通 Java 编程,深入理解 JVM 原理,熟悉分布式系统设计,有高并发场景实战经验。",
        "status": "open",
        "create_time": "2025-03-20",
    },
    {
        "id": 3,
        "job_title": "Go后端工程师",
        "department": "技术部",
        "required_skills": ["Go", "Gin", "Kubernetes", "gRPC", "MySQL"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责高并发微服务研发,使用 Go + Gin 构建高性能 API,基于 gRPC 做服务间通信。"
                           "要求深入理解 Go 并发模型与内存管理,有云原生项目经验。",
        "status": "open",
        "create_time": "2025-03-23",
    },
    {
        "id": 4,
        "job_title": "C++开发工程师",
        "department": "技术部",
        "required_skills": ["C++", "Linux", "CMake", "多线程", "网络编程"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责底层系统软件研发,涉及高性能计算、网络框架、存储引擎等方向。"
                           "要求精通 Modern C++(C++14/17),熟悉 Linux 环境下的性能调优。",
        "status": "open",
        "create_time": "2025-03-24",
    },

    # ============ AI 实验室 ============
    {
        "id": 5,
        "job_title": "Agent开发工程师",
        "department": "AI实验室",
        "required_skills": ["Python", "LangChain", "LangGraph", "LLM", "RAG", "Prompt工程"],
        "min_years": 2,
        "required_degree": "本科",
        "job_description": "负责企业级 Agent 应用的研发,基于 LangGraph 构建多智能体协作系统,"
                           "设计工具调用、RAG 检索增强、结构化输出等核心能力。"
                           "要求熟悉 LangChain/LangGraph 框架,有大模型应用落地经验,了解 ReAct、Supervisor 等 Agent 模式。",
        "status": "open",
        "create_time": "2025-03-05",
    },
    {
        "id": 6,
        "job_title": "算法工程师",
        "department": "AI实验室",
        "required_skills": ["Python", "PyTorch", "TensorFlow", "NLP", "Transformer", "LLM"],
        "min_years": 3,
        "required_degree": "硕士",
        "job_description": "负责大语言模型的预训练、微调与对齐研究,包括 SFT、RLHF 等算法优化。"
                           "要求熟悉 PyTorch、Transformer 架构,深入理解注意力机制,有顶会论文或开源项目经验优先。",
        "status": "open",
        "create_time": "2025-03-10",
    },
    {
        "id": 7,
        "job_title": "CV算法工程师",
        "department": "AI实验室",
        "required_skills": ["Python", "PyTorch", "OpenCV", "目标检测", "图像分割", "YOLO"],
        "min_years": 2,
        "required_degree": "硕士",
        "job_description": "负责计算机视觉算法研发,包括目标检测、图像分割、OCR 等方向。"
                           "要求熟悉主流检测/分割模型(YOLO/Mask R-CNN/DETR),有实际项目落地经验。",
        "status": "open",
        "create_time": "2025-03-25",
    },
    {
        "id": 8,
        "job_title": "推荐算法工程师",
        "department": "AI实验室",
        "required_skills": ["Python", "机器学习", "推荐系统", "Spark", "TensorFlow"],
        "min_years": 3,
        "required_degree": "硕士",
        "job_description": "负责信息流推荐算法优化,涵盖召回、排序、重排全链路。"
                           "要求熟悉协同过滤、DSSM、DIN、DeepFM 等推荐模型,有亿级数据实战经验优先。",
        "status": "open",
        "create_time": "2025-03-26",
    },
    {
        "id": 9,
        "job_title": "NLP应用工程师",
        "department": "AI实验室",
        "required_skills": ["Python", "HuggingFace", "BERT", "LLM", "文本分类"],
        "min_years": 2,
        "required_degree": "本科",
        "job_description": "负责 NLP 应用落地,包括文本分类、NER、情感分析、知识图谱等。"
                           "要求熟悉 HuggingFace Transformers,有 BERT 系列模型微调经验。",
        "status": "open",
        "create_time": "2025-03-27",
    },

    # ============ 技术部 - 前端 ============
    {
        "id": 10,
        "job_title": "前端工程师",
        "department": "技术部",
        "required_skills": ["React", "TypeScript", "Vue", "Webpack", "CSS3", "HTML5"],
        "min_years": 2,
        "required_degree": "本科",
        "job_description": "负责 Web 前端应用开发,使用 React + TypeScript 构建现代化 SPA 应用。"
                           "要求熟练掌握 HTML5/CSS3/JavaScript,有 Vue 或 React 实战经验,熟悉前端工程化工具链 Webpack/Vite。",
        "status": "open",
        "create_time": "2025-03-12",
    },
    {
        "id": 11,
        "job_title": "小程序开发工程师",
        "department": "技术部",
        "required_skills": ["微信小程序", "Vue", "JavaScript", "Uni-app"],
        "min_years": 1,
        "required_degree": "本科",
        "job_description": "负责微信小程序与跨端应用开发,基于 Uni-app 或原生小程序框架。"
                           "要求熟悉小程序生命周期与组件化开发,了解 Vue 技术栈。",
        "status": "open",
        "create_time": "2025-03-28",
    },

    # ============ 数据部 ============
    {
        "id": 12,
        "job_title": "数据分析师",
        "department": "数据部",
        "required_skills": ["SQL", "Python", "Pandas", "Tableau", "Excel"],
        "min_years": 1,
        "required_degree": "本科",
        "job_description": "负责公司业务数据分析与可视化,使用 SQL 提取数据,Python 做数据处理,"
                           "Tableau 制作可视化报表。要求熟练 SQL 查询,了解 Pandas/NumPy 等数据处理库。",
        "status": "open",
        "create_time": "2025-03-18",
    },
    {
        "id": 13,
        "job_title": "大数据开发工程师",
        "department": "数据部",
        "required_skills": ["Hadoop", "Spark", "Hive", "Kafka", "Scala", "Java"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责公司数据仓库建设与离线/实时计算任务开发。"
                           "要求熟悉 Hadoop 生态、Spark/Flink 流批一体计算,有 TB 级数据处理经验。",
        "status": "open",
        "create_time": "2025-03-29",
    },

    # ============ 运维部 ============
    {
        "id": 14,
        "job_title": "DevOps工程师",
        "department": "运维部",
        "required_skills": ["Linux", "Kubernetes", "Docker", "Jenkins", "Prometheus"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责公司 CI/CD 流水线建设与维护,管理 Kubernetes 集群,优化服务部署架构。"
                           "要求熟悉 Linux 操作系统、Shell/Python 脚本、主流容器编排工具 K8s,有监控告警系统 Prometheus 经验。",
        "status": "open",
        "create_time": "2025-03-15",
    },
    {
        "id": 15,
        "job_title": "SRE稳定性工程师",
        "department": "运维部",
        "required_skills": ["Linux", "Python", "Go", "Kubernetes", "Prometheus", "Grafana"],
        "min_years": 4,
        "required_degree": "本科",
        "job_description": "负责线上系统稳定性保障,构建可观测性体系,主导故障应急与容量规划。"
                           "要求有大规模集群运维经验,熟悉 SLO/SLI 体系建设。",
        "status": "open",
        "create_time": "2025-03-30",
    },

    # ============ 质量部 ============
    {
        "id": 16,
        "job_title": "测试工程师",
        "department": "质量部",
        "required_skills": ["Python", "Selenium", "JMeter", "Pytest", "SQL"],
        "min_years": 2,
        "required_degree": "本科",
        "job_description": "负责产品质量保障工作,编写自动化测试脚本(Python + Pytest/Selenium),"
                           "使用 JMeter 做性能测试。要求熟悉软件测试理论,掌握至少一门编程语言。",
        "status": "open",
        "create_time": "2025-03-22",
    },
    {
        "id": 17,
        "job_title": "测试开发工程师",
        "department": "质量部",
        "required_skills": ["Python", "Java", "测试平台", "Django", "Pytest", "CI/CD"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责公司测试平台研发,构建自动化测试框架与工具链。"
                           "要求熟悉测试平台架构设计,有从 0 到 1 搭建测试工具链的经验。",
        "status": "open",
        "create_time": "2025-03-31",
    },

    # ============ 产品部 / 移动端 ============
    {
        "id": 18,
        "job_title": "产品经理",
        "department": "产品部",
        "required_skills": ["Axure", "Visio", "SQL", "数据分析", "用户研究"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责互联网产品的规划与设计,撰写 PRD 文档,协调研发与设计资源推进产品迭代。"
                           "要求熟练使用 Axure/Visio 等原型工具,有较强的数据分析能力和用户洞察力。",
        "status": "open",
        "create_time": "2025-03-20",
    },
    {
        "id": 19,
        "job_title": "Android开发工程师",
        "department": "技术部",
        "required_skills": ["Java", "Kotlin", "Android", "Jetpack", "Flutter"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责 Android 客户端研发,使用 Kotlin + Jetpack 组件化架构。"
                           "要求熟悉 Android 性能优化、跨平台 Flutter 经验优先。",
        "status": "open",
        "create_time": "2025-04-01",
    },
    {
        "id": 20,
        "job_title": "iOS开发工程师",
        "department": "技术部",
        "required_skills": ["Swift", "Objective-C", "iOS", "SwiftUI", "Combine"],
        "min_years": 3,
        "required_degree": "本科",
        "job_description": "负责 iOS 客户端研发,使用 Swift + SwiftUI 构建现代化应用。"
                           "要求深入理解 iOS 运行机制,有组件化与性能优化经验。",
        "status": "open",
        "create_time": "2025-04-02",
    },
]

SAMPLE_RESUMES = [
    # ============ 强匹配 case(技能/学历/经验完全对口)============
    {
        "id": 1,
        "name": "张三",
        "skills": ["Python", "LangChain", "LangGraph", "FastAPI", "PostgreSQL", "Docker", "LLM"],
        "years_of_experience": 3,
        "degree": "硕士",
        "project_experience": "企业级多Agent协作系统 - 主程 - Python/LangGraph - 支撑3个子Agent;"
                              "RAG知识库 - 主程 - LangChain/Milvus - 召回准确率92%",
        "job_intention": "Agent开发工程师",
        "source_email": "zhangsan@example.com",
        "parse_time": "2025-03-25",
    },
    {
        "id": 2,
        "name": "李四",
        "skills": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "Kubernetes"],
        "years_of_experience": 4,
        "degree": "本科",
        "project_experience": "电商平台后端 - 主程 - Python/FastAPI/PG - 支撑日活50万;"
                              "订单系统重构 - 架构师 - 微服务/K8s - 提升吞吐3倍",
        "job_intention": "Python后端工程师",
        "source_email": "lisi@example.com",
        "parse_time": "2025-03-26",
    },
    {
        "id": 3,
        "name": "王五",
        "skills": ["Python", "PyTorch", "TensorFlow", "NLP", "Transformer", "LLM"],
        "years_of_experience": 3,
        "degree": "硕士",
        "project_experience": "智能客服系统 - 算法工程师 - RAG/LangChain - 准确率92%;"
                              "多模态搜索 - 主程 - CLIP/Transformer - 召回率提升40%",
        "job_intention": "算法工程师",
        "source_email": "wangwu@example.com",
        "parse_time": "2025-03-27",
    },
    {
        "id": 4,
        "name": "赵六",
        "skills": ["React", "TypeScript", "Vue", "Webpack", "CSS3"],
        "years_of_experience": 2,
        "degree": "本科",
        "project_experience": "后台管理系统 - 前端 - React/AntD - 200+页面;"
                              "H5营销页 - 主程 - Vue/Vite - 支撑百万UV",
        "job_intention": "前端工程师",
        "source_email": "zhaoliu@example.com",
        "parse_time": "2025-03-28",
    },
    {
        "id": 5,
        "name": "钱七",
        "skills": ["Java", "Spring Boot", "Spring Cloud", "MySQL", "Redis", "Kafka"],
        "years_of_experience": 6,
        "degree": "本科",
        "project_experience": "交易系统 - 架构师 - Spring Cloud - 支撑双十一峰值;"
                              "支付中台 - 高级工程师 - Kafka/MySQL - TPS 2万+",
        "job_intention": "Java高级工程师",
        "source_email": "qianqi@example.com",
        "parse_time": "2025-03-29",
    },

    # ============ 中等匹配 case(部分技能对口)============
    {
        "id": 6,
        "name": "孙八",
        "skills": ["Go", "Gin", "MySQL", "Docker", "Kubernetes"],
        "years_of_experience": 2,
        "degree": "本科",
        "project_experience": "网关系统 - 后端 - Go/Gin - QPS 5000;"
                              "服务治理 - 工程师 - K8s/etcd - 接入100+服务",
        "job_intention": "Go后端工程师",
        "source_email": "sunba@example.com",
        "parse_time": "2025-03-30",
    },
    {
        "id": 7,
        "name": "周九",
        "skills": ["Python", "OpenCV", "PyTorch", "YOLO", "目标检测"],
        "years_of_experience": 2,
        "degree": "硕士",
        "project_experience": "工业质检系统 - 算法工程师 - YOLOv5/PyTorch - 准确率95%;"
                              "OCR 文字识别 - 主程 - CRNN - 部署到 10+客户",
        "job_intention": "CV算法工程师",
        "source_email": "zhoujiu@example.com",
        "parse_time": "2025-03-31",
    },
    {
        "id": 8,
        "name": "吴十",
        "skills": ["Python", "机器学习", "Spark", "推荐系统", "SQL"],
        "years_of_experience": 4,
        "degree": "硕士",
        "project_experience": "电商推荐 - 算法工程师 - DeepFM/DIN - CTR 提升15%;"
                              "召回链路重构 - 主程 - Spark/DSSM - 召回率提升20%",
        "job_intention": "推荐算法工程师",
        "source_email": "wushi@example.com",
        "parse_time": "2025-04-01",
    },
    {
        "id": 9,
        "name": "郑十一",
        "skills": ["Linux", "Kubernetes", "Docker", "Jenkins", "Python", "Prometheus"],
        "years_of_experience": 3,
        "degree": "本科",
        "project_experience": "CI/CD 平台 - DevOps - Jenkins/K8s - 接入 50+ 项目;"
                              "监控告警 - 主程 - Prometheus/Grafana - 覆盖 200+ 节点",
        "job_intention": "DevOps工程师",
        "source_email": "zheng11@example.com",
        "parse_time": "2025-04-02",
    },
    {
        "id": 10,
        "name": "王十二",
        "skills": ["SQL", "Python", "Pandas", "Hive", "Tableau"],
        "years_of_experience": 1,
        "degree": "本科",
        "project_experience": "用户增长分析 - 数据分析师 - SQL/Tableau - 支持 3 个业务线;"
                              "用户画像建设 - 工程师 - Hive/Pandas - 标签 200+",
        "job_intention": "数据分析师",
        "source_email": "wang12@example.com",
        "parse_time": "2025-04-03",
    },

    # ============ 弱匹配 / 跨方向 case(用于测试过滤能力)============
    {
        "id": 11,
        "name": "冯十三",
        "skills": ["Python", "Selenium", "Pytest", "JMeter", "SQL"],
        "years_of_experience": 2,
        "degree": "本科",
        "project_experience": "测试平台 - 测试工程师 - Pytest/Selenium - 覆盖 80% 核心链路;"
                              "性能压测 - 主程 - JMeter - 发现 3 个生产瓶颈",
        "job_intention": "测试工程师",
        "source_email": "feng13@example.com",
        "parse_time": "2025-04-04",
    },
    {
        "id": 12,
        "name": "陈十四",
        "skills": ["Axure", "Visio", "SQL", "用户研究", "数据分析"],
        "years_of_experience": 3,
        "degree": "本科",
        "project_experience": "电商 App 产品 - 产品经理 - DAU 从 50 万提升到 200 万;"
                              "会员体系 - Owner - PRD/原型 - 转化率提升 30%",
        "job_intention": "产品经理",
        "source_email": "chen14@example.com",
        "parse_time": "2025-04-05",
    },
    {
        "id": 13,
        "name": "褚十五",
        "skills": ["Java", "Kotlin", "Android", "Jetpack", "Flutter"],
        "years_of_experience": 4,
        "degree": "本科",
        "project_experience": "电商 Android - 高级工程师 - Kotlin/Jetpack - DAU 500万;"
                              "Flutter 跨端 - 主程 - Flutter/Dart - 复用率 70%",
        "job_intention": "Android开发工程师",
        "source_email": "chu15@example.com",
        "parse_time": "2025-04-06",
    },
    {
        "id": 14,
        "name": "卫十六",
        "skills": ["Hadoop", "Spark", "Hive", "Kafka", "Scala"],
        "years_of_experience": 3,
        "degree": "本科",
        "project_experience": "数仓建设 - 大数据工程师 - Hive/Spark - 数据量 50TB;"
                              "实时数仓 - 主程 - Kafka/Flink - 延迟 < 1分钟",
        "job_intention": "大数据开发工程师",
        "source_email": "wei16@example.com",
        "parse_time": "2025-04-07",
    },

    # ============ 不匹配 case(用于测试 reject 能力)============
    {
        "id": 15,
        "name": "蒋十七",
        "skills": ["JavaScript", "HTML", "CSS", "jQuery", "Bootstrap"],
        "years_of_experience": 1,
        "degree": "大专",
        "project_experience": "学校官网 - 前端 - HTML/CSS/JS - 维护性开发;"
                              "实训项目 - 学员 - jQuery - 实现简单 CRUD",
        "job_intention": "前端实习生",
        "source_email": "jiang17@example.com",
        "parse_time": "2025-04-08",
    },
]


# ============ 文本拼装 ============
def job_to_text(job: dict) -> str:
    return (
        f"职位:{job['job_title']}\n"
        f"部门:{job['department']}\n"
        f"技能要求:{','.join(job['required_skills'])}\n"
        f"学历要求:{job['required_degree']}\n"
        f"经验要求:{job['min_years']}年以上\n"
        f"岗位描述:{job['job_description']}"
    )


def resume_to_text(r: dict) -> str:
    return (
        f"求职意向:{r['job_intention']}\n"
        f"技能:{','.join(r['skills'])}\n"
        f"学历:{r['degree']}\n"
        f"工作年限:{r['years_of_experience']}年\n"
        f"项目经历:{r['project_experience']}"
    )


# ============ 批量插入 ============
def insert_jobs():
    texts = [job_to_text(j) for j in SAMPLE_JOBS]
    print(f"[INFO] 批量向量化 {len(texts)} 条岗位 ...")
    vectors = encode_batch(texts, is_query=False)

    records = []
    for job, vec in zip(SAMPLE_JOBS, vectors):
        records.append({
            "id":              job["id"],
            "vector":          vec,
            "job_title":       job["job_title"],
            "department":      job["department"],
            "required_skills": json.dumps(job["required_skills"], ensure_ascii=False),
            "min_years":       job["min_years"],
            "required_degree": job["required_degree"],
            "job_description": job["job_description"],
            "status":          job["status"],
            "create_time":     job["create_time"],
        })
    client.insert(collection_name=JOB_COLLECTION, data=records)
    print(f"[INFO] {JOB_COLLECTION} 插入 {len(records)} 条岗位数据")


def insert_resumes():
    texts = [resume_to_text(r) for r in SAMPLE_RESUMES]
    print(f"[INFO] 批量向量化 {len(texts)} 条简历 ...")
    vectors = encode_batch(texts, is_query=False)

    records = []
    for r, vec in zip(SAMPLE_RESUMES, vectors):
        records.append({
            "id":                  r["id"],
            "vector":              vec,
            "name":                r["name"],
            "skills":              json.dumps(r["skills"], ensure_ascii=False),
            "years_of_experience": r["years_of_experience"],
            "degree":              r["degree"],
            "project_experience":  r["project_experience"],
            "job_intention":       r["job_intention"],
            "source_email":        r["source_email"],
            "parse_time":          r["parse_time"],
        })
    client.insert(collection_name=RESUME_COLLECTION, data=records)
    print(f"[INFO] {RESUME_COLLECTION} 插入 {len(records)} 条简历数据")


# ============ 端到端验证(向量召回 + Rerank 精排) ============
def smoke_test():
    """
    用「张三」的简历 → 向量召回 Top5 岗位 → Reranker 精排 Top3
    这是 HR_Email_Agent 的 RAG 匹配核心链路
    """
    print("\n" + "=" * 60)
    print("[SMOKE TEST] 简历→岗位 匹配验证(向量召回 + Rerank)")
    print("=" * 60)

    r = SAMPLE_RESUMES[0]  # 张三
    query_text = resume_to_text(r)
    print(f"\n候选人: {r['name']}  求职意向: {r['job_intention']}")
    print(f"技能: {','.join(r['skills'])}")

    # Step 1: 向量召回 Top5
    query_vec = encode(query_text, is_query=True)
    recall = client.search(
        collection_name=JOB_COLLECTION,
        data=[query_vec],
        limit=5,
        output_fields=["job_title", "required_skills", "min_years", "required_degree", "job_description"],
    )
    print("\n[Step 1] 向量召回 Top5:")
    candidates = []
    for i, hit in enumerate(recall[0]):
        ent = hit["entity"]
        candidates.append((ent["job_title"], ent["job_description"]))
        print(f"  {i+1}. {ent['job_title']:20s}  cosine={hit['distance']:.4f}")

    # Step 2: Reranker 精排 Top3
    print("\n[Step 2] Reranker 精排 Top3:")
    docs = [c[1] for c in candidates]  # 用岗位描述作为 rerank 文档
    rerank_results = rerank(query_text, docs, top_k=3)
    for rank, (orig_idx, score) in enumerate(rerank_results, 1):
        title = candidates[orig_idx][0]
        print(f"  Top{rank}. {title:20s}  rerank_score={score:.4f}")


# ============ 主流程 ============
if __name__ == "__main__":
    print("=" * 60)
    print("Milvus 向量数据库初始化 - 简历匹配(本地模型版)")
    print("=" * 60)

    create_collection(JOB_COLLECTION,    build_job_schema())
    create_collection(RESUME_COLLECTION, build_resume_schema())

    insert_jobs()
    insert_resumes()

    print("\n[统计]")
    job_stats = client.get_collection_stats(JOB_COLLECTION)
    resume_stats = client.get_collection_stats(RESUME_COLLECTION)
    print(f"  {JOB_COLLECTION}:    {job_stats.get('row_count', '?')} 条")
    print(f"  {RESUME_COLLECTION}: {resume_stats.get('row_count', '?')} 条")

    smoke_test()

    print("\n[完成] Milvus 初始化成功,可被 HR_Email_Agent 使用")
