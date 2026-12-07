"""cron 表达式与调度器测试。"""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime

from pyclaw.automation.cron import CronExpr, CronScheduler

from .helpers import TempHome


class TestCronExpr(unittest.TestCase):
    def test_every_15_minutes(self) -> None:
        expr = CronExpr("*/15 * * * *")
        nxt = expr.next_after(datetime(2026, 1, 1, 10, 3))
        self.assertEqual(nxt, datetime(2026, 1, 1, 10, 15))
        self.assertTrue(expr.matches(datetime(2026, 1, 1, 10, 30)))
        self.assertFalse(expr.matches(datetime(2026, 1, 1, 10, 31)))

    def test_weekday(self) -> None:
        expr = CronExpr("0 9 * * 1")
        # 2026-01-01 是周四，下一个周一应是 01-05
        nxt = expr.next_after(datetime(2026, 1, 1, 12, 0))
        self.assertEqual(nxt, datetime(2026, 1, 5, 9, 0))

    def test_day_or_weekday(self) -> None:
        expr = CronExpr("0 0 1 * 1")
        nxt = expr.next_after(datetime(2026, 1, 1, 12, 0))
        self.assertEqual(nxt, datetime(2026, 1, 5, 0, 0))  # 周一优先于 2 月 1 日

    def test_ranges_lists_steps(self) -> None:
        expr = CronExpr("0 9-11 * * 1,3,5")
        self.assertEqual(expr.hours, {9, 10, 11})
        self.assertEqual(expr.weekdays, {1, 3, 5})
        expr2 = CronExpr("0-30/10 * * * *")
        self.assertEqual(expr2.minutes, {0, 10, 20, 30})

    def test_names(self) -> None:
        expr = CronExpr("0 9 * jan mon")
        self.assertEqual(expr.months, {1})
        self.assertEqual(expr.weekdays, {1})

    def test_sunday_alias(self) -> None:
        expr = CronExpr("0 0 * * 7")
        self.assertEqual(expr.weekdays, {0})

    def test_invalid(self) -> None:
        for bad in ("* * * *", "60 * * * *", "* * * * bad", ""):
            with self.assertRaises(ValueError, msg=bad):
                CronExpr(bad)


class TestScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.db = self.home.path / "state.db"
        self.calls: list[tuple[str, str]] = []

        def runner(prompt: str, session: str) -> str:
            self.calls.append((prompt, session))
            return "done"

        self.scheduler = CronScheduler(self.db, runner, check_interval=1)

    def test_add_list_remove(self) -> None:
        job = self.scheduler.add(cron="0 9 * * *", prompt="早上好", session_key="agent:main:main")
        self.assertTrue(job["id"].startswith("job-"))
        self.assertTrue(job["next_run"])
        jobs = self.scheduler.list()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["prompt"], "早上好")
        self.assertTrue(self.scheduler.remove(job["id"]))
        self.assertFalse(self.scheduler.remove(job["id"]))
        self.assertEqual(self.scheduler.list(), [])

    def test_invalid_prompt(self) -> None:
        with self.assertRaises(ValueError):
            self.scheduler.add(cron="0 9 * * *", prompt="   ")

    def test_tick_runs_due_job(self) -> None:
        job = self.scheduler.add(cron="* * * * *", prompt="ping", session_key="agent:main:main")
        # 把 next_run 改成过去，模拟到点
        conn = sqlite3.connect(str(self.db))
        conn.execute(
            "UPDATE cron_jobs SET next_run = ? WHERE id = ?",
            ("2000-01-01T00:00", job["id"]),
        )
        conn.commit()
        conn.close()

        self.assertEqual(self.scheduler.tick(), 1)
        self.assertEqual(self.calls, [("ping", "agent:main:main")])
        updated = self.scheduler.get(job["id"])
        assert updated is not None
        self.assertTrue(updated["last_status"].startswith("ok"))
        # 执行完应推进 next_run，不会重复触发
        self.assertEqual(self.scheduler.tick(), 0)

    def test_pause(self) -> None:
        job = self.scheduler.add(cron="* * * * *", prompt="ping")
        conn = sqlite3.connect(str(self.db))
        conn.execute("UPDATE cron_jobs SET next_run = ? WHERE id = ?", ("2000-01-01T00:00", job["id"]))
        conn.commit()
        conn.close()
        self.assertTrue(self.scheduler.set_enabled(job["id"], False))
        self.assertEqual(self.scheduler.tick(), 0)
        self.assertEqual(self.calls, [])

    def test_failing_runner_does_not_raise(self) -> None:
        def bad_runner(prompt: str, session: str) -> str:
            raise RuntimeError("boom")

        scheduler = CronScheduler(self.db, bad_runner)
        job = scheduler.add(cron="* * * * *", prompt="x")
        conn = sqlite3.connect(str(self.db))
        conn.execute("UPDATE cron_jobs SET next_run = ? WHERE id = ?", ("2000-01-01T00:00", job["id"]))
        conn.commit()
        conn.close()
        self.assertEqual(scheduler.tick(), 1)
        updated = scheduler.get(job["id"])
        assert updated is not None
        self.assertIn("error", updated["last_status"])


if __name__ == "__main__":
    unittest.main()
