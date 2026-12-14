import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import geolib as G
import jobs as J


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._orig_dir = J.JOBS_DIR
        J.JOBS_DIR = Path(self.tmp.name) / ".jobs"
        self.addCleanup(setattr, J, "JOBS_DIR", self._orig_dir)
        J._running.clear()
        J._procs.clear()
        self.addCleanup(J._running.clear)
        self.addCleanup(J._procs.clear)

    def _write_job(self, job_id, **kw):
        job = {"id": job_id, "slug": "x", "action": "audit", "label": "页面体检",
               "status": "running", "started_at": "2026-07-28T10:00:00",
               "finished_at": None, "exit_code": None}
        job.update(kw)
        J.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        (J.JOBS_DIR / f"{job_id}.json").write_text(json.dumps(job), "utf-8")
        return job

    def test_reap_orphans_dead_pid(self):
        self._write_job("deadjob12345", pid=999999)
        with mock.patch.object(J.os, "kill", side_effect=ProcessLookupError):
            n = J.reap_orphans()
        self.assertEqual(n, 1)
        j = J.get("deadjob12345")
        self.assertEqual(j["status"], "interrupted")
        self.assertTrue(j["finished_at"])

    def test_reap_orphans_live_pid_untouched(self):
        self._write_job("livejob12345", pid=os.getpid())
        n = J.reap_orphans()
        self.assertEqual(n, 0)
        self.assertEqual(J.get("livejob12345")["status"], "running")

    def test_reap_orphans_skips_non_running(self):
        self._write_job("donejob123456", status="done", pid=999999)
        with mock.patch.object(J.os, "kill", side_effect=ProcessLookupError):
            n = J.reap_orphans()
        self.assertEqual(n, 0)
        self.assertEqual(J.get("donejob123456")["status"], "done")

    def test_start_popen_failure_marks_failed(self):
        with mock.patch.object(J.subprocess, "Popen", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                J.start("x", "audit")
        jobs = list(J.JOBS_DIR.glob("*.json"))
        self.assertEqual(len(jobs), 1)
        j = json.loads(jobs[0].read_text("utf-8"))
        self.assertEqual(j["status"], "failed")
        self.assertIn("boom", j["error"])
        self.assertTrue(j["finished_at"])
        self.assertNotIn(j["id"], J._procs)
        self.assertNotIn("x", J._running)

    def test_start_writes_pid(self):
        proc = mock.Mock()
        proc.pid = 424242
        proc.wait.return_value = 0
        with mock.patch.object(J.subprocess, "Popen", return_value=proc):
            job = J.start("x", "audit")
        j = J.get(job["id"])
        self.assertEqual(j["pid"], 424242)

    def test_stop_fallback_by_pid(self):
        self._write_job("orphan1234567", pid=31337)
        # create=True: Windows 的 os 没有 getpgid/killpg，但本测试验证的是 stop()
        # 的兜底编排逻辑（取 pid → 杀进程组 → 回写 stopped），与平台无关；
        # 用 mock 补足这两个 POSIX 属性即可让同一条逻辑在 Windows 上被测到。
        with mock.patch.object(J.os, "getpgid", return_value=31337, create=True) as g, \
             mock.patch.object(J.os, "killpg", create=True) as k:
            ok = J.stop("orphan1234567")
        self.assertTrue(ok)
        g.assert_called_once_with(31337)
        k.assert_called_once()
        j = J.get("orphan1234567")
        self.assertEqual(j["status"], "stopped")
        self.assertTrue(j["finished_at"])

    def test_reap_skips_young_job_without_pid(self):
        self._write_job("youngjob12345")  # 刚落盘、还没来得及补 pid
        self.assertEqual(J.reap_orphans(), 0)
        self.assertEqual(J.get("youngjob12345")["status"], "running")

    def test_reap_old_job_without_pid(self):
        p = J.JOBS_DIR / "oldjob1234567.json"
        self._write_job("oldjob1234567")
        old = 1700000000  # 2023 年，远超 60s 窗口
        os.utime(p, (old, old))
        self.assertEqual(J.reap_orphans(), 1)
        self.assertEqual(J.get("oldjob1234567")["status"], "interrupted")

    def test_stop_unknown_job(self):
        self.assertFalse(J.stop("nosuchjob000"))

    def test_get_corrupt_json_returns_none(self):
        J.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        (J.JOBS_DIR / "badjob123456.json").write_text("{not json", "utf-8")
        self.assertIsNone(J.get("badjob123456"))


class ReapOrphansWindowsTest(unittest.TestCase):
    """GAP-7-01：reap_orphans 的 PID 存活检查必须兼容 Windows 平台差异。

    不修改 Job 五态语义：只有被判定为"进程不存在"的 running 任务才回写 interrupted。
    四分类：ProcessLookupError→回收；PermissionError→保守存活；
    OSError winerror==87→回收；其他 OSError→记录并保守存活（不回收）。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._orig_dir = J.JOBS_DIR
        J.JOBS_DIR = Path(self.tmp.name) / ".jobs"
        self.addCleanup(setattr, J, "JOBS_DIR", self._orig_dir)
        J._running.clear()
        J._procs.clear()
        self.addCleanup(J._running.clear)
        self.addCleanup(J._procs.clear)

    def _write_job(self, job_id, **kw):
        job = {"id": job_id, "slug": "x", "action": "audit", "label": "页面体检",
               "status": "running", "started_at": "2026-07-28T10:00:00",
               "finished_at": None, "exit_code": None}
        job.update(kw)
        J.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        (J.JOBS_DIR / f"{job_id}.json").write_text(json.dumps(job), "utf-8")
        return job

    # 场景1：无效 PID 抛 ProcessLookupError → 正常回收（POSIX 语义，回归保障）
    def test_process_lookup_error_reaps(self):
        self._write_job("pl_err_job", pid=999999)
        with mock.patch.object(J.os, "kill", side_effect=ProcessLookupError):
            n = J.reap_orphans()
        self.assertEqual(n, 1)
        self.assertEqual(J.get("pl_err_job")["status"], "interrupted")

    # 场景2：无效 PID 抛 OSError(winerror=87) → 正常回收（Windows 平台差异）
    def test_winerror87_reaps(self):
        self._write_job("win87_job", pid=999999)
        win_err = OSError(5, "The parameter is incorrect", None, 87)
        self.assertEqual(getattr(win_err, "winerror", None), 87)  # 确认构造命中分支
        with mock.patch.object(J.os, "kill", side_effect=win_err):
            n = J.reap_orphans()
        self.assertEqual(n, 1)
        self.assertEqual(J.get("win87_job")["status"], "interrupted")
        self.assertTrue(J.get("win87_job")["finished_at"])

    # 场景3：当前存活 PID → 不回收
    def test_live_pid_not_reaped(self):
        self._write_job("live_pid_job", pid=os.getpid())
        n = J.reap_orphans()  # 不 mock，真实检查当前进程
        self.assertEqual(n, 0)
        self.assertEqual(J.get("live_pid_job")["status"], "running")

    # 场景4：PermissionError → 保守视为存活，不回收
    def test_permission_error_not_reaped(self):
        self._write_job("perm_err_job", pid=999999)
        with mock.patch.object(J.os, "kill", side_effect=PermissionError):
            n = J.reap_orphans()
        self.assertEqual(n, 0)
        self.assertEqual(J.get("perm_err_job")["status"], "running")

    # 场景5：其他 OSError（winerror!=87）→ 不误回收，记录异常后保守存活
    def test_other_oserror_not_reaped_and_logged(self):
        self._write_job("other_oserr_job", pid=999999)
        # errno=5 (EIO)：在 Windows 既非 PermissionError 也非 ProcessLookupError，
        # 且 winerror 为 None（非 87），是真正的"其他 OSError"。
        other = OSError(5, "Input/output error")
        self.assertNotIsInstance(other, PermissionError)
        self.assertNotIsInstance(other, ProcessLookupError)
        self.assertNotEqual(getattr(other, "winerror", None), 87)
        with mock.patch.object(J.os, "kill", side_effect=other), \
             mock.patch.object(J.G, "info") as info:
            n = J.reap_orphans()
        self.assertEqual(n, 0)
        self.assertEqual(J.get("other_oserr_job")["status"], "running")
        # 确认异常被记录（留痕），且信息含 pid 便于排查
        self.assertTrue(info.called)
        self.assertTrue(any("OSError" in str(c) for c in info.call_args_list))

    # 场景6：孤儿任务与正常任务混合 → 孤儿回收、正常任务继续 running
    def test_mixed_orphan_and_live_jobs(self):
        self._write_job("mixed_orphan", pid=999998)
        self._write_job("mixed_live", pid=os.getpid())
        def kill_side_effect(pid, sig):
            if pid == os.getpid():
                return None  # 存活进程：os.kill 成功返回
            raise ProcessLookupError  # 孤儿进程：不存在
        with mock.patch.object(J.os, "kill", side_effect=kill_side_effect):
            n = J.reap_orphans()
        self.assertEqual(n, 1)
        self.assertEqual(J.get("mixed_orphan")["status"], "interrupted")
        self.assertEqual(J.get("mixed_live")["status"], "running")

    # 场景7：回收过程中遇到异常 → 不影响其他任务处理
    def test_one_job_error_does_not_block_others(self):
        # 第一个 job 触发"其他 OSError"（保守跳过），第二个 job 是正常孤儿应被回收；
        # jobs.py 单任务异常被隔离，循环继续处理后续任务。
        self._write_job("err_a_job", pid=999997)
        self._write_job("clean_b_job", pid=999996)
        def kill_side_effect(pid, sig):
            if pid == 999997:
                raise OSError(5, "unexpected I/O failure")  # 未识别 OSError（非 PE/非 87）
            raise ProcessLookupError  # 996 走这里 → 回收
        with mock.patch.object(J.os, "kill", side_effect=kill_side_effect):
            n = J.reap_orphans()
        # 未识别 OSError 的任务被保守跳过；孤儿任务仍被正常回收，异常未阻断循环
        self.assertEqual(J.get("err_a_job")["status"], "running")
        self.assertEqual(J.get("clean_b_job")["status"], "interrupted")
        self.assertEqual(n, 1)

    # 场景8：原生 Windows 真实进程 PID 存活检查集成测试（不靠 mock）
    @unittest.skipUnless(os.name == "nt", "仅在原生 Windows 运行真实进程集成测试")
    def test_real_windows_pid_liveness_integration(self):
        """真实调用 os.kill(pid,0)，不 mock，验证 Windows 平台差异下 reap_orphans 行为。

        说明：Windows 上刚退出的子进程 PID 在句柄完全释放前 os.kill(pid,0) 仍可能
        返回"存活"（OpenProcess 成功），这是平台固有语义，不能据此断言进程已死；
        真正稳定触发 WinError 87 的是"从未存在/已彻底回收的无效 PID"。因此本集成
        测试用两条真实记录验证闭环：
          - 真实无效 PID（本机 WinError 87）→ 应回收为 interrupted，且不崩溃；
          - 真实存活子进程 PID → os.kill 成功返回 → 保守不回收。
        """
        import subprocess as sp
        # 先确认本机真实无效 PID 确实抛 WinError 87（平台语义前置断言）
        dead_pid = 99999999
        win87 = False
        try:
            os.kill(dead_pid, 0)
        except OSError as exc:
            win87 = getattr(exc, "winerror", None) == 87
        self.assertTrue(win87, "本机 Windows 无效 PID 未抛 WinError 87，集成测试前提不成立")

        # 真实无效 PID 的 running 任务 → 修复后正常回收（真平台，无 mock）
        self._write_job("real_invalid_pid_job", pid=dead_pid)
        # 真实存活子进程 → 不回收（真平台，无 mock）
        live = sp.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
        try:
            self._write_job("real_live_child_job", pid=live.pid)
            n = J.reap_orphans()
        finally:
            live.terminate()
            live.wait(timeout=10)

        self.assertEqual(n, 1)
        self.assertEqual(J.get("real_invalid_pid_job")["status"], "interrupted")
        self.assertTrue(J.get("real_invalid_pid_job")["finished_at"])
        self.assertEqual(J.get("real_live_child_job")["status"], "running")


if __name__ == "__main__":
    unittest.main()
