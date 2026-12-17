"""阶段 3：Worker frozen 入口协议测试（方案 8.1）。

验证源码/frozen 两种 argv 协议、载荷往返、损坏载荷不静默通过、
以及 remap_for_frozen 不重复业务逻辑（仅包装既有 cmd）。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from core import worker_protocol as P


class WorkerArgvTest(unittest.TestCase):
    def test_source_mode_uses_python_and_geo_py(self):
        cmd = P.worker_argv("audit", {"slug": "x", "--no-recrawl": True})
        self.assertEqual(cmd[1], "-u")
        self.assertTrue(cmd[2].endswith("geo.py"))
        self.assertEqual(cmd[3], "audit")
        self.assertIn("--slug", cmd)
        self.assertIn("x", cmd)
        self.assertIn("--no-recrawl", cmd)

    def test_frozen_mode_uses_self_exe_and_payload(self):
        with mock.patch.object(P, "is_frozen", return_value=True):
            cmd = P.worker_argv("audit", {"slug": "x"}, app_exe="C:/app/GeoLook.exe")
        self.assertEqual(cmd[0], "C:/app/GeoLook.exe")
        self.assertEqual(cmd[1], P.TASK_FLAG)
        # 关键：不再拼 python.exe + geo.py
        self.assertNotIn("-u", cmd)
        self.assertFalse(any(str(x).endswith("geo.py") for x in cmd))

    def test_roundtrip_frozen_payload(self):
        with mock.patch.object(P, "is_frozen", return_value=True):
            cmd = P.worker_argv("sample", ["--slug", "x", "--limit", "5"])
        task = P.decode_task_argv(cmd)
        self.assertEqual(task["action"], "sample")
        self.assertEqual(task["argv"], ["--slug", "x", "--limit", "5"])

    def test_non_task_argv_returns_none(self):
        self.assertIsNone(P.decode_task_argv(["python", "-u", "geo.py", "audit"]))

    def test_corrupt_payload_returns_none(self):
        self.assertIsNone(P.decode_task_argv([P.TASK_FLAG, "!!!not-base64!!!"]))

    def test_run_frozen_task_dispatches_to_injected_cli(self):
        with mock.patch.object(P, "is_frozen", return_value=True):
            cmd = P.worker_argv("report", ["--slug", "x"])
        dispatched = mock.Mock(return_value=0)
        rc = P.run_frozen_task(cmd, dispatched)
        self.assertEqual(rc, 0)
        dispatched.assert_called_once_with("report", ["--slug", "x"])

    def test_run_frozen_task_rejects_corrupt_without_silent_success(self):
        with self.assertRaises(ValueError):
            P.run_frozen_task([P.TASK_FLAG, "bad"], mock.Mock())

    def test_run_frozen_task_non_task_returns_none(self):
        self.assertIsNone(P.run_frozen_task(["python", "geo.py"], mock.Mock()))


class RemapTest(unittest.TestCase):
    def test_non_frozen_returns_same_cmd(self):
        cmd = [sys.executable, "-u", "geo.py", "audit", "--slug", "x"]
        self.assertEqual(P.remap_for_frozen(cmd), cmd)

    def test_frozen_remaps_without_changing_business_params(self):
        cmd = [sys.executable, "-u", "geo.py", "score", "--slug", "x", "--score-version", "v1"]
        with mock.patch.object(P, "is_frozen", return_value=True):
            remapped = P.remap_for_frozen(cmd, app_exe="App.exe")
        self.assertEqual(remapped[0], "App.exe")
        self.assertEqual(remapped[1], P.TASK_FLAG)
        task = P.decode_task_argv(remapped)
        # 业务参数原封不动透传，未重写任何业务逻辑
        self.assertEqual(task["action"], "score")
        self.assertEqual(task["argv"], ["--slug", "x", "--score-version", "v1"])


if __name__ == "__main__":
    unittest.main()
