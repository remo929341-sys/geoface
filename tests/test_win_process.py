"""阶段 3：Windows 进程适配器测试（方案 8.1）。

全部用 mock，不依赖管理员权限、不真的杀进程。验证：
- pid_alive 四分类（存活/ProcessLookupError/PermissionError/WinError87/其他 OSError）；
- terminate_tree 的进程组路径与回退链断言；
- WinJob / is_alive_exact 在非 Windows 的 no-op 回退与导入安全。
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from core import win_process as W


class PidAliveTest(unittest.TestCase):
    def test_live_pid(self):
        with mock.patch.object(os, "kill", return_value=None):
            self.assertTrue(W.pid_alive(4242))

    def test_process_lookup_error_is_dead(self):
        with mock.patch.object(os, "kill", side_effect=ProcessLookupError):
            self.assertFalse(W.pid_alive(999999))

    def test_permission_error_keeps_alive(self):
        with mock.patch.object(os, "kill", side_effect=PermissionError):
            self.assertTrue(W.pid_alive(999999))

    def test_winerror87_is_dead(self):
        err = OSError(5, "The parameter is incorrect", None, 87)
        self.assertEqual(getattr(err, "winerror", None), 87)
        with mock.patch.object(os, "kill", side_effect=err):
            self.assertFalse(W.pid_alive(999999))

    def test_other_oserror_keeps_alive_and_logs(self):
        other = OSError(5, "Input/output error")
        log = mock.Mock()
        with mock.patch.object(os, "kill", side_effect=other):
            self.assertTrue(W.pid_alive(999999, log=log))
        log.assert_called_once()
        self.assertIn("OSError", str(log.call_args))

    def test_is_alive_exact_falls_back_on_non_windows(self):
        if W.IS_WINDOWS:
            self.skipTest("仅验证非 Windows 回退分支")
        with mock.patch.object(os, "kill", side_effect=ProcessLookupError):
            self.assertFalse(W.is_alive_exact(999999))


class TerminateTreeTest(unittest.TestCase):
    def test_posix_process_group_path(self):
        """进程组 API 可用时（POSIX / mock 补足）走 killpg，保持既有编排链。"""
        with mock.patch.object(os, "getpgid", return_value=4321, create=True) as g, \
             mock.patch.object(os, "killpg", create=True) as k:
            ok = W.terminate_tree(4321, log=mock.Mock())
        self.assertTrue(ok)
        g.assert_called_once_with(4321)
        k.assert_called_once()

    def test_winerror_on_process_group_no_crash(self):
        """进程组 API 抛 OSError 时不冒泡，返回 False 由调用方决定回退。"""
        with mock.patch.object(os, "getpgid", side_effect=OSError("boom"), create=True):
            ok = W.terminate_tree(4321, log=mock.Mock())
        self.assertFalse(ok)

    @unittest.skipUnless(os.name == "nt", "仅 Windows 验证进程树兜底")
    def test_windows_fallback_uses_taskkill_when_no_process_group_api(self):
        """Windows 原生 os 无 getpgid/killpg → 回退 taskkill /T /F（mock 不真杀）。"""
        real_getpgid = getattr(os, "getpgid", None)
        try:
            if hasattr(os, "getpgid"):
                del os.getpgid
            done = mock.Mock(returncode=0)
            with mock.patch.object(W.WinJob, "assign", side_effect=OSError("no admin")), \
                 mock.patch.object(W.subprocess, "run", return_value=done) as run:
                ok = W.terminate_tree(4321, log=mock.Mock())
            self.assertTrue(ok)
            args = run.call_args[0][0]
            self.assertEqual(args[:2], ["taskkill", "/PID"])
            self.assertIn("/T", args)
            self.assertIn("/F", args)
        finally:
            if real_getpgid is not None:
                os.getpgid = real_getpgid


class WinJobNonWindowsTest(unittest.TestCase):
    def test_context_manager_import_safe_and_noop(self):
        """WinJob 上下文在任何平台都能 import 与 with，不抛异常。"""
        with W.WinJob() as job:
            self.assertIsNotNone(job)
            # 非 Windows：assign 恒 False；Windows：未真绑定时不落盘、不杀进程
            if not W.IS_WINDOWS:
                self.assertFalse(job.assign(1))


if __name__ == "__main__":
    unittest.main()
