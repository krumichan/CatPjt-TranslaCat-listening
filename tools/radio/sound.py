"""収録済みの信頼できる 24 kHz モノラル WAV を検査し、同じ単位で整音する。"""
import hashlib
import json
import re
import wave
from pathlib import Path

import numpy as np

SR = 24000
FRAME = SR // 100


def read_json(path):
    """UTF-8 原稿または検査記録を読み込む。"""
    return Path(path).read_text(encoding="utf-8-sig")


def load_json(path):
    """外部データに Python オブジェクトの復元を使わない。"""
    return json.loads(read_json(path))


def save_json(path, data):
    """非有限数をレポートへ書き込まない。"""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def inventory(root, lines):
    """未対応の台詞番号、同じ候補の重複、候補欠落を入力時に検出する。"""
    found = {}
    for path in sorted(root.glob("line-*.wav")):
        match = re.fullmatch(r"line-(\d+)-(\d+)\.wav", path.name)
        if not match or not path.is_file() or path.is_symlink():
            raise ValueError(f"Invalid take: {path.name}")
        key = tuple(map(int, match.groups()))
        if key in found or key[0] >= len(lines):
            raise ValueError(f"Unknown or duplicated take: {key}")
        found[key] = path
    if not lines or set(i for i, _ in found) != set(range(len(lines))):
        raise ValueError("Every script option needs a recording")
    return found


def source(path):
    """PCM の長さを照合する。ファイル名だけでは検査結果を再利用しない。"""
    if path.stat().st_size > 6_000_000:
        raise ValueError("Oversize input")
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    with wave.open(str(path), "rb") as f:
        size = f.getnframes()
        if f.getparams()[:3] != (1, 2, SR) or not SR // 12 <= size <= SR * 90:
            raise ValueError(f"Expected mono 24 kHz PCM16: {path}")
        samples = np.frombuffer(f.readframes(size), dtype="<i2").astype(np.float32)
        if samples.size != size:
            raise ValueError("Truncated audio")
    return samples / 32768, checksum


def ranges(mask):
    """連続する真の範囲を半開区間で列挙する。"""
    changes = np.diff(np.r_[False, mask, False].astype(int))
    return np.flatnonzero(changes).reshape(-1, 2).tolist()


def envelope(samples):
    """10 ms 単位で二乗平均平方根を求める。"""
    frames = samples[:len(samples) // FRAME * FRAME].reshape(-1, FRAME)
    return np.sqrt((frames ** 2).mean(axis=1))


def islands(samples):
    """短い子音を保護しながら、長い無音で隔てられた発声の候補を返す。"""
    rms = envelope(samples)
    mask = rms > max(.0014, .009 * float(rms.max()))
    for a, b in ranges(~mask):
        if a > 0 and b < len(mask) and b - a < 14:
            mask[a:b] = True
    return [(a, b) for a, b in ranges(mask) if b - a >= 5]


def excerpts(samples, unit):
    """元の発話は必ず評価し、単独の相づちだけ余分な反復を分離して再評価する。"""
    voiced = islands(samples)
    if not voiced:
        return []
    a, b = voiced[0][0], voiced[-1][1]
    bounds = [(max(0, a - 6), b + 9)]
    if unit and 1 < len(voiced) <= 6:
        bounds.extend((max(0, x - 4), y + 5) for x, y in voiced if 10 <= y - x <= 85)
    return [(x * FRAME, min(y * FRAME, len(samples))) for x, y in bounds]


def prepare(samples, bounds):
    """採点用と書き出し用でレベル・無音短縮・エッジの処理を共通化する。"""
    start, end = bounds
    if not 0 <= start < end <= len(samples) or end - start < FRAME * 4:
        raise ValueError("Bad edit span")
    x = samples[start:end].copy()
    x -= np.median(x)
    rms = envelope(x)
    active = rms[rms > max(.001, .08 * rms.max())]
    if not active.size:
        raise ValueError("No active signal")
    x *= min(.129 / np.sqrt(np.mean(active**2)), .88 / np.max(abs(x)), 10)

    # 長い語間だけを中央のクロスフェードで短縮する。
    n = FRAME // 2
    fade = np.sin(np.linspace(0, np.pi/2, n)) ** 2
    x[:n] *= fade
    x[-n:] *= fade[::-1]
    quiet = envelope(x) < .0026
    for a, b in reversed(ranges(quiet)):
        if a == 0 or b == len(quiet) or b-a <= 27:
            continue
        left, right = (a + 11) * FRAME, (b - 11) * FRAME
        x[left:left+n] = x[left:left+n] * (1-fade) + x[right:right+n] * fade
        x = np.concatenate([x[:left+n], x[right+n:]])
    return x


def write_wave(path, samples, rate=SR):
    """ゼロ長・飽和したマスターは公開しない。"""
    if not len(samples) or not np.isfinite(samples).all() or np.max(abs(samples)) >= 1:
        raise ValueError("Invalid master")
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "NONE"))
        f.writeframes(np.rint(samples * 32767).astype("<i2").tobytes())
