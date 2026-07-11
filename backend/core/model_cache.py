"""模型缓存(agent-system/backend/core/model_cache.py)

集中预加载三个「重模型」,用懒加载单例避免每次检索都重新实例化:
  · get_embedding_function() —— pymilvus 的 SentenceTransformerEmbeddingFunction
                                 (带 ._encode_query(text)->list[float],自动加 BGE 查询前缀)
  · get_reranker()           —— sentence_transformers.CrossEncoder(.predict(pairs)->scores)
  · get_db_client()          —— pymilvus.MilvusClient(.search(...))

被 agents/Knowledge_Base_Agent.py 与 agents/tools/HR_Email_tools.py 经
sys.path 指向 backend/core 后 import:
    from model_cache import get_embedding_function, get_reranker, get_db_client

构造方式直接照搬项目现有脚本:
  · embedding / db_client ← scripts/setup_knowledge_base.py 的 get_embedder / get_client
  · reranker              ← scripts/setup_knowledge_base.py 的 CrossEncoder 用法
配置统一读 agent_config(.env 驱动)。

线程安全:后端 SSE + asyncio.to_thread 会并发触发检索,用「双重检查锁」保证单例。
"""
import os
import sys
import threading

# 让 `from my_config import agent_config` 可解析:把 agents/ 加到 sys.path。
# 本文件在 agent-system/backend/core/,../../agents 即 agent-system/agents。
_AGENTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "agents"))
if os.path.isdir(_AGENTS_DIR) and _AGENTS_DIR not in sys.path:
    sys.path.insert(0, _AGENTS_DIR)

from my_config import agent_config  # noqa: E402

# agent-system 根目录(本文件在 backend/core/,上两级)
_ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _resolve_model_path(raw):
    """.env 里的模型路径常是相对的(如 ./models/xxx),随 cwd 漂移——
    web 后端运行时 cwd=web/backend,原样 isdir 会失败,白白触发 HF 在线下载。
    依次试:原样 → 拼 agent-system 根 → 拼 agents/,命中即返回绝对路径;都失败返回 None。"""
    if not raw:
        return None
    for c in (raw, os.path.join(_ROOT_DIR, raw), os.path.join(_AGENTS_DIR, raw)):
        if c and os.path.isdir(c):
            return os.path.abspath(c)
    return None


# 模块级单例 + 锁
_lock = threading.Lock()
_embedding_function = None
_reranker = None
_db_client = None
_asr_model = None


def get_embedding_function():
    """BGE embedding。优先 agent_config.embedding_model_path 的本地模型,
    路径无效则 fallback HuggingFace 在线 BAAI/bge-large-zh-v1.5。"""
    global _embedding_function
    if _embedding_function is None:
        with _lock:
            if _embedding_function is None:  # 双重检查:拿到锁后再确认一次
                from pymilvus.model.dense import SentenceTransformerEmbeddingFunction

                local_path = _resolve_model_path(agent_config.embedding_model_path)
                if local_path:
                    print(f"[model_cache] embedding 本地模型: {local_path}", flush=True)
                    _embedding_function = SentenceTransformerEmbeddingFunction(model_name=local_path)
                else:
                    fallback = "BAAI/bge-large-zh-v1.5"
                    print(f"[model_cache] 本地 embedding 路径无效({agent_config.embedding_model_path}),"
                          f"fallback HF 在线: {fallback}(首次约 1.3GB)", flush=True)
                    _embedding_function = SentenceTransformerEmbeddingFunction(model_name=fallback)
    return _embedding_function


def get_reranker():
    """BGE 重排器(CrossEncoder)。.predict([(query, text), ...])->scores。"""
    global _reranker
    if _reranker is None:
        with _lock:
            if _reranker is None:
                from sentence_transformers import CrossEncoder

                path = _resolve_model_path(agent_config.rerank_model_path) or "BAAI/bge-reranker-base"
                print(f"[model_cache] reranker: {path}", flush=True)
                _reranker = CrossEncoder(path)
    return _reranker


def get_db_client():
    """Milvus 客户端(单例)。连接参数镜像 scripts/setup_knowledge_base.py:get_client()。"""
    global _db_client
    if _db_client is None:
        with _lock:
            if _db_client is None:
                from pymilvus import MilvusClient

                print(f"[model_cache] 连接 Milvus: uri={agent_config.uri} db={agent_config.db_name}", flush=True)
                _db_client = MilvusClient(
                    uri=agent_config.uri,
                    token=agent_config.token,
                    db_name=agent_config.db_name,
                )
    return _db_client


def get_asr_model():
    """FunASR 长语音套件(paraformer+vad+punc)单例。返回 funasr.AutoModel。
    三个本地路径从 agent_config 读, 经 _resolve_model_path 解析(同 embedding/reranker)。
    音频需 16kHz mono —— 调用方负责预处理(model_cache 不碰音频文件)。"""
    global _asr_model
    if _asr_model is None:
        with _lock:
            if _asr_model is None:  # 双重检查:拿到锁后再确认一次
                from funasr import AutoModel

                m = _resolve_model_path(agent_config.asr_model_path)
                v = _resolve_model_path(agent_config.asr_vad_model_path)
                p = _resolve_model_path(agent_config.asr_punc_model_path)
                if not (m and v and p):
                    raise RuntimeError(
                        "ASR 本地模型路径无效,检查 .env 的 "
                        f"ASR_MODEL_PATH={agent_config.asr_model_path} / "
                        f"ASR_VAD_MODEL_PATH={agent_config.asr_vad_model_path} / "
                        f"ASR_PUNC_MODEL_PATH={agent_config.asr_punc_model_path}"
                    )
                print(f"[model_cache] ASR: paraformer={m}\n"
                      f"[model_cache]      vad={v}\n"
                      f"[model_cache]      punc={p}", flush=True)
                _asr_model = AutoModel(
                    model=m, vad_model=v, punc_model=p, disable_update=True
                )
    return _asr_model
