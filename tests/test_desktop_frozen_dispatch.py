"""桌面版阶段 7 收尾：frozen Worker 入口分派测试（方案 8.1 / 阶段3遗留修复）。

覆盖：
- 非 frozen 时 _try_frozen_task 返回 None（GUI 路径不受影响）
- frozen 且无任务标志返回 None
- frozen 任务载荷被 decode 后交给 geo.main() 既有 argparse 分派，sys.argv 正确还原
- geo.main() 正常返回=0；SystemExit.code 作为退出码；异常不吞
- 载荷损坏（decode 返回 None）返回 None 而非静默成功

全 mock geo.main 与 worker_protocol，不触发真实 CLI/联网/写入。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT), str(_ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from desktop import app as appmod  # noqa: E402


class TestTryFrozenTask(unittest.TestCase):
    def test_non_frozen_returns_none(self):
        with mock.patch.object(appmod, "_dispatch_frozen_task") as d:
            with mock.patch("core.worker_protocol.is_frozen", return_value=False):
                self.assertIsNone(appmod._try_frozen_task(["ignored"]))
        d.assert_not_called()

    def test_frozen_without_flag_returns_none(self):
        with mock.patch("core.worker_protocol.is_frozen", return_value=True), \
             mock.patch("core.worker_protocol.decode_task_argv", return_value=None), \
             mock.patch.object(appmod, "_dispatch_frozen_task") as d:
            self.assertIsNone(appmod._try_frozen_task(["--offscreen"]))
        d.assert_not_called()

    def test_frozen_with_task_dispatches(self):
        task = {"action": "list", "argv": []}
        with mock.patch("core.worker_protocol.is_frozen", return_value=True), \
             mock.patch("core.worker_protocol.decode_task_argv", return_value=task), \
             mock.patch.object(appmod, "_dispatch_frozen_task", return_value=0) as d:
            self.assertEqual(appmod._try_frozen_task(["--_geolook-task", "payload"]), 0)
        d.assert_called_once_with(task)


class TestDispatchFrozenTask(unittest.TestCase):
    def _fake_geo_module(self, effect):
        m = mock.MagicMock()
        m.main.side_effect = effect
        return m

    def test_builds_argv_and_restores(self):
        saved = list(sys.argv)
        fake = self._fake_geo_module(lambda: None)
        with mock.patch.dict(sys.modules, {"geo": fake}):
            rc = appmod._dispatch_frozen_task({"action": "score", "argv": ["--slug", "cnipa"]})
        self.assertEqual(rc, 0)
        self.assertEqual(sys.argv, saved)
        fake.main.assert_called_once()

    def test_systemexit_code_propagates(self):
        fake = self._fake_geo_module(SystemExit(2))
        with mock.patch.dict(sys.modules, {"geo": fake}):
            self.assertEqual(appmod._dispatch_frozen_task({"action": "bad"}), 2)

    def test_systemexit_none_is_zero(self):
        fake = self._fake_geo_module(SystemExit(None))
        with mock.patch.dict(sys.modules, {"geo": fake}):
            self.assertEqual(appmod._dispatch_frozen_task({"action": "list"}), 0)

    def test_no_action_runs_geo_without_subcommand(self):
        fake = self._fake_geo_module(lambda: None)
        with mock.patch.dict(sys.modules, {"geo": fake}):
            self.assertEqual(appmod._dispatch_frozen_task({"action": None, "argv": []}), 0)
        fake.main.assert_called_once()

    def test_restores_argv_on_exception(self):
        saved = list(sys.argv)
        def boom():
            raise RuntimeError("business failed")
        fake = self._fake_geo_module(boom)
        with mock.patch.dict(sys.modules, {"geo": fake}):
            with self.assertRaises(RuntimeError):
                appmod._dispatch_frozen_task({"action": "report", "argv": ["--slug", "x"]})
        self.assertEqual(sys.argv, saved)


class TestMainDispatchOrder(unittest.TestCase):
    def test_frozen_task_returns_before_gui_and_lock(self):
        task = {"action": "list", "argv": []}
        with mock.patch.object(appmod, "_try_frozen_task", return_value=7) as t, \
             mock.patch.object(appmod, "try_acquire") as acq, \
             mock.patch("PySide6.QtWidgets.QApplication") as qapp:
            rc = appmod.main(["--_geolook-task", "payload"])
        self.assertEqual(rc, 7)
        t.assert_called_once_with(["--_geolook-task", "payload"])
        acq.assert_not_called()  # 分派先于单实例锁
        qapp.assert_not_called()  # 分派先于 GUI


if __name__ == "__main__":
    unittest.main()
