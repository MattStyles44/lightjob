import json
import sys
import unittest
from pathlib import Path

from lightjob.judge import parse_spec
from lightjob.server import judge_answer, tool_result
from lightjob.store import LightjobError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_lightjob import GATE_ANSWER, JobCase, git, make_spec

HOLDOUT_CMD = "python -c \"import src.app as a; assert a.secret_ok() == 7\""


class HoldoutTests(JobCase):
    def test_invalid_holdout_is_refused(self):
        rel = self.app.store.load_job(self.job)["spec"]["rel"]
        for bad in ([], [""], [123], "python -c pass"):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(LightjobError, "holdout must be a non-empty list of command strings"):
                    self.app.post(rel, str(self.repo), self.commit, 10, "bad holdout", holdout=bad)

    def test_holdout_hidden_from_brief_and_gate_and_enforced_by_judge(self):
        rel = self.app.store.load_job(self.job)["spec"]["rel"]
        posted = tool_result(self.app, {
            "name": "job_post",
            "arguments": {
                "spec": rel,
                "repo": str(self.repo),
                "commit": self.commit,
                "bounty": 10,
                "title": "with holdout",
                "holdout": [HOLDOUT_CMD],
            },
        })
        self.assertFalse(posted["isError"], posted)
        job_id = json.loads(posted["content"][0]["text"])["id"]

        brief = self.app.brief(job_id)
        self.assertNotIn("holdout", brief)
        self.assertNotIn("secret_ok", json.dumps(brief))

        worker = self.base / "worker"
        git(["clone", "--quiet", str(self.repo), str(worker)], self.base)
        (worker / "src" / "app.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
        git(["add", "-A"], worker)
        git(["commit", "--quiet", "-m", "round1"], worker)

        gate_res = self.app.gate(job_id, str(worker), full=True)
        self.assertEqual([c[0] for c in gate_res["commands"]], [0])

        self.app.deliver(job_id, clone=str(worker), notes="# Notes\n\n## Deviations\n\nnone\n")
        report1 = self.app.judge(job_id)
        self.assertTrue(report1["checks"]["gate"]["passed"])
        self.assertFalse(report1["checks"]["holdout"]["passed"])
        self.assertFalse(report1["passed"])
        ans1 = judge_answer(report1)
        self.assertFalse(ans1["checks"]["holdout"]["passed"])
        self.assertTrue(ans1["checks"]["holdout"]["failed"])

        with self.assertRaisesRegex(LightjobError, "holdout check\\(s\\) failed"):
            self.app.verdict(job_id, True, "", [])

        self.app.verdict(job_id, False, "holdout failed", [])

        (worker / "src" / "app.py").write_text(
            "def answer():\n    return 42\n\n\ndef secret_ok():\n    return 7\n", encoding="utf-8"
        )
        git(["add", "src/app.py"], worker)
        git(["commit", "--quiet", "-m", "round2"], worker)
        self.app.gate(job_id, str(worker), full=True)
        self.app.deliver(job_id, clone=str(worker), notes="# Notes\n\n## Deviations\n\nnone\n")
        report2 = self.app.judge(job_id)
        self.assertTrue(report2["checks"]["holdout"]["passed"])
        self.assertTrue(report2["passed"])
        self.assertTrue(self.app.verdict(job_id, True, "", [])["verdict"]["pass"])


class MaxRoundsTests(JobCase):
    gate_lines = ["max-rounds: 2", GATE_ANSWER]

    def test_parse_spec_validates_max_rounds(self):
        self.assertEqual(parse_spec(make_spec(["max-rounds: 1", GATE_ANSWER])).max_rounds, 1)
        self.assertEqual(parse_spec(make_spec(["max-rounds: 20", GATE_ANSWER])).max_rounds, 20)
        self.assertIsNone(parse_spec(make_spec([GATE_ANSWER])).max_rounds)
        for bad in ("0", "21", "-1", "two", ""):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(LightjobError, "must read max-rounds"):
                    parse_spec(make_spec([f"max-rounds: {bad}".strip(), GATE_ANSWER]))

    def test_max_rounds_blocks_extra_delivery_and_escalates_in_resume(self):
        self.assertEqual(self.app.brief(self.job)["gate"]["max_rounds"], 2)

        self.app.deliver(self.job, self.delivery({"src/app.py": "def answer():\n    return 1\n"}))
        self.app.judge(self.job)
        self.app.verdict(self.job, False, "wrong 1", [])
        res1 = self.app.resume(self.job)
        self.assertEqual((res1["next"]["who"], res1["next"]["tool"]), ("worker", "job_deliver"))

        self.app.deliver(self.job, self.delivery({"src/app.py": "def answer():\n    return 2\n"}))
        self.app.judge(self.job)
        self.app.verdict(self.job, False, "wrong 2", [])
        res2 = self.app.resume(self.job)
        self.assertEqual((res2["next"]["who"], res2["next"]["tool"]), ("poster", "job_close"))
        self.assertIn("max-rounds (2)", res2["next"]["why"])

        with self.assertRaisesRegex(LightjobError, r"reached max-rounds \(2\)"):
            self.app.deliver(self.job, self.delivery({"src/app.py": "def answer():\n    return 42\n"}))


if __name__ == "__main__":
    unittest.main()
