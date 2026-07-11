"""FunASR 本地 ASR 最小示例: 预处理音频 → 加载模型 → 转写。
用法: python test_asr_load.py <音频文件路径>

自动把任意采样率/声道的 wav/mp3/flac/ogg 转成 16kHz mono wav (paraformer 要求)。
  · soundfile + libsndfile 1.2.2 原生读 mp3, 无需 ffmpeg
  · m4a/aac 等容器格式不支持, 需先装 ffmpeg 手动转
  · 重采样用 scipy.resample_poly (带抗混叠)
噪音 (torch_complex/ffmpeg/jieba/tqdm) 被 quiet() 吞掉, 出错才放出。"""
import os
import sys
import io
import contextlib
import tempfile

# 相对脚本目录解析模型路径: scripts/ 上一级是 agent-system 根
BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "agents", "models", "asr"))


@contextlib.contextmanager
def quiet():
    """吞掉 funasr 的 stdout/stderr 噪音; 抛异常时原样放出便于排查。"""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield
    except Exception:
        sys.stdout.write(out.getvalue())
        sys.stderr.write(err.getvalue())
        raise


def ensure_16k_mono(input_path):
    """返回 (使用路径, 临时文件路径或None)。
    输入已是 16kHz mono 直接用原文件; 否则转码到临时 16kHz mono wav。"""
    import soundfile as sf
    from scipy.signal import resample_poly
    from math import gcd

    info = sf.info(input_path)
    if info.samplerate == 16000 and info.channels == 1:
        print(f"音频已是 16kHz mono, 无需转换", flush=True)
        return input_path, None

    print(f"检测到 {info.samplerate}Hz / {info.channels}声道 → 转换为 16kHz mono...", flush=True)
    data, sr = sf.read(input_path, dtype="float32", always_2d=True)  # (frames, channels)
    data = data.mean(axis=1)                    # 多声道取平均 → 单声道
    if sr != 16000:                             # 重采样到 16k
        g = gcd(int(sr), 16000)
        data = resample_poly(data, 16000 // g, int(sr) // g)

    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    sf.write(tmp, data, 16000, subtype="PCM_16")
    return tmp, tmp


def main():
    audio = sys.argv[1] if len(sys.argv) > 1 else None
    if not audio or not os.path.isfile(audio):
        print(f"用法: python {os.path.basename(__file__)} <音频文件路径>")
        print("  支持 wav/mp3/flac/ogg (任意采样率/声道), 自动转 16kHz mono")
        print("  m4a/aac 需先装 ffmpeg 手动转: ffmpeg -i in.m4a -ar 16000 -ac 1 out.wav")
        sys.exit(1)

    # [1] 预处理 (转 16k mono)
    try:
        wav_16k, tmp = ensure_16k_mono(audio)
    except Exception as e:
        print(f"读取/转换音频失败: {e}")
        print("若为 m4a/aac 等格式, 需先装 ffmpeg 转码后再试。")
        sys.exit(1)

    try:
        # [2] 加载模型 + 转写
        print("加载模型中 (首次约 10~30s)...", flush=True)
        with quiet():
            from funasr import AutoModel
            model = AutoModel(
                model=os.path.join(BASE, "paraformer-zh"),
                vad_model=os.path.join(BASE, "fsmn-vad"),
                punc_model=os.path.join(BASE, "ct-punc"),
                disable_update=True,
            )
            res = model.generate(input=wav_16k, batch_size_s=300, hotword="会议 纪要")

        print("\n转写结果:\n")
        print(res[0].get("text", ""))
    finally:
        # [3] 清理临时文件 (Windows 偶发文件锁, 失败无妨)
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except PermissionError:
                pass


if __name__ == "__main__":
    main()
