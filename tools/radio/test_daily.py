"""既存の公開音源を再利用して支払いなしで配信の境界を確認する。"""
import copy
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from daily import EDITIONS, assemble, assess_plan, preflight, validate_media, verify_release
from sound import load_json, save_json

BASE = Path(__file__).parent


class TestDaily(unittest.TestCase):
    """外部通信なしで台本、音声版、採点と復習用の互換性を確認する。"""

    def setUp(self):
        """一時ディレクトリごとに独立したテスト音源を作る。"""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.root/"previous"
        self.new = self.root/"fresh"
        self.out = self.root/"output"
        self.script = self.root/"season.json"
        for edition in EDITIONS:
            for target, index in ((self.old, 1), (self.new, 2)):
                blob = (edition + str(index)).encode()
                name = f"radio-{index}"
                file = name + "-" + hashlib.sha256(blob).hexdigest() + ".m4a"
                parent = target/edition
                parent.mkdir(parents=True)
                (parent/file).write_bytes(blob)
                line = dict(speaker="蓮", ja="そう" + str(index), ko="응", reading="そう",
                            startMs=30, endMs=1200, response={})
                ep = dict(id=name, file=file, durationMs=30000, lines=[line], title=name,
                          jaTitle=name, kind="radio", level="N4")
                save_json(parent/"catalog.json", dict(edition=edition, episodes=[ep]))

    def test_daily_limits(self):
        """誤った日付や候補数、外部リンクを含む原稿は拒否する。"""
        episode = load_json(BASE/"example.json")[0]
        save_json(self.script, [episode])
        preflight(self.script, "20261223")
        for field in ("ja", "reading"):
            unsafe = copy.deepcopy(episode)
            unsafe["lines"][0][field] = "https://example.invalid"
            save_json(self.script, [unsafe])
            with self.assertRaises(ValueError):
                preflight(self.script, "20261223")
        save_json(self.script, [episode])
        with self.assertRaises(ValueError):
            preflight(self.script, "20261224")
        episode["lines"].append(episode["lines"][0])
        save_json(self.script, [episode])
        with self.assertRaises(ValueError):
            preflight(self.script, "20261223")

    def test_bad_take(self):
        """平均点だけでは一箇所の誤りを無視できない。"""
        plan = {"sequence": [{"line": i} for i in range(16)],
                "ranking": {str(i): [dict(match=1, mos=3)] for i in range(16)}}
        self.assertEqual(assess_plan(plan), 1)
        for value in (.85, float("nan")):
            plan["ranking"]["0"][0]["match"] = value
            with self.assertRaises(ValueError):
                assess_plan(plan)

    def test_public_review(self):
        """保存済みの回と行番号を保ち、Go に未知の字幕属性を渡さない。"""
        assemble(self.old, self.new, self.out)
        study = load_json(self.out/"study.json")
        self.assertEqual([ep["id"] for ep in study], ["radio-2", "radio-1"])
        self.assertNotIn("response", study[0]["lines"][0])
        for edition in EDITIONS:
            tracks = validate_media(self.out/edition, edition)
            self.assertEqual(study[0]["audio"].endswith(tracks[0]["file"]), edition == "standard")
        with self.assertRaises(FileExistsError):
            assemble(self.old, self.new, self.out)

    def prepare_daily(self):
        """当日分の ID にそろえてから実際の配信用ディレクトリを作る。"""
        for edition in EDITIONS:
            folder = self.new/edition
            data = load_json(folder/"catalog.json")
            row = data["episodes"][0]
            original = folder/row["file"]
            row["id"] = "radio-20261223"
            row["file"] = row["id"] + "-" + row["file"][-68:]
            original.rename(folder/row["file"])
            save_json(folder/"catalog.json", data)
        assemble(self.old, self.new, self.out)

    def test_release_receipt(self):
        """検査した公開版と両方の配信元を成功票に固定する。"""
        self.prepare_daily()

        proof = verify_release(self.old, self.out, "radio-20261223")

        self.assertEqual(proof["editions"]["standard"]["episodes"], 2)
        self.assertEqual(len(proof["study"]), 64)
        with self.assertRaises(ValueError):
            verify_release(self.old, self.out, "radio-20261224")

    def test_release_rejects_extra_private_file(self):
        """台本一覧にない非公開音声を公開フォルダに入れない。"""
        self.prepare_daily()
        shutil.copyfile(next((self.out/"fish").glob("*.m4a")), self.out/"standard"/"extra.m4a")

        with self.assertRaises(ValueError):
            verify_release(self.old, self.out, "radio-20261223")

    def test_release_rejects_subtitle_change(self):
        """保管済み行の差し替えと学習用目録の不一致をそれぞれ拒否する。"""
        self.prepare_daily()
        for path in (self.out/"study.json", self.old/"fish"/"catalog.json"):
            original = path.read_bytes()
            data = load_json(path)
            rows = data if isinstance(data, list) else data["episodes"]
            rows[-1]["lines"][0]["ja"] = "変更"
            save_json(path, data)

            with self.assertRaises(ValueError):
                verify_release(self.old, self.out, "radio-20261223")
            path.write_bytes(original)

    def test_reject_private_corruption(self):
        """片方の改変時はもう片方の更新も禁止する。"""
        next((self.new/"fish").glob("*.m4a")).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            assemble(self.old, self.new, self.out)
        self.assertFalse(self.out.exists())

    def test_reject_crossed_editions(self):
        """公開と非公開の入れ替えを検出する。"""
        shutil.copyfile(self.new/"fish/catalog.json", self.new/"standard/catalog.json")
        with self.assertRaises(ValueError):
            assemble(self.old, self.new, self.out)
        self.assertFalse(self.out.exists())

    def test_repeated_story(self):
        """同じ原稿の再掲を避ける。"""
        with self.assertRaises(ValueError):
            assemble(self.old, self.old, self.out)
        self.assertFalse(self.out.exists())
