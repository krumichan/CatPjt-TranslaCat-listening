"""固定した候補から配信音声、重ならない学習用字幕と再検証用の記録を出力する。"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from choose import choose
from models import digest
from render import render
from series import expand
from sound import SR, load_json, save_json


def encode(master, output, duration):
    """AAC のデコード後に長さを照合し、ハッシュを含む配信用ファイル名を返す。"""
    from imageio_ffmpeg import get_ffmpeg_exe

    binary = get_ffmpeg_exe()
    temp = output.with_suffix(".m4a")
    subprocess.run([
        binary, "-nostdin", "-v", "error", "-n", "-i", str(master), "-map_metadata", "-1",
        "-c:a", "aac", "-b:a", "80k", "-movflags", "+faststart", str(temp),
    ], check=True, timeout=60)
    raw = subprocess.check_output([
        binary, "-nostdin", "-v", "error", "-i", str(temp), "-ac", "1", "-ar", str(SR),
        "-f", "s16le", "-",
    ], timeout=60)
    if abs(len(raw)*500/SR - duration) > 100 or not 10000 < temp.stat().st_size < 4_000_000:
        raise ValueError("Unexpected encoded duration or size")
    target = output.with_name(output.name + "-" + digest(temp) + ".m4a")
    temp.rename(target)
    return target


def subtitle_rows(timings, duration):
    """学習用の再生単位で主発話の重複を解消し、同時発話を補足字幕にする。"""
    lines = []
    for index, cue in enumerate(timings):
        fields = ("speaker", "ja", "reading", "ko", "term", "note", "startMs", "endMs")
        row = {key:cue[key] for key in fields if key in cue}
        if index + 1 < len(timings):
            row["endMs"] = min(row["endMs"], timings[index + 1]["startMs"])
        if not 0 <= row["startMs"] < row["endMs"] <= duration:
            raise ValueError("Invalid cue")
        reply = cue.get("response")
        if reply:
            if not row["startMs"] <= reply["startMs"] < reply["endMs"] <= row["endMs"]:
                raise ValueError("Invalid response")
            row["response"] = {k:reply[k] for k in ("speaker", "ja", "ko", "startMs", "endMs")}
        lines.append(row)
    return lines


def publish(src, out, edition, prefer_words=False):
    """全話の検査終了まで公開用カタログを確定しない。別の音声版の時刻は流用しない。"""
    episodes = load_json(src/"season.json")
    library = []
    media = out/"media"
    media.mkdir()
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        bundles = expand(src/"season.json", Path(scratch))
        for ep, (folder, offset, count) in zip(episodes, bundles, strict=True):
            name = ep["id"]
            print(name, flush=True)
            private = out/name
            private.mkdir()

            # 選定前に入力の完全性を確認し、音声・タイミングの版を一緒に固定する。
            for report in ("measurements", "direction"):
                shutil.copyfile(src/f"{name}-{report}.json", folder/f"{report}.json")
            for i in range(count):
                for take in (0, 1):
                    shutil.copyfile(src/f"line-{offset+i:02d}-{take}.wav", folder/f"line-{i:02d}-{take}.wav")
            plan = private/"plan.json"
            choose(folder, plan, prefer_words)
            render(folder, plan, digest(plan), private)

            # 元の冗長な作業名を公開しないよう、回ごとの名前に置き換える。
            master = load_json(private/"master.json")
            wav = private/(name+".wav")
            (private/"last-train-auto.wav").rename(wav)
            (private/"last-train-auto.srt").rename(private/(name+".srt"))
            if digest(wav) != master["sha256"]:
                raise ValueError("Changed master")
            track = encode(wav, media/name, master["durationMs"])
            rows = subtitle_rows(load_json(private/"timing.json"), master["durationMs"])
            library.append({
                "id":name, "title":ep["title"], "jaTitle":ep["jaTitle"], "level":ep["level"],
                "kind":"radio", "durationMs":master["durationMs"], "file":track.name, "lines":rows,
            })

    # 公開側で参照するのは確定した番組情報と圧縮音声だけ。
    save_json(media/"catalog.json", {"edition":edition, "episodes":library})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("edition", choices=("standard", "fish"))
    parser.add_argument("--prefer-words", action="store_true")
    args = parser.parse_args()
    publish(args.input, args.output, args.edition, args.prefer_words)
