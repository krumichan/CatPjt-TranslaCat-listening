"""台本を見せずに Whisper で書き起こし、UTMOS で各候補を独立に評価する。"""
import argparse
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import pykakasi
from scipy.signal import resample_poly

from sound import SR, FRAME, envelope, excerpts, inventory, islands, load_json, prepare, save_json, source
from models import MODELS, digest

READ = pykakasi.kakasi()


def plain(text):
    """表記ゆれを揃える。内容語と数字は残す。"""
    text = unicodedata.normalize("NFKC", text).lower()
    return "".join(c for c in text if c.isalnum())


def kana(text):
    """漢字・片仮名を比較用の読みへ変換する。"""
    return plain("".join(k["hira"] for k in READ.convert(text)))


def agreement(line, heard):
    """漢字交じりの一致度と仮名での一致度を併用し、短音は別扱いにする。"""
    def ratio(x, y):
        return SequenceMatcher(None, x, y, autojunk=False).ratio() if x and y else 0.
    normalized = kana(heard)
    return max(ratio(plain(heard), plain(line["ja"])), ratio(normalized, kana(line["ja"])),
               ratio(normalized, kana(line["reading"])))


def pitch(x):
    """有声区間の自己相関から音高の幅と終端の上昇量を半音単位で推定する。"""
    values = []
    for start in range(0, len(x) - 4*FRAME, 2*FRAME):
        w = x[start:start + 4*FRAME]
        if np.mean(w*w) < .0008:
            continue
        energy = abs(np.fft.rfft((w-w.mean()) * np.hanning(len(w)), 2048)) ** 2
        ac = np.fft.irfft(energy)
        lag = int(np.argmax(ac[60:268])) + 60
        if ac[lag] > ac[0]*.38:
            values.append(12 * np.log2(SR/lag))
    if len(values) < 6:
        return 0., 0.
    span = np.percentile(values, 85) - np.percentile(values, 15)
    k = max(2, min(7, len(values)//4))
    return float(span), float(np.median(values[-k:]) - np.median(values[-3*k:-k]))


def assess(x, mos, transcribe, line):
    """同じ整音済み PCM を両モデルに渡す。原稿を ASR のプロンプトに使わない。"""
    signal = resample_poly(x, 2, 3).astype(np.float32)
    padded = np.pad(signal, (1600, 2400))
    quality = float(mos.run(None, {"wave": padded[None, :]})[0].ravel()[0])
    result = transcribe(padded)
    heard = result["text"].strip()
    span, rise = pitch(x)
    rms = envelope(x)
    return {
        "text": heard, "match": round(agreement(line, heard), 5),
        "mos": round(quality, 5), "duration": round(len(x)/SR, 4),
        "pitchSpan": round(span, 3), "pitchRise": round(rise, 3),
        "quiet": round(float((rms < .003).mean()), 4),
        "peak": round(float(np.max(abs(x))), 4),
        "asrLogprob": round(float(np.mean([s["avg_logprob"] for s in result["segments"]] or [-3])), 4),
    }


def infer(directory, weights, out):
    """全録音の特徴量と出所を保存し、個別モデルの失敗は黙って通過させない。"""
    os.environ["HF_HUB_OFFLINE"] = "1"
    import mlx_whisper
    import onnxruntime as ort

    for kind in ("mos", "asr"):
        for name, expected in MODELS[kind][2].items():
            if expected and digest(weights/kind/name) != expected:
                raise ValueError(f"Incorrect weights: {name}")

    # CPU の音質検査と Apple Silicon の認識処理を順に行う。
    config = ort.SessionOptions()
    config.intra_op_num_threads = 3
    config.inter_op_num_threads = 1
    mos = ort.InferenceSession(str(weights/"mos"/"utmos22_strong.onnx"), config,
                               providers=["CPUExecutionProvider"])

    def transcribe(signal):
        return mlx_whisper.transcribe(
            signal, path_or_hf_repo=str(weights/"asr"), language="ja", temperature=0.,
            condition_on_previous_text=False, verbose=None,
        )

    script = directory/"episode.json"
    lines = load_json(script)["lines"]
    report = {
        "script": digest(script), "models": {k: MODELS[k][:2] for k in ("asr","mos")},
        "takes": [],
    }
    for (i, take), path in inventory(directory, lines).items():
        line = lines[i]
        x, checksum = source(path)
        info = {
            "line": i, "take": take, "file": path.name, "sha256": checksum,
            "clipped": round(float((abs(x) > .998).mean()), 6),
            "durationRaw": len(x)/SR, "segments": [],
        }
        # ごく短い相づちは認識だけで決めず、発声区間も独立に検査する。
        unit = re.fullmatch(r"(うん|はい|えっ|ああ|へえ|そう|おお|ん)+", kana(line["ja"]))
        for bounds in excerpts(x, bool(unit)):
            y = prepare(x, bounds)
            metrics = assess(y, mos, transcribe, line)
            metrics.update(bounds=bounds, bursts=len(islands(y)))
            info["segments"].append(metrics)
        report["takes"].append(info)
        print(path.name, len(info["segments"]), flush=True)
    save_json(out, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recordings", "weights", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    infer(args.recordings, args.weights, args.output)
