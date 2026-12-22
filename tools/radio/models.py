"""署名の代わりに固定リビジョンと既知の重みの SHA-256 を照合する。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import subprocess

# リポジトリ内の Python コードは取得・実行しない。
MODELS = {
    "mos": (
        "OpenVoiceOS-Model-Exports/utmos-onnx",
        "ff41b8f440cb12ecda18261f9ff7326d058275ce",
        {"utmos22_strong.onnx": "ece7ddb0999d0f12ffe8d7586b3618b8b6fa89269b5152288e4440d686409f69"},
    ),
    "asr": (
        "mlx-community/whisper-large-v3-turbo",
        "a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb",
        {
            "config.json": "",
            "weights.safetensors": "951ed3fc1203e6a62467abb2144a96ce7eafca8fa77e3704fdb8635ff3e7f8a6",
        },
    ),
    "director": (
        "mlx-community/Qwen3-4B-Instruct-2507-4bit",
        "50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b",
        {
            "config.json": "", "model.safetensors.index.json": "", "added_tokens.json": "",
            "special_tokens_map.json": "", "tokenizer_config.json": "", "vocab.json": "",
            "merges.txt": "", "generation_config.json": "", "chat_template.jinja": "",
            "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
            "model.safetensors": "2a73c6c248601ab904e035548abd8e6abb65ea27dcb5f342fb0a8910eb44173f",
        },
    ),
}


def digest(path):
    """重みをメモリに展開せずに読み込む。"""
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(item):
    """公開ファイルを一時名で保存し、重みの不一致時は採用しない。"""
    base, kind, name = item
    repo, revision, files = MODELS[kind]
    target = base / kind / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and files[name] and digest(target) == files[name]:
        return
    tmp = target.with_suffix(target.suffix + ".partial")
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{name}"
    subprocess.run([
        "curl", "-q", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
        "--retry", "3", "--connect-timeout", "25", "--max-time", "580",
        "-o", str(tmp), url,
    ], check=True, timeout=1200)

    if not tmp.stat().st_size or (files[name] and digest(tmp) != files[name]):
        raise ValueError(f"Invalid model file: {name}")
    tmp.replace(target)
    print("Ready", kind, name, flush=True)


def main():
    """指定された段階で使う公開モデルだけを準備する。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("models", choices=MODELS, nargs="+")
    args = parser.parse_args()
    tasks = [(args.directory, k, f) for k in args.models for f in MODELS[k][2]]
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(fetch, tasks))


if __name__ == "__main__":
    main()
