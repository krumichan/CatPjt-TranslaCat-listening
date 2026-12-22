"""一回分の原稿候補から全話の分岐、二言語字幕と収録番号を展開する。"""
import re
from pathlib import Path

from direct import validate
from sound import load_json, save_json


def expand(series, target):
    """全話を検査して収録時と同じ通し番号を返す。原稿の一部だけを公開しない。"""
    episodes = load_json(series)
    ids = [e["id"] for e in episodes]
    if not 1 <= len(ids) <= 10 or len(set(ids)) != len(ids):
        raise ValueError("Expected 1-10 unique episodes")

    # 音声ファイル、字幕、保存キーの元になる番号を統一する。
    result = []
    offset = 0
    for episode in episodes:
        name = episode["id"]
        if not re.fullmatch("[a-z][a-z0-9-]{1,47}", name):
            raise ValueError("Invalid episode ID")
        data = {k:episode[k] for k in ("id", "title", "lines")}
        layout = {k:episode[k] for k in ("id", "beats", "reactions")}
        validate(data, layout)
        for row in data["lines"]:
            if (row["speaker"] not in ("美奈", "蓮")
                    or not all(row[k].strip() for k in ("ja", "reading", "ko"))
                    or len(row["ja"]) > 160 or row.get("term", "") not in row["ja"]):
                raise ValueError("Invalid dialogue")

        folder = Path(target) / name
        folder.mkdir(parents=True, exist_ok=True)
        save_json(folder/"episode.json", data)
        save_json(folder/"dialogue.json", layout)
        save_json(folder/"captions.json", {
            "id":name, "variants":{}, "units":{"うん":{"ja":"うん。","reading":"うん。","ko":"응."}},
        })
        result.append((folder, offset, len(data["lines"])))
        offset += len(data["lines"])
    return result
