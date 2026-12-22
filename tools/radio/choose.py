"""録音・認識結果・台詞の演出から、過去の正解を参照せずに選択を固定する。"""
import argparse
import math
from pathlib import Path
from statistics import mean, median

from direct import validate
from models import digest
from sound import inventory, load_json, save_json


def bound(value):
    """正規化した指標を単位区間内に収める。"""
    if not math.isfinite(value):
        raise ValueError("Non-finite measurement")
    return max(0., min(1., value))


def speed(line, segment):
    """約物を除く読みの長さから、比較用の毎秒文字数を得る。"""
    return sum(c.isalnum() for c in line["reading"]) / segment["duration"]


def score(line, recording, seg, direction, rate):
    """音質モデルの単独判定を避け、内容・テンポ・演技を同じ尺度で加点する。"""
    style = direction["style"]
    target = 5 + 2.5 * style["ask"] - 2 * style["dry"]
    expression = bound(1 - abs(seg["pitchSpan"] - target) / 10)
    lift = bound(.5 + seg["pitchRise"] / 10)
    prosody = .75 * expression + .25 * (style["ask"] * lift + style["dry"] * (1-lift)
                                         + style["tell"] * .6)
    pace = bound(1 - abs(math.log(speed(line, seg)/rate)))
    silence = bound(1 - max(0., seg["quiet"] - .23) * 2)
    components = {
        "script": 40 * bound(seg["match"]),
        "audio": 30 * bound((seg["mos"] - 1)/4),
        "pace": 10 * pace, "prosody": 12 * prosody, "continuity": 8 * silence,
        "clipping": -20 * bound(recording["clipped"] * 1000),
    }
    return {k:round(v, 3) for k, v in components.items()}


def reaction_score(seg, units):
    """短い相づちは反復や余分な単語を許さず、簡潔さを優先する。"""
    text = "".join(c for c in seg["text"] if c.isalnum())
    if text not in units or seg["bursts"] != 1 or not .15 <= seg["duration"] <= .65:
        return None
    return {
        "brevity": round(65 * bound(1 - abs(seg["duration"] - .4)/.45), 3),
        "audio": round(20 * bound((seg["mos"] - 1)/4), 3),
        "continuity": round(15 * bound(1 - seg["quiet"]), 3),
    }


def rank(root, lines, report, direction, units):
    """原本のハッシュと録音一覧を照合し、全候補を監査可能な形で残す。"""
    files = inventory(root, lines)
    main = direction["lines"]
    rates = [speed(lines[t["line"]], t["segments"][0]) for t in report["takes"]
             if str(t["line"]) in main and t["segments"] and t["segments"][0]["duration"] >= 1.4]
    rate = median(rates) if rates else 6.
    ranking = {str(i):[] for i in range(len(lines))}
    for t in report["takes"]:
        i = t["line"]
        key = str(i)
        path = files.pop((i, t["take"]), None)
        if not path or t["file"] != path.name or t["sha256"] != digest(path):
            raise ValueError("Missing, changed or duplicate recording")
        for k, seg in enumerate(t["segments"]):
            if not .02 < seg["peak"] < .99 or t["clipped"] > .003:
                continue
            if key in main:
                if k or not seg["text"] or seg["match"] < .68 or seg["mos"] < 2:
                    continue
                parts = score(lines[i], t, seg, main[key], rate)
            else:
                parts = reaction_score(seg, units)
                if parts is None:
                    continue
            ranking[key].append({
                "line":i, "take":t["take"], "segment":k, "file":t["file"], "sha256":t["sha256"],
                "bounds":seg["bounds"], "heard":seg["text"], "match":seg["match"], "mos":seg["mos"],
                "duration":seg["duration"], "parts":parts, "score":round(sum(parts.values()), 3),
            })
    if files:
        raise ValueError("Unrated recordings")
    for alternatives in ranking.values():
        alternatives.sort(key=lambda row:(-row["score"], row["take"], row["segment"]))
    return ranking


def resolve(layout, direction, ranking):
    """台詞分岐ごとに平均点を比べる。全案が失格なら欠落したまま公開しない。"""
    sequence, choices = [], []
    for beat, options in enumerate(layout["beats"]):
        viable = []
        for index, indices in enumerate(options):
            if not all(ranking[str(i)] for i in indices):
                continue
            sound = mean(ranking[str(i)][0]["score"] for i in indices)
            vote = bound(direction["branches"][beat][str(index)])
            viable.append({"option":index, "lines":indices, "vote":vote,
                           "score":round(.85*sound + 15*vote, 4)})
        if not viable:
            raise ValueError(f"No usable audio for beat {beat}")
        viable.sort(key=lambda row:-row["score"])
        choices.append(viable)
        for i in viable[0]["lines"]:
            sequence.append({"beat":beat, "line":i, **direction["lines"][str(i)]})
    return sequence, choices


def prefer_transcript(options, text):
    """同点に近い候補では表記の完全一致を優先し、同音の誤認を減らす。"""
    if len(options) < 2:
        return

    # 話し方の差が大きいときや候補が不明瞭なときは元の順位を保持する。
    expected = "".join(c for c in text if c.isalnum())
    margin = options[0]["score"] - 3
    for index, row in enumerate(options):
        heard = "".join(c for c in row["heard"] if c.isalnum())
        if row["score"] >= margin and heard == expected:
            options.insert(0, options.pop(index))
            return


def choose(root, output, prefer_words=False):
    """録音と原稿が一致する場合のみ採用結果を書き出す。照合用の人選表は読み込まない。"""
    script = load_json(root/"episode.json")
    layout = load_json(root/"dialogue.json")
    captions = load_json(root/"captions.json")
    direction = load_json(root/"direction.json")
    report = load_json(root/"measurements.json")
    validate(script, layout)
    hashes = {name:digest(root/(name+".json")) for name in
              ["episode", "dialogue", "captions", "measurements", "direction"]}
    if (direction["script"] != hashes["episode"] or report["script"] != hashes["episode"]
            or direction["layout"] != hashes["dialogue"] or captions["id"] != script["id"]):
        raise ValueError("Analysis for different script")
    if set(direction["lines"]) != {str(i) for i in range(len(script["lines"]))
                                  if i not in layout["reactions"]}:
        raise ValueError("Incomplete direction")

    # 順序・発話・相づちの出所を固定し、編集はこの結果だけを使用する。
    ranking = rank(root, script["lines"], report, direction, captions["units"])
    if prefer_words:
        for key in direction["lines"]:
            prefer_transcript(ranking[key], script["lines"][int(key)]["ja"])
    sequence, choices = resolve(layout, direction, ranking)
    responses = [i for i in layout["reactions"] if ranking[str(i)]]
    plan = {"version":1, "inputs":hashes, "ranking":ranking, "branches":choices,
            "sequence":sequence, "responses":responses, "recordings":len(report["takes"])}
    if prefer_words:
        plan["preferExactTranscriptWithin"] = 3
    save_json(output, plan)
    print("Locked", digest(output), len(sequence), len(responses), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    choose(args.root, args.output)
