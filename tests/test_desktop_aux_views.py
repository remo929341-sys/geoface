"""桌面版阶段6：辅助 6 视图测试（方案 06.2 / 6.3 / 12.2）。

覆盖：
- 6 辅助视图 offscreen 加载、五态、项目上下文
- 危险写操作统一二次确认：confirm_dangerous 存在且被各视图调用
- SettingsView 密钥 Password 掩码、不回显、不进 QSettings
- PublishingView 逐篇发布（每篇按钮 + 二次确认）
- OnboardView 独立入口 + 建项目后 project_created 信号
- 评分双状态不被合并/隐藏（辅助视图不展示评分摘要）
全 mock facade，不触发真实写入、发布、建项目、联网。
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets
from desktop.aux_views import AUX_VIEW_IDS, make_aux_view
from desktop.theme import LangManager

_APP: QtWidgets.QApplication | None = None


def setUpModule():
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeFacade:
    """最小契约 mock：返回可预期结构，不触碰真实业务数据。"""

    def _v1_root(self):
        return _ROOT

    def review_pending(self, slug, limit=None):
        return [{"analysis_id": "a1", "sample_id": "s1", "status": "partial", "confidence": 0.4}]

    def review_submit(self, slug, payload):
        return {"annotation_id": "an1"}

    def sample_get(self, slug, key):
        return {"sample_id": key, "text": "样本原文"}

    def project(self, slug):
        return {"audit": {"avg_score": 88, "page_count": 10, "site": {"host": "x.com"},
                          "site_issues": [{"issue": "缺 meta"}]}}

    def asset_tree(self, slug):
        return [{"path": "llms.txt", "size": 12}]

    def asset_read(self, slug, rel):
        return {"path": rel, "text": "asset content"}

    def asset_write(self, slug, rel, text):
        return {"path": rel, "size": len(text)}

    def config(self, slug):
        return {"slug": slug, "market": "cn", "brand": {"name": "测试品牌"}}

    def publish_info(self, slug):
        return {"publishers": [
            {"code": "github", "name": "GitHub", "note": "n", "market": "general",
             "env": ["GITHUB_TOKEN"], "missing": ["GITHUB_TOKEN"], "cfg": []}],
            "records": [{"platform": "github", "path": "content/a.md", "ok": True}]}

    def save_config(self, slug, cfg):
        return {"ok": True}

    def write_env(self, updates):
        return None

    def publish_now(self, slug, code, rel, title=""):
        return {"ok": True, "note": "已发布"}

    def create_project(self, url, name, slug, market, max_pages):
        return {"slug": slug or "newslug"}


class TestAuxViews(unittest.TestCase):
    def setUp(self):
        self.lang = LangManager()
        self.facade = FakeFacade()

    def _make(self, vid):
        return make_aux_view(vid, self.lang, self.facade)

    # ---------- 6 视图加载 ----------
    def test_all_six_views_load_real_state(self):
        for vid in sorted(AUX_VIEW_IDS):
            v = self._make(vid)
            self.assertIsNotNone(v, vid)
            v.on_project_changed("p1")
            self.assertIn(v.state, ("success", "empty", "partial"), f"{vid}: {v.state}")
            self.assertTrue(hasattr(v, "on_project_changed"))

    def test_view_ids_exact(self):
        self.assertEqual(AUX_VIEW_IDS, {"samples", "siteaudit", "assets",
                                        "settings", "publishing", "onboard"})
        self.assertIsNone(self._make("overview"))  # 核心视图不属于辅助工厂

    def test_factory_rejects_unknown(self):
        self.assertIsNone(self._make("not_exist"))

    # ---------- 危险确认 ----------
    def test_all_dangerous_views_have_confirm(self):
        for vid in ("samples", "assets", "settings", "publishing", "onboard"):
            self.assertTrue(hasattr(self._make(vid), "confirm_dangerous"), vid)

    def test_samples_review_requires_confirm(self):
        v = self._make("samples")
        v.on_project_changed("p1")
        v._f_field.setText("f")
        v._f_old.setText("o")
        v._f_new.setText("n")
        v._f_reason.setText("r")
        with mock.patch.object(v, "confirm_dangerous", return_value=False), \
             mock.patch.object(self.facade, "review_submit") as rs:
            v._on_submit_review()
        rs.assert_not_called()  # 未确认不得写入

    def test_asset_write_requires_confirm(self):
        v = self._make("assets")
        v.on_project_changed("p1")
        v._current = "llms.txt"
        v._editor.setPlainText("new")
        with mock.patch.object(v, "confirm_dangerous", return_value=False), \
             mock.patch.object(self.facade, "asset_write") as aw:
            v._on_save()
        aw.assert_not_called()

    def test_publish_requires_confirm_per_article(self):
        v = self._make("publishing")
        v.on_project_changed("p1")
        v._chapter.setText("content/a.md")
        v._code.setCurrentText("github")
        with mock.patch.object(v, "confirm_dangerous", return_value=False), \
             mock.patch.object(self.facade, "publish_now") as pn:
            v._on_publish()
        pn.assert_not_called()  # 未逐篇确认不得外发

    def test_onboard_create_requires_confirm(self):
        v = self._make("onboard")
        v._f_name.setText("新品牌")
        with mock.patch.object(v, "confirm_dangerous", return_value=False), \
             mock.patch.object(self.facade, "create_project") as cp:
            v._on_create()
        cp.assert_not_called()

    # ---------- 密钥安全 ----------
    def test_secret_field_is_password_echo(self):
        v = self._make("settings")
        self.assertEqual(v._secret_val.echoMode(), QtWidgets.QLineEdit.Password)  # 掩码
        self.assertEqual(v._secret_val.text(), "")  # 不回显明文

    def test_secret_save_clears_value(self):
        v = self._make("settings")
        v.on_project_changed("p1")
        v._secret_key.setCurrentText("GITHUB_TOKEN")
        v._secret_val.setText("super-secret")
        with mock.patch.object(v, "confirm_dangerous", return_value=True), \
             mock.patch.object(self.facade, "write_env") as we:
            v._on_save_secret()
        we.assert_called_once_with({"GITHUB_TOKEN": "super-secret"})
        self.assertEqual(v._secret_val.text(), "")  # 保存后立即清空，不留存明文

    def test_settings_does_not_use_qsettings_for_secret(self):
        # 只检查实际代码行（排除 docstring/注释），密钥不写 QSettings。
        code_lines = [ln for ln in Path(_ROOT / "desktop" / "aux_views.py").read_text("utf-8").splitlines()
                      if ln.strip() and not ln.strip().startswith("#")]
        body = "\n".join(code_lines)
        body = body.split('"""', 2)[-1]  # 去掉模块 docstring
        self.assertNotIn("QSettings(", body)  # 无 QSettings 实例化写入

    # ---------- 双状态不回退 ----------
    def test_aux_views_no_score_card_merge(self):
        # 辅助视图不构造 ScoreCardModel、不做双状态字段合并（docstring 说明不算）。
        code_lines = [ln for ln in Path(_ROOT / "desktop" / "aux_views.py").read_text("utf-8").splitlines()
                      if ln.strip() and not ln.strip().startswith("#")]
        body = "\n".join(code_lines).split('"""', 2)[-1]
        self.assertNotIn("ScoreCardModel", body)
        self.assertNotIn('["status"]', body)

    # ---------- onboard 独立入口 ----------
    def test_onboard_project_created_signal(self):
        v = self._make("onboard")
        self.assertTrue(hasattr(v, "project_created"))
        fired = []
        v.project_created.connect(lambda: fired.append(1))
        v._f_name.setText("新品牌")
        with mock.patch.object(v, "confirm_dangerous", return_value=True):
            v._on_create()
        self.assertEqual(len(fired), 1)  # 建项目后通知主框架重载

    def test_onboard_in_nav_model_is_standalone(self):
        from desktop import nav_model
        self.assertFalse(nav_model.view_by_id("onboard").in_nav)


if __name__ == "__main__":
    unittest.main()
