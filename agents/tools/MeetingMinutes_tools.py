from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from my_config import agent_config
from define.define_state import meetingminutes_schema
from define.define_prompt import meeting_parse_llm_prompt
import asyncio
import os
import tempfile

# 会议纪要解析 LLM: 复杂结构化抽取, 用 high_model(glm-5.1), 输出结构受 meetingminutes_schema 约束。
# 想省钱换 base_model(glm-4-flash) 可改 model=agent_config.base_model_name, 但复杂 schema 抽取可能偏弱。
meeting_parse_llm = ChatOpenAI(
    model=agent_config.high_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).with_structured_output(meetingminutes_schema, method='json_schema')

# 全局并发限制: 同时最多 3 个 LLM 请求(避免 GLM 429), 与 HR_Email_tools 一致
sem = asyncio.Semaphore(3)


def _get_asr_model():
    """从模型缓存获取 FunASR 单例(懒加载、线程安全)。
    镜像 HR_Email_tools._get_kb_models 的 sys.path 注入方式。"""
    import sys
    backend_core_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend/core"))
    if backend_core_dir not in sys.path:
        sys.path.insert(0, backend_core_dir)
    from model_cache import get_asr_model
    return get_asr_model()


def _ensure_16k_mono(input_path):
    """音频预处理: 转成 paraformer 要求的 16kHz mono wav。
    已合规(16k mono)直接返回原路径(无临时文件); 否则转码到临时 wav。
    返回 (使用路径, 临时文件路径或None)。
    支持 wav/mp3/flac/ogg(libsndfile 1.2.2 原生读 mp3); m4a/aac 需 ffmpeg, 读不了会抛异常。"""
    import soundfile as sf
    from scipy.signal import resample_poly
    from math import gcd

    info = sf.info(input_path)
    if info.samplerate == 16000 and info.channels == 1:
        return input_path, None

    data, sr = sf.read(input_path, dtype="float32", always_2d=True)  # (frames, channels)
    data = data.mean(axis=1)                    # 多声道取平均 → 单声道
    if sr != 16000:                             # 重采样到 16k(抗混叠)
        g = gcd(int(sr), 16000)
        data = resample_poly(data, 16000 // g, int(sr) // g)

    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    sf.write(tmp, data, 16000, subtype="PCM_16")
    return tmp, tmp


@tool
async def audio_to_text(audio_file_path: str) -> str:
    '''将会议录音文件转成文字逐字稿。
    入参 audio_file_path 为音频文件本地路径(支持 wav/mp3/flac/ogg,任意采样率声道会自动转 16kHz mono)。
    返回带标点的完整转写文本。'''
    if not audio_file_path or not os.path.isfile(audio_file_path):
        return f"错误: 找不到音频文件 '{audio_file_path}',请确认路径正确。"

    # 1. 预处理到 16k mono(同步 IO+CPU, 丢线程池)
    try:
        wav_16k, tmp = await asyncio.to_thread(_ensure_16k_mono, audio_file_path)
    except Exception as e:
        return f"音频读取/转换失败: {e}。若为 m4a/aac 格式,请先用 ffmpeg 转成 wav(mp3/wav/flac/ogg 可直接处理)。"

    try:
        # 2. ASR 推理(同步 CPU, 丢线程池避免阻塞事件循环)
        asr_model = _get_asr_model()

        def _transcribe():
            res = asr_model.generate(
                input=wav_16k, batch_size_s=300,
                hotword="会议 纪要 待办 决议 负责 截止 计划",
            )
            return res[0].get("text", "") if res else ""

        text = await asyncio.to_thread(_transcribe)
    finally:
        # 3. 清理临时文件(Windows 偶发文件锁, 失败无妨)
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except PermissionError:
                pass
    return text or "(未识别到语音内容)"


@tool
async def parse_text(text: str) -> meetingminutes_schema:
    '''把会议文字内容(逐字稿/速记)解析成结构化会议纪要。
    入参 text 为会议文字内容(通常是 audio_to_text 的转写结果)。
    返回结构化会议纪要(会议主题/类型/与会人/决议/待办事项/遗留问题)。'''
    if not text or not text.strip():
        return meetingminutes_schema(
            text_content="未识别到有效的会议内容,请提供更清晰的会议录音或逐字稿",
            meeting_topic="未明确", meeting_type="未明确",
            participants=[], decisions=[], action_items=[], open_issues=[],
            has_meeting_content=False,
        )

    async with sem:  # 限流避免 429
        result = await meeting_parse_llm.ainvoke([
            SystemMessage(content=meeting_parse_llm_prompt),
            HumanMessage(content=f"请解析以下会议内容并生成结构化会议纪要:\n\n{text}"),
        ])
    return result


tools = [audio_to_text, parse_text]
