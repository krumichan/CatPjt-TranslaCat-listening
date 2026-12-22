"""日次収録を検査し、Mac の隔離領域で演出、採点、配信用候補を作成する。"""
import argparse
from pathlib import Path
import shutil

from daily import EDITIONS, preflight, produce
from direct import direct
from series import expand
from sound import inventory, save_json


def copy_recording(source, destination, edition):
    """ストリーミング WAV の未確定長だけを直し、PCM を変更せずに採点用コピーを作る。"""
    if source.stat().st_size > 6_000_000:
        raise ValueError("Oversize recording")
    raw = bytearray(source.read_bytes())
    if edition == "standard" and raw[4:8] == b"\xff" * 4:
        expected = bytes.fromhex("57415645666d74201000000001000100c05d000080bb00000200100064617461")
        if (raw[:4] != b"RIFF" or raw[8:40] != expected or raw[40:44] != b"\xff" * 4
                or len(raw) <= 44 or len(raw) % 2):
            raise ValueError("Unexpected streaming header")
        raw[4:8] = (len(raw) - 8).to_bytes(4, "little")
        raw[40:44] = (len(raw) - 44).to_bytes(4, "little")
    destination.write_bytes(raw)


def process(source, output, work, day, mode):
    """検査だけの場合は、音声モデルを読み込まずに原稿の形式と費用上限を確認する。"""
    script = source/"season.json"
    ep = preflight(script, day)
    save_json(output/"requests.json", {"day": day, "maxRequests": len(ep["lines"]) * 2})
    if mode == "check":
        return

    # 入力スナップショットを不変に保ち、評価用コピーを版ごとに用意する。
    root = work/"production"
    root.mkdir()
    shutil.copyfile(script, root/"season.json")
    shutil.copytree(source/"previous", root/"previous")
    name = ep["id"]
    direction = work/(name + "-direction.json")
    weights = work/"weights"
    if mode == "evaluate":
        folder, _, _ = expand(script, work/"direct")[0]
        direct(folder, weights, direction)
    else:
        shutil.copyfile(source/direction.name, direction)

    # 音声認識には原稿を与えず、すべての候補を台詞単位で検査する。
    for edition in EDITIONS:
        recordings = source/edition
        takes = inventory(recordings, ep["lines"])
        if set(takes) != {(i, n) for i in range(len(ep["lines"])) for n in (0, 1)}:
            raise ValueError("Two recordings per line required")
        target = root/edition
        target.mkdir()
        shutil.copyfile(script, target/"season.json")
        shutil.copyfile(direction, target/direction.name)
        for path in takes.values():
            copy_recording(path, target/path.name, edition)

        measurements = target/(name + "-measurements.json")
        if mode == "evaluate":
            from judge import infer

            folder, _, _ = expand(script, target)[0]
            for path in takes.values():
                shutil.copyfile(target/path.name, folder/path.name)
            infer(folder, weights, measurements)
        else:
            shutil.copyfile(recordings/measurements.name, measurements)
        shutil.copyfile(measurements, output/(edition + "-measurements.json"))

    shutil.copyfile(direction, output/direction.name)
    produce(root, output, day)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "output", "work"):
        parser.add_argument(key, type=Path)
    parser.add_argument("day")
    parser.add_argument("mode", choices=("check", "evaluate", "replay"))
    args = parser.parse_args()
    process(args.source, args.output, args.work, args.day, args.mode)
