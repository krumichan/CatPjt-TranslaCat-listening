"""日別の公開判定と教材用カタログを同一の採用結果から組み立てる。"""
from datetime import datetime
from pathlib import Path
import re
import shutil
from statistics import mean
import tempfile

from models import digest
from publish import publish
from series import expand
from sound import load_json, save_json

ROOT = "https://translacat.vercel.app/listening-assets/"
EDITIONS = ("standard", "fish")


def preflight(path, day):
    """支払い前に日付、一日一話・各二候補の上限と日本語入力を検査する。"""
    if not re.fullmatch(r"\d{8}", day) or datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") != day:
        raise ValueError("Invalid date")
    ep, = load_json(path)
    if ep["id"] != "radio-" + day or not ep["title"].strip() or not ep["jaTitle"].strip():
        raise ValueError("Invalid daily title or ID")
    if ep["level"] not in ("N3", "N4") or not 12 <= len(ep["lines"]) <= 18:
        raise ValueError("Daily recording budget")
    if {row["speaker"] for row in ep["lines"]} != {"美奈", "蓮"}:
        raise ValueError("Expected both hosts")

    # 収録には台詞と読みのみを使い、追加の指示やリンクを渡さない。
    for row in ep["lines"]:
        for key in ("ja", "reading"):
            if not re.fullmatch(r"[ぁ-んァ-ヿ一-鿿々、。！？「」…ー・]{1,64}", row[key]):
                raise ValueError("Unexpected script text")
    with tempfile.TemporaryDirectory() as temp:
        expand(path, Path(temp))
    return ep


def assess_plan(plan):
    """採用した主発話だけの一致率・音質が基準未満なら両版を保留する。"""
    selected = [plan["ranking"][str(row["line"])][0] for row in plan["sequence"]]
    if not 10 <= len(selected) <= 18:
        raise ValueError("Unexpected episode length")
    if any(not .88 <= row["match"] <= 1 or not 2 <= row["mos"] <= 5 for row in selected):
        raise ValueError("Uncertain line")
    agreement = mean(row["match"] for row in selected)
    if agreement < .98:
        raise ValueError("Low transcript confidence")
    return round(agreement, 4)


def validate_media(root, edition):
    """音声版、ハッシュ、重複、字幕の欠落と時間の逆転を配信前に検出する。"""
    data = load_json(root/"catalog.json")
    if data["edition"] != edition or not data["episodes"]:
        raise ValueError("Unexpected edition")
    seen = set()
    for ep in data["episodes"]:
        name = ep["id"]
        if not re.fullmatch("radio-[a-z0-9-]{1,40}", name) or name in seen:
            raise ValueError("Repeated or invalid episode")
        seen.add(name)
        file = ep["file"]
        if not re.fullmatch(name + r"-[0-9a-f]{64}\.m4a", file):
            raise ValueError("Invalid audio filename")
        audio = root/file
        if audio.is_symlink() or file != name + "-" + digest(audio) + ".m4a":
            raise ValueError("Unexpected audio hash")

        # 行番号を保存キーとして使うため、空行や重複時間を受け付けない。
        end = 0
        if not ep["lines"] or not 10000 <= ep["durationMs"] <= 120000:
            raise ValueError("Invalid length")
        for line in ep["lines"]:
            if not all(line[key].strip() for key in ("ja", "ko", "reading", "speaker")):
                raise ValueError("Missing text")
            if not end <= line["startMs"] < line["endMs"] <= ep["durationMs"]:
                raise ValueError("Unexpected timestamps")
            end = line["endMs"]
    return data["episodes"]


def study_catalog(episodes):
    """公開版だけを Go の厳密な JSON 契約へ射影し、ID と行番号を維持する。"""
    result = []
    for ep in episodes:
        keys = ("speaker", "ja", "reading", "ko", "startMs", "endMs", "term", "note")
        lines = [{k: row[k] for k in keys if k in row} for row in ep["lines"]]
        result.append({key: ep[key] for key in ("id", "kind", "title", "level")}
                      | {"audio": ROOT + ep["file"], "lines": lines})
    return result


def assemble(previous, new, output):
    """既存の回とファイルを保持し、全検査に合格した場合だけ公開候補を確定する。"""
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"release"
        stage.mkdir()
        ids = None
        hashes = set()
        for edition in EDITIONS:
            old = validate_media(previous/edition, edition)
            fresh, = validate_media(new/edition, edition)
            if any(old_ep["title"] == fresh["title"] or old_ep["jaTitle"] == fresh["jaTitle"]
                   or [r["ja"] for r in old_ep["lines"]] == [r["ja"] for r in fresh["lines"]]
                   for old_ep in old):
                raise ValueError("Repeated broadcast")
            episodes = [fresh, *old]
            target = stage/edition
            target.mkdir()
            for ep in episodes:
                source = new if ep is fresh else previous
                filename = ep["file"]
                if filename[-68:] in hashes:
                    raise ValueError("Reused audio")
                hashes.add(filename[-68:])
                shutil.copyfile(source/edition/filename, target/filename)
            save_json(target/"catalog.json", {"edition": edition, "episodes": episodes})
            rows = validate_media(target, edition)
            order = [(e["id"], e["title"], e["jaTitle"], e["level"]) for e in rows]
            if ids is not None and ids != order:
                raise ValueError("Mismatched editions")
            ids = order
            if edition == "standard":
                save_json(stage/"study.json", study_catalog(rows))
        stage.rename(output)


def verify_release(previous, release, expected_id):
    """公開前に両版と教材を再読込し、前回配信の差し替えや非公開素材の混入を拒否する。"""
    if not re.fullmatch(r"radio-\d{8}", expected_id):
        raise ValueError("Expected daily ID")
    if {p.name for p in release.iterdir()} != {*EDITIONS, "study.json"}:
        raise ValueError("Unexpected release files")
    if any(p.is_symlink() for p in release.iterdir()):
        raise ValueError("Linked release entry")

    # 版ごとに旧カタログの全行を比較し、音源と明示したファイルだけを許可する。
    manifests = {}
    order = None
    hashes = set()
    for edition in EDITIONS:
        folder = release/edition
        old = validate_media(previous/edition, edition)
        rows = validate_media(folder, edition)
        if rows[0]["id"] != expected_id or rows[1:] != old:
            raise ValueError("Stale or changed broadcast history")
        names = {"catalog.json", *(ep["file"] for ep in rows)}
        if {p.name for p in folder.iterdir()} != names or any(
                p.is_symlink() or not p.is_file() for p in folder.iterdir()):
            raise ValueError("Unexpected media files")
        index = [(ep["id"], ep["title"], ep["jaTitle"], ep["level"]) for ep in rows]
        if order is not None and index != order:
            raise ValueError("Edition order changed")
        order = index

        # 同一音源の別名公開と、教材が管理者版の字幕を指す事故を防ぐ。
        for ep in rows:
            fingerprint = ep["file"][-68:]
            if fingerprint in hashes:
                raise ValueError("Duplicate audio in release")
            hashes.add(fingerprint)
        if edition == "standard" and load_json(release/"study.json") != study_catalog(rows):
            raise ValueError("Study catalog differs from public audio")
        manifests[edition] = {
            "previous": digest(previous/edition/"catalog.json"),
            "catalog": digest(folder/"catalog.json"),
            "episodes": len(rows),
        }
    return {"episode": expected_id, "study": digest(release/"study.json"), "editions": manifests}


def produce(src, result, day):
    """同一の台本に対する両版の採用・整音を完了してから候補を生成する。"""
    ep = preflight(src/"season.json", day)
    scores = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for edition in EDITIONS:
            work = src/edition
            if digest(src/"season.json") != digest(work/"season.json"):
                raise ValueError("Mismatched script")
            out = root/("mix-" + edition)
            out.mkdir()
            publish(work, out, edition, prefer_words=True)
            plan = out/ep["id"]/"plan.json"
            scores[edition] = assess_plan(load_json(plan))
            shutil.copyfile(plan, result/(edition + "-plan.json"))
            (out/"media").rename(root/edition)
        assemble(src/"previous", root, result/"release")
    # 成功票が存在する場合だけ後続の配信処理に渡す。
    proof = verify_release(src/"previous", result/"release", ep["id"])
    save_json(result/"scores.json", scores)
    save_json(result/"verified-release.json", proof)
