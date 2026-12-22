"""固定した候補から対話音声とタイムコードを生成する。比較表や正解音源は不要。"""
import argparse
from pathlib import Path

import numpy as np

from models import digest
from sound import (FRAME, SR, envelope, inventory, load_json, prepare, ranges, save_json,
                   source, write_wave)


def seconds(value):
    """秒から混合用の標本数へ変換する。"""
    return round(value*SR)


def chime(outro):
    """駅のホームをイメージした短いオリジナルのベルを台詞の外側に置く。"""
    data = np.zeros(seconds(1.95 if outro else 1.55))
    phrase = [(0,71),(.22,69),(.45,64),(.74,66)] if not outro else [(0,66),(.24,69),(.52,64),(.77,62)]
    for offset,note in phrase:
        start = seconds(offset)
        t = np.arange(len(data)-start)/SR
        phase = 2*np.pi*440*2**((note-69)/12)*t
        attack = 1-np.exp(-t/.006)
        tone = np.sin(phase)+.31*np.sin(phase*.5)+.18*np.sin(phase*2.01)*np.exp(-9*t)
        data[start:] += .084*attack*np.exp(-4.2*t)*tone
    data[-2400:] *= np.linspace(1,0,2400)
    return data


def srt_time(ms):
    """SRT の時刻をミリ秒単位で組み立てる。"""
    return f'{ms//3600000:02d}:{ms//60000%60:02d}:{(ms//1000)%60:02d},{ms%1000:03d}'



def calibrated(values):
    """選択肢の偏りが強い場合も含め、番組内での強さを同順位込みで比較する。"""
    if len(values) < 2:
        return [.5] * len(values)
    return [(sum(z < v for z in values) + (values.count(v)-1)/2)/(len(values)-1)
            for v in values]


def gaps(sequence, lines):
    """沈黙の相対順位に、発話の長さ・話者交代・番組末尾の制約を加える。"""
    votes = [s["timing"] for s in sequence]
    emphasis = [v["pause"] - v["interrupt"] - .7*v["quick"] for v in votes]
    for j, (turn, weight) in enumerate(zip(sequence, calibrated(emphasis))):
        if not j:
            yield 1.07
            continue

        line = lines[turn["line"]]
        same = line["speaker"] == lines[sequence[j-1]["line"]]["speaker"]
        delay = -.075 + .33 * weight**1.8
        if len(line["reading"]) <= 10 and turn["style"]["ask"] > .25:
            delay -= .055
        if same:
            delay = max(.19, delay)
        if j == len(sequence)-1:
            delay = max(.34, delay)
        yield round(max(-.09, delay), 3)


def clip(root, row, files):
    """原本と採点時の長さが一致しなければ編集を中止する。"""
    path = files[row["line"], row["take"]]
    audio, checksum = source(path)
    if checksum != row["sha256"] or path.name != row["file"]:
        raise ValueError("Changed take")
    sound = prepare(audio, row["bounds"])
    if abs(row["duration"] - len(sound)/SR) > .0001:
        raise ValueError("Edit length changed")
    return sound


def slot(audio, length):
    """中盤の息継ぎを探し、返事が主旋律を隠しにくい重なりを採用する。"""
    level = envelope(audio)
    slots = []
    for start, end in ranges(level < .009):
        if end-start < 9 or start < 70 or end > len(level)-42:
            continue
        offset = (start+2)*FRAME
        if offset+length > len(audio)-seconds(.28):
            continue
        speech = level[start+2:start+2+length//FRAME]
        space = min(1., (end-start)/18)
        slots.append((.55*space + .45*float(np.mean(speech < .03)), offset))
    return max(slots, default=None)


def place_reactions(plan, lines, clips, replies):
    """話者本人への相づちと連続挿入を避け、同じ素材は一度だけ使う。"""
    sequence = plan["sequence"]
    support = calibrated([turn["support"] for turn in sequence])
    options = []
    for j, (turn, audio) in enumerate(zip(sequence, clips)):
        if turn["support"] <= 0 or len(audio) < seconds(2.5):
            continue
        for i, response in replies.items():
            if lines[turn["line"]]["speaker"] == lines[i]["speaker"]:
                continue
            found = slot(audio, len(response))
            if found:
                scope, offset = found
                options.append((.55*support[j] + .45*scope, j, i, offset))

    used = {}
    for score, j, i, offset in sorted(options, reverse=True):
        if score < .49 or any(i == item[0] or abs(j-k) < 3 for k, item in used.items()):
            continue
        used[j] = (i, offset)
        if len(used) >= min(2, max(1, len(sequence)//7)):
            break
    return used


def stamp(caption, offset, audio):
    """音声と同一のサンプル位置から字幕時刻を得る。"""
    return {**caption, "startMs":round(offset*1000/SR), "endMs":round((offset+len(audio))*1000/SR)}


def srt(cues):
    """主発話と重なる相づちは同一字幕の別行に展開する。"""
    result = []
    for j, row in enumerate(cues):
        end = min(row["endMs"], cues[j+1]["startMs"]) if j+1 < len(cues) else row["endMs"]
        reply = row.get("response")
        parts = [(row["startMs"], end, "")]
        if reply:
            parts = [(row["startMs"], reply["startMs"], ""),
                     (reply["startMs"], reply["endMs"], "\n" + reply["speaker"] + "　" + reply["ja"]),
                     (reply["endMs"], end, "")]
        for start, stop, aside in parts:
            if start >= stop:
                raise ValueError("Caption collision")
            result.append(f'{len(result)+1}\n{srt_time(start)} --> {srt_time(stop)}\n'
                          f'{row["speaker"]}　{row["ja"]}{aside}\n')
    return "\n".join(result)


def render(root, locked, expected, output):
    """選択表のハッシュを先に検証し、一つの時刻表から全成果物を生成する。"""
    if digest(locked) != expected:
        raise ValueError("Unexpected selection")
    plan = load_json(locked)
    for name in ("episode", "dialogue", "captions"):
        if digest(root/(name+".json")) != plan["inputs"][name]:
            raise ValueError("Script changed")
    captions = load_json(root/"captions.json")
    lines = load_json(root/"episode.json")["lines"]
    files = inventory(root, lines)
    sequence = plan["sequence"]
    best = {int(i): options[0] for i, options in plan["ranking"].items() if options}
    clips = [clip(root, best[t["line"]], files) for t in sequence]
    replies = {i:clip(root, best[i], files) for i in plan["responses"]}
    placements = place_reactions(plan, lines, clips, replies)

    # 余白を含むファイルの長さと実際の発声の端を分離して間を決定する。
    parts = [(0, chime(False))]
    cursor = 0
    cues = []
    for j, (turn, x, gap) in enumerate(zip(sequence, clips, gaps(sequence, lines))):
        i = turn["line"]
        record = best[i]
        variant = captions["variants"].get(f'{i}:{record["take"]}', {})
        speech = np.flatnonzero(envelope(x) > .008)
        start = cursor + seconds(gap) - int(speech[0])*FRAME
        cursor = start + (int(speech[-1])+1)*FRAME
        parts.append((start, x))
        caption = {**lines[i], **variant, "line":i, "take":record["take"], "beat":turn["beat"],
                   "gapMs":round(gap*1000)}
        cue = stamp(caption, start, x)
        if j in placements:
            key, delta = placements[j]
            answer = best[key]
            sound = replies[key]
            unit = "".join(c for c in answer["heard"] if c.isalnum())
            aside = {**captions["units"][unit], "speaker":lines[key]["speaker"],
                     "line":key, "take":answer["take"], "segment":answer["segment"]}
            cue["response"] = stamp(aside, start+delta, sound)
            parts.append((start+delta, sound * 10**(-6/20)))
        cues.append(cue)

    # 同時発話も含めたピークで全体のゲインを決め、音声と字幕を同じ版として保存する。
    parts.append((cursor+seconds(.28), chime(True)))
    mix = np.zeros(max(offset+len(x) for offset, x in parts))
    for start, x in parts:
        mix[start:start+len(x)] += x
    mix *= .89 / np.max(abs(mix))
    output.mkdir(parents=True, exist_ok=True)
    wav = output/"last-train-auto.wav"
    write_wave(wav, mix)
    write_wave(output/"preview.wav", np.convolve(mix, np.hanning(5)/2, "same")[::2], 12000)
    save_json(output/"timing.json", cues)
    (output/"last-train-auto.srt").write_text(srt(cues), encoding="utf-8")
    save_json(output/"master.json", {
        "plan":expected, "sha256":digest(wav), "durationMs":round(len(mix)*1000/SR),
        "main":len(cues), "replies":len(placements), "peak":round(float(np.max(abs(mix))), 4),
        "rms":round(float(np.sqrt(np.mean(mix*mix))), 5),
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "plan", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    render(args.root, args.plan, args.sha256, args.out)
