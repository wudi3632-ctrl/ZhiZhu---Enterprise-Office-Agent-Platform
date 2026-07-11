from dotenv import load_dotenv
import os
# override=True 确保 .env 文件的值优先于系统环境变量
load_dotenv(override=True)

#LLM config
high_model_name = os.getenv('HIGH_MODEL_NAME')
mid_model_name = os.getenv('MID_MODEL_NAME')
base_model_name = os.getenv('BASE_MODEL_NAME')
api_key = os.getenv('API_KEY')
base_url = os.getenv('BASE_URL')
temperature = os.getenv('TEMPERATURE')

# 输出 token 上限（防止 API 默认值过小导致输出被截断）
# GLM 系列默认 max_tokens 仅 1024，json_mode 下 JSON 结构开销约 50-100 token，
# 长 content 字段极易触及上限 → JSON 从中间断裂 → content 被截断
# 设为 8192 足够覆盖长回复 + JSON 开销
max_tokens = int(os.getenv('MAX_TOKENS', '8192'))

#compact config
compact_tokens = int(os.getenv('COMPACT_TOKENS'))

#email config
email_addr = os.getenv('EMAIL_ADDR')
auth_code = os.getenv('AUTH_CODE')

#milvus config
uri = os.getenv('URI')
token = os.getenv('TOKEN')
db_name = os.getenv('DB_NAME')

#model config
embedding_model_path = os.getenv('EMBEDDING_MODEL_PATH')
rerank_model_path = os.getenv('RERANK_MODEL_PATH')

#会议纪要 ASR 模型路径 (FunASR: paraformer + vad + punc)
asr_model_path = os.getenv('ASR_MODEL_PATH')
asr_vad_model_path = os.getenv('ASR_VAD_MODEL_PATH')
asr_punc_model_path = os.getenv('ASR_PUNC_MODEL_PATH')

#tavily config
tavily_api_key = os.getenv('TAVILY_API_KEY')


# ═════════════════════════════════════════════
# 企业级健壮性配置：重试 + 超时
# 所有值都从 .env 读取，未设置时用默认值
# 调用方用 agent_config.retry_config / agent_config.timeout_config 访问
# ═════════════════════════════════════════════

class RetryConfig:
    """重试策略配置（指数退避）。

    使用场景：LLM 调用、网络请求等偶发性失败的操作。
    成本控制：LLM 重试上限 3 次，避免无限循环烧 token。
    """
    # LLM 调用重试
    llm_max_retries: int = int(os.getenv('LLM_MAX_RETRIES', '3'))
    llm_retry_delay: float = float(os.getenv('LLM_RETRY_DELAY', '1.0'))
    llm_backoff_factor: float = float(os.getenv('LLM_BACKOFF_FACTOR', '2.0'))

    # 工具调用重试（更少，避免重复副作用，如发邮件）
    tool_max_retries: int = int(os.getenv('TOOL_MAX_RETRIES', '2'))
    tool_retry_delay: float = float(os.getenv('TOOL_RETRY_DELAY', '0.5'))

    # 单次重试最大等待（指数退避封顶）
    max_delay: float = float(os.getenv('RETRY_MAX_DELAY', '60.0'))


class TimeoutConfig:
    """超时配置（秒）。

    不同操作用不同超时：
      · supervisor LLM 路由是轻量分类任务 → 30s 够
      · 子 agent LLM 处理复杂任务（简历解析等）→ 60s
      · 工具调用（文件、搜索）→ 网络类 15s，本地 IO 5s
      · 向量检索 → 通常很快，5s
    """
    # LLM 超时
    llm_timeout: int = int(os.getenv('TIMEOUT_LLM', '30'))
    sub_llm_timeout: int = int(os.getenv('TIMEOUT_SUB_LLM', '60'))

    # 工具 / 网络超时
    tool_timeout: int = int(os.getenv('TIMEOUT_TOOL', '15'))
    network_timeout: int = int(os.getenv('TIMEOUT_NETWORK', '10'))
    file_io_timeout: int = int(os.getenv('TIMEOUT_FILE_IO', '5'))

    # 向量检索超时
    vector_search_timeout: int = int(os.getenv('TIMEOUT_VECTOR_SEARCH', '5'))

    # 邮件 IMAP/SMTP 超时
    mail_fetch_timeout: int = int(os.getenv('TIMEOUT_MAIL_FETCH', '45'))


# 模块级单例，调用方 from my_config import agent_config 后直接用
retry_config = RetryConfig()
timeout_config = TimeoutConfig()


# 创建 agent_config 对象，包含所有配置项
class AgentConfig:
    # LLM config
    high_model_name = high_model_name
    mid_model_name = mid_model_name
    base_model_name = base_model_name
    api_key = api_key
    base_url = base_url
    temperature = temperature
    max_tokens = max_tokens

    # compact config
    compact_tokens = compact_tokens

    # email config
    email_addr = email_addr
    auth_code = auth_code

    # milvus config
    uri = uri
    token = token
    db_name = db_name

    # model config
    embedding_model_path = embedding_model_path
    rerank_model_path = rerank_model_path

    # 会议纪要 ASR 模型路径
    asr_model_path = asr_model_path
    asr_vad_model_path = asr_vad_model_path
    asr_punc_model_path = asr_punc_model_path

    # tavily config
    tavily_api_key = tavily_api_key

    # robust config
    retry_config = retry_config
    timeout_config = timeout_config


agent_config = AgentConfig()