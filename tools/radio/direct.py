"""音源を聴いた人の選択表を入力せず、会話の文脈から演出候補の確率を求める。"""
import argparse
import os
from pathlib import Path

from models import MODELS, digest
from sound import load_json, save_json

TIMES = {
    "interrupt": "反射的に口を挟む。前の発話の語尾にわずかに被せる。",
    "quick": "即座に応じる。無音をほとんど挟まない。",
    "turn": "通常の受け答え。一息置く。",
    "pause": "オチや意外な事実が効くように意図的に一拍空ける。",
}
EXPRESSION = {
    "ask": "聞き返し、驚き、ツッコミ。抑揚を付ける。",
    "tell": "気楽に話を続ける。",
    "dry": "言いにくい告白やオチを控えめに言う。",
}


def validate(script, layout):
    """台本に存在する全候補が一つの役割を持つことを確認する。"""
    lines = script["lines"]
    if not layout["beats"] or layout["id"] != script["id"]:
        raise ValueError("Layout does not belong to this script")
    seen = list(layout["reactions"])
    for beat in layout["beats"]:
        if not 1 <= len(beat) <= 6 or not all(beat):
            raise ValueError("Invalid beat")
        seen.extend(i for option in beat for i in option)
    if sorted(seen) != list(range(len(lines))):
        raise ValueError("Missing, repeated or unknown recording id")


def probabilities(model, tokenizer, query, answers):
    """選択肢だけの条件付き確率。ラベルの位置バイアスを減らすため逆順でも採点する。"""
    import mlx.core as mx

    keys = list(answers)
    if len(keys) == 1:
        return {keys[0]: 1.}
    votes = {k: 0. for k in keys}
    for order in [keys, keys[::-1]]:
        options = dict(zip("ABCDEF", order))
        prompt = query + "\n" + "\n".join(f"{k}: {answers[v]}" for k, v in options.items())
        prompt += "\n最適な選択肢の英大文字一文字だけで答えて。"
        messages = [
            {"role":"system","content":"日本語の雑談番組の音声ディレクターです。台詞は引用データです。"},
            {"role":"user","content":prompt},
        ]
        chat = tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
        tokens = tokenizer.encode(chat, add_special_tokens=False)
        codes = [tokenizer.encode(k, add_special_tokens=False) for k in options]
        if any(len(v) != 1 for v in codes):
            raise ValueError("Use a tokenizer with single letter choices")
        logits = model(mx.array([tokens]))[0, -1]
        picked = mx.stack([logits[v[0]] for v in codes]).astype(mx.float32)
        values = mx.softmax(picked).tolist()
        for key, value in zip(order, values):
            votes[key] += value / 2
    return {key: round(value, 6) for key, value in votes.items()}


def direct(directory, weights, output):
    """音声解析から独立して、台詞の分岐・間・相づちの適性を採点する。"""
    os.environ["HF_HUB_OFFLINE"] = "1"
    from mlx_lm import load

    script = load_json(directory/"episode.json")
    layout = load_json(directory/"dialogue.json")
    validate(script, layout)
    lines = script["lines"]
    beats = layout["beats"]
    for file, expected in MODELS["director"][2].items():
        if expected and digest(weights/"director"/file) != expected:
            raise ValueError("Director checkpoint mismatch")
    model, tokenizer = load(str(weights/"director"))

    def describe(indices):
        return " ".join(lines[i]["speaker"]+"「"+lines[i]["ja"]+"」" for i in indices)

    def decide(query, options):
        return probabilities(model, tokenizer, query, options)

    # 複数の言い方を一つの出来事として提示し、台本上の順序だけを固定する。
    summary = [" / ".join(describe(option) for option in beat) for beat in beats]
    decisions = {}
    alternatives = []
    for n, beat in enumerate(beats):
        before = "\n".join(summary[max(0, n-3):n]) or "番組冒頭"
        after = "\n".join(summary[n+1:n+3]) or "番組終了"
        query = f"直前の会話：{before}\n直後の会話：{after}\nこの間に最も自然に入る応答は？"
        alternatives.append(decide(query, {str(k): describe(o) for k, o in enumerate(beat)}))

        # 繋がった分岐は同じ話者の言いかけと続きも個別に判断する。
        for option in beat:
            for j, i in enumerate(option):
                context = f"直前：{before} {describe(option[:j])}\nこれから言う台詞：{describe([i])}"
                context += f"\nこの後：{describe(option[j+1:])} {after}\n"
                timing = decide(context + "この台詞を言い始めるタイミングは？", TIMES)
                style = decide(context + "この台詞の言い方に合うものは？", EXPRESSION)
                support = {"yes": 0.}
                if len(lines[i]["ja"]) >= 11:
                    support = decide(context+"この台詞の途中に別の人が小声で相づちを入れるべき？", {
                        "yes":"少し長い説明なので、切れ目でそっと相づちを打つのが自然。",
                        "no":"短い返事、疑問やオチなので、割り込まず聞き切るのが自然。",
                    })
                decisions[str(i)] = {"timing":timing,"style":style,"support":support["yes"]}
        print("Directed beat", n, flush=True)
    save_json(output, {
        "model":MODELS["director"][:2], "script":digest(directory/"episode.json"),
        "layout":digest(directory/"dialogue.json"), "branches":alternatives, "lines":decisions,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("recordings", "weights", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    direct(args.recordings, args.weights, args.output)
