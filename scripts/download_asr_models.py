"""下载 FunASR 会议长语音套件到本地 (agents/models/asr/)

三个模型组合是 FunASR 长语音标准配方:
  · paraformer-zh —— 中文 ASR (非自回归, CPU 上也快)
  · fsmn-vad      —— 语音活动检测, 把长录音自动切成短段
  · ct-punc       —— 标点恢复 (会议转写没标点没法读)

用 modelscope (国内、免翻墙、已装) 下载到 agents/models/asr/<名字>/。
之后 FunASR AutoModel 直接吃本地目录路径即可离线加载。
"""
import os
import sys
from modelscope import snapshot_download

# 本脚本在 agent-system/scripts/, 上一级是 agent-system 根
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGET = os.path.join(ROOT, "agents", "models", "asr")

# (本地子目录名, ModelScope 模型 ID)
# 注: 原 task8145 版已被官方下架(404), 改用 vocab8404 版 (FunASR 官方 AutoModel 示例同款)
MODELS = [
    ("paraformer-zh", "iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch"),
    ("fsmn-vad",      "iic/speech_fsmn_vad_zh-cn-16k-common-pytorch"),
    ("ct-punc",       "iic/punc_ct-transformer_cn-en-common-vocab471067-large"),
]


def main():
    os.makedirs(TARGET, exist_ok=True)
    print(f"[target] {TARGET}", flush=True)

    failures = []
    for name, mid in MODELS:
        local_dir = os.path.join(TARGET, name)
        if os.path.exists(local_dir) and os.listdir(local_dir):
            print(f"[skip] {name} 已存在: {local_dir}", flush=True)
            continue
        print(f"[download] {name}  <-  {mid}", flush=True)
        try:
            snapshot_download(mid, local_dir=local_dir)
            print(f"[done] {name} -> {local_dir}", flush=True)
        except Exception as e:
            print(f"[FAIL] {name} ({mid}): {e}", flush=True, file=sys.stderr)
            failures.append(name)

    print("ALL DONE" if not failures else f"DONE WITH FAILURES: {failures}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
