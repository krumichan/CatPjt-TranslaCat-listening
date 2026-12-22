"""短い疑似波形で誤採用、版違い、字幕の境界を検証する。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from choose import prefer_transcript, rank, reaction_score, resolve
from direct import validate
from render import calibrated, gaps, place_reactions, render, srt
from sound import SR, prepare, save_json, source, write_wave


class TestRadio(unittest.TestCase):
    def test_incomplete_dialogue(self):
        """反応と本文で素材を二重に使う台本を拒否する。"""
        with self.assertRaises(ValueError):
            validate({"id":"a", "lines":[{}]}, {"id":"a","beats":[[[0]]],"reactions":[0]})

    def test_pick_usable_alternative(self):
        """演出の確率が高くても候補が欠けた案は採用しない。"""
        layout = {"beats":[[[0, 1], [2]]]}
        info = {"branches":[{"0":.99,"1":.01}], "lines":{"2":{"support":.2}}}
        winners = {"0":[{"score":90}], "1":[], "2":[{"score":78}]}
        sequence, choices = resolve(layout, info, winners)
        self.assertEqual(sequence[0]["line"], 2)
        self.assertEqual(len(choices[0]), 1)

    def test_refuse_mute(self):
        """無音や全案不合格の状態では音声を作成しない。"""
        with self.assertRaises(ValueError):
            prepare(np.zeros(SR), [0, SR])
        with self.assertRaises(ValueError):
            resolve({"beats":[[[0]]]}, {}, {"0":[]})

    def test_replies(self):
        """余分な語や複数の発声を含む素材を短い相づちにしない。"""
        unit = {"うん":{}}
        row = {"text":"うん。", "duration":.4, "bursts":1, "quiet":.1, "mos":1.7}
        self.assertIsNotNone(reaction_score(row, unit))
        self.assertIsNone(reaction_score(dict(row, text="ああ、そっか"), unit))
        self.assertIsNone(reaction_score(dict(row, bursts=2), unit))

    def test_reaction_in_gap(self):
        """本人の声に重ねず、同じ素材を繰り返さない。"""
        plan = {"sequence":[{"line":i,"support":.8} for i in (0,1,0)]}
        lines = [{"speaker":"A"},{"speaker":"B"}]
        clip = np.full(3*SR, .2)
        clip[SR:SR+SR//5] = 0
        sites = place_reactions(plan, lines, [clip]*3, {1:np.ones(SR//3)})
        self.assertEqual(len(sites), 1)
        self.assertNotIn(1, sites)

    def test_gap_constraints(self):
        """同一投票は安定した中間値とし、オチの直前に間を取る。"""
        self.assertEqual(calibrated([1, 1, 1]), [.5]*3)
        vote = {"pause":1, "quick":0, "interrupt":0, "turn":0}
        turns = [{"timing":vote,"line":0,"style":{"ask":.9}}]*4
        waits = list(gaps(turns, [{"speaker":"A","reading":"あれ"}]))
        self.assertGreaterEqual(waits[1], .19)
        self.assertGreater(waits[-1], waits[1])

    def test_learning_tiebreak(self):
        """近い点数のときだけ、かなの誤認を含まない候補を先にする。"""
        ambiguous = {"heard":"今日も腸子がいい", "score":90.}
        exact = {"heard":"今日も、調子がいい。", "score":88.}
        tied = [ambiguous, exact]
        below = [ambiguous, dict(exact, score=80.)]

        prefer_transcript(tied, "今日も調子がいい。")
        prefer_transcript(below, "今日も調子がいい。")

        self.assertIs(tied[0], exact)
        self.assertIs(below[0], ambiguous)

    def test_locked_plan(self):
        """選択後の差し替えはミキサーが拒否する。"""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_json(root/"plan.json", {"version":1})
            with self.assertRaisesRegex(ValueError, "Unexpected selection"):
                render(root, root/"plan.json", "0"*64, root)

    def test_mismatched_audio(self):
        """採点後に変化した WAV を拒否し、飽和した波形も保存しない。"""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"line-00-0.wav"
            with self.assertRaises(ValueError):
                write_wave(path, np.ones(SR))
            write_wave(path, np.full(SR,.12))
            self.assertEqual(source(path)[0].size, SR)
            row = {"line":0,"take":0,"file":path.name,"sha256":"0"*64,"segments":[]}
            with self.assertRaisesRegex(ValueError, "recording"):
                rank(root, [{}], {"takes":[row]}, {"lines":{}}, {})

    def test_subtitle_overlap(self):
        """反応は重なった期間だけ表示し、主発話の交代点で切り替える。"""
        base = {"speaker":"A","ja":"そうだね。","startMs":100,"endMs":2600}
        reply = {"speaker":"B","ja":"うん。","startMs":1200,"endMs":1510}
        result = srt([dict(base,response=reply),dict(base,startMs=2500,endMs=3800)])
        self.assertEqual(result.count("うん。"), 1)
        self.assertIn("00:00:01,510 --> 00:00:02,500", result)


if __name__ == "__main__":
    unittest.main()
