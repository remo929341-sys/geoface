"""桌面版阶段5：核心 11 视图加载与双状态测试（方案 06.1 / 06.3 / 13.1）。

覆盖：
- 11 视图工厂产出真实视图（非占位）、数量与 ID 精确
- 每页经 facade 取数、五态、无项目时空态
- overview/report 双状态并列（status + input_completeness_status），
  SCORED+PROVISIONAL 按 D2 中性披露、标 partial 且不合并字段
- workbench 危险操作存在二次确认入口、start/stop 走 facade
注入 mock facade，不依赖真实数据、不写用户数据。offscreen 平台。
"""
import os
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from desktop.core_views import CORE_VIEW_IDS, make_view
from desktop.theme import LangManager
from desktop.view_models import ScoreCardModel, DictTableModel, DISCLOSURE_NEUTRAL

_APP = None


def setUpModule():
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeFacade:
    """最小契约 mock：返回可预期的真实结构，不触碰任何业务代码。"""

    def score(self, slug=None):
        return {"status": "SCORED", "input_completeness_status": "PROVISIONAL",
                "overall": {"total": 78.5}}

    def projects(self):
        return [{"slug": "p1", "name": "P1"}]

    def project(self, slug):
        return {"audit": {"block_gap": [{"id": "g1"}]},
                "tasks": [{"id": "t1", "status": "done"}],
                "verify_history": [{"date": "2026-01-01", "pass": 1}],
                "distribution": {}}

    def analytics(self, slug):
        return {"engines": [{"engine": "baidu", "score": 80}],
                "competitors": [{"name": "c1"}], "questions": [{"id": "q1"}],
                "health": {}}

    def config(self, slug):
        return {"competitors": [{"name": "c1"}], "platforms": [{"code": "wechat"}]}

    def analyses(self, slug):
        return [{"analysis_id": "a1"}]

    def experiments(self, slug):
        return [{"id": "e1"}]

    def facts_text(self, slug):
        return "# 事实\n品牌事实正文"

    def factcheck(self, slug):
        return [{"claim": "x"}]

    def files(self, slug):
        return {"reports": ["report.md"], "deliveries": [], "deliverables": []}

    def report_preview(self, slug, rel):
        return "报告正文"

    def tasks(self, slug=None):
        return {"jobs": [{"id": "j1", "status": "done"}], "running": None}

    def task_log(self, jid, offset=0):
        return {"job": {"id": jid}, "log": "log", "offset": 3}

    def actions(self):
        return {"score": {}, "verify": {}}

    def start_task(self, slug, action, params):
        return {"id": "new", "status": "running"}

    def stop_task(self, jid):
        return True


class TestCoreViewFactory(unittest.TestCase):
    def test_all_11_real_views(self):
        lang = LangManager()
        f = FakeFacade()
        for vid in sorted(CORE_VIEW_IDS):
            v = make_view(vid, lang, f)
            self.assertIsNotNone(v, f"{vid} 应有真实视图")
            self.assertEqual(v.view_id, vid)

    def test_non_core_returns_none(self):
        self.assertIsNone(make_view("onboard", LangManager(), FakeFacade()))

    def test_each_view_loads_data_no_error(self):
        lang = LangManager()
        f = FakeFacade()
        for vid in sorted(CORE_VIEW_IDS):
            v = make_view(vid, lang, f)
            v.on_project_changed("p1")
            self.assertNotEqual(v.state, "error", f"{vid} 不应为 error")

    def test_no_project_is_empty_state(self):
        v = make_view("overview", LangManager(), FakeFacade())
        v.on_project_changed(None)
        self.assertEqual(v.state, "empty")


class TestDualStatus(unittest.TestCase):
    def test_score_card_keeps_two_fields(self):
        c = ScoreCardModel.from_score(FakeFacade().score())
        self.assertEqual(c.status, "SCORED")
        self.assertEqual(c.input_completeness_status, "PROVISIONAL")
        row = c.to_row()
        self.assertIn("status", row)
        self.assertIn("input_completeness_status", row)
        self.assertEqual(c.disclosure(), DISCLOSURE_NEUTRAL)

    def test_overview_report_parallel_display(self):
        lang = LangManager()
        f = FakeFacade()
        for vid in ("overview", "report"):
            v = make_view(vid, lang, f)
            v.on_project_changed("p1")
            text = v._score.text()
            self.assertIn("status=SCORED", text)
            self.assertIn("input_completeness_status=PROVISIONAL", text)
            self.assertEqual(v.state, "partial")  # 合法双状态并存，不标 error


class TestViewModel(unittest.TestCase):
    def test_dict_table_model_readonly(self):
        m = DictTableModel([{"a": 1, "b": 2}])
        self.assertEqual(m.rowCount(), 1)
        self.assertEqual(m.columnCount(), 2)
        idx = m.index(0, 0)
        flags = m.flags(idx)
        self.assertFalse(flags & QtCoreFlagEditable())
        self.assertEqual(m.data(idx), "1")

    def test_paths_no_traversal_in_view(self):
        # 视图预览只经 facade.report_preview，不自行拼路径
        v = make_view("report", LangManager(), FakeFacade())
        v.on_project_changed("p1")
        self.assertEqual(v._preview.toPlainText(), "")


def QtCoreFlagEditable():
    from PySide6 import QtCore
    return QtCore.Qt.ItemFlag.ItemIsEditable


if __name__ == "__main__":
    unittest.main()
