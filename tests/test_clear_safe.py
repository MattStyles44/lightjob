import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lightjob import server
from test_deliver_clone import CloneCase
from test_lightjob import GATE_ANSWER, git

FAIL_CMD = f'"{sys.executable}" -c "raise SystemExit(1)"'


class ClearSafeTests(CloneCase):
    def test_post_deliver_verdict_and_merge_clear_safe(self):
        repo = self.repo
        git(["config", "user.name", "Repo Owner"], repo)
        git(["config", "user.email", "owner@example.invalid"], repo)
        posted = self.app.post(str(repo / "docs" / "spec.md"), str(repo), self.commit, 50, "Clear safe post")
        self.assertIs(posted.get("clear_safe"), True)

        self.work()
        self.app.gate(self.job, str(self.worker()), full=True)
        delivered = self.app.deliver(self.job, clone=str(self.worker()), notes="Built.\n\n## Deviations\nnone\n")
        self.assertIs(delivered.get("clear_safe"), True)

        self.app.judge(self.job)
        failed = self.app.verdict(self.job, False, "needs another round", [])
        self.assertIs(failed.get("clear_safe"), True)

        worker = self.worker()
        (worker / "src" / "app.py").write_text("def answer():\n    return 42\n\n", encoding="utf-8")
        git(["add", "src/app.py"], worker)
        git(["commit", "--quiet", "-m", "round 2"], worker)
        self.app.gate(self.job, str(worker), full=True)
        delivered2 = server.call_tool(self.app, "job_deliver", {
            "job": self.job,
            "clone": str(worker),
            "notes": "Round 2.\n\n## Deviations\nnone\n",
        })
        self.assertIs(delivered2.get("clear_safe"), True)

        self.app.judge(self.job)
        passed = server.call_tool(self.app, "job_verdict", {
            "job": self.job,
            "pass": True,
            "answers": [],
        })
        self.assertNotIn("clear_safe", passed)

        paid = server.call_tool(self.app, "job_pay", {"job": self.job})
        self.assertNotIn("clear_safe", paid)

        merged = server.call_tool(self.app, "job_merge", {"job": self.job})
        self.assertTrue(merged["merged"])
        self.assertIs(merged.get("clear_safe"), True)


class ClearSafeFailedMergeTests(CloneCase):
    gate_lines = [GATE_ANSWER]

    def test_failed_merge_omits_clear_safe(self):
        spec = self.repo / "docs" / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8") + f"\n```lightjob-merge\n{FAIL_CMD}\n```\n", encoding="utf-8")
        git(["add", "docs/spec.md"], self.repo)
        git(["commit", "--quiet", "-m", "add failing merge"], self.repo)
        commit = git(["rev-parse", "HEAD"], self.repo)
        job = self.app.post(str(spec), str(self.repo), commit, 50, "Failing merge")["id"]

        worker = self.repo.parent / "w-fail-merge"
        git(["clone", "--quiet", str(self.repo), str(worker)], self.repo.parent)
        (worker / "src" / "app.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
        git(["add", "src/app.py"], worker)
        git(["commit", "--quiet", "-m", "work"], worker)

        self.app.gate(job, str(worker), full=True)
        self.app.deliver(job, clone=str(worker), notes="Done.\n\n## Deviations\nnone\n")
        self.app.judge(job)
        self.app.verdict(job, True, "", [])
        merged = self.app.merge(job)
        self.assertFalse(merged["merged"])
        self.assertNotIn("clear_safe", merged)


if __name__ == "__main__":
    unittest.main()
