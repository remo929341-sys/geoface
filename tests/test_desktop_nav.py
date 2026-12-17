"""阶段4：桌面主框架测试（方案 05 / 06 / 14 阶段4）。

用 offscreen 平台，不依赖真实显示器。验证 16 NAV / 17 视图注册、onboard 独立入口、
分组结构、主题 dark/light 边界、语言 zh/en/ja 边界、QSettings 不存秘密。
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6 import QtCore, QtWidgets
from desktop import nav_model
from desktop.theme import LANGS, THEMES, LangManager, ThemeManager

_QAPP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class NavModelTest(unittest.TestCase):
    def test_counts_exact(self):
        self.assertEqual(nav_model.counts(), (16, 17))

    def test_nav_ids_match_frozen_baseline(self):
        expected = [
            "overview", "engines", "competitors", "questions", "samples",
            "siteaudit", "gaps", "channels", "facts",
            "plan", "workbench", "assets", "verify", "report",
            "settings", "publishing",
        ]
        self.assertEqual(nav_model.nav_view_ids(), expected)

    def test_five_groups_with_expected_sizes(self):
        self.assertEqual(len(nav_model.NAV_GROUPS), 5)
        self.assertEqual([len(g.view_ids) for g in nav_model.NAV_GROUPS], [5, 4, 3, 2, 2])

    def test_onboard_standalone_not_in_nav(self):
        self.assertIn("onboard", nav_model.all_view_ids())
        self.assertNotIn("onboard", nav_model.nav_view_ids())
        self.assertEqual(nav_model.standalone_view_ids(), ["onboard"])
        v = nav_model.view_by_id("onboard")
        self.assertIsNotNone(v)
        self.assertFalse(v.in_nav)

    def test_all_view_ids_unique(self):
        ids = nav_model.all_view_ids()
        self.assertEqual(len(ids), len(set(ids)))


class ThemeLangTest(unittest.TestCase):
    def _settings(self):
        return QtCore.QSettings(QtCore.QSettings.Format.IniFormat,
                                QtCore.QSettings.Scope.UserScope,
                                "geolook-test", "nav")

    def test_theme_toggle_valid_and_invalid(self):
        m = ThemeManager(self._settings())
        self.assertIn(m.current, THEMES)
        self.assertEqual(m.set_theme("light"), "light")
        self.assertEqual(m.current, "light")
        with self.assertRaises(ValueError):
            m.set_theme("ultra")

    def test_lang_toggle_valid_and_invalid(self):
        m = LangManager(self._settings())
        self.assertIn(m.current, LANGS)
        self.assertEqual(m.set_lang("ja"), "ja")
        self.assertEqual(m.current, "ja")
        with self.assertRaises(ValueError):
            m.set_lang("fr")

    def test_lang_falls_back_to_source_on_missing_key(self):
        m = LangManager(self._settings())
        m.set_lang("en")
        self.assertEqual(m.t("总览"), "Overview")
        # 字典未覆盖的中文源文案优雅降级回中文
        self.assertEqual(m.t("某个未收录的文案"), "某个未收录的文案")

    def test_settings_do_not_store_secrets(self):
        s = self._settings()
        ThemeManager(s).set_theme("dark")
        LangManager(s).set_lang("zh")
        keys = []
        for key in s.allKeys():
            keys.append(str(key).lower())
        joined = " ".join(keys)
        for secret in ("api_key", "token", "cookie", "password", "secret"):
            self.assertNotIn(secret, joined)
        s.clear()


class MainWindowTest(unittest.TestCase):
    def setUp(self):
        # 注入无项目的服务，避免测试依赖本机真实工作区
        class EmptySvc:
            def list(self):
                return []
        from desktop.main_window import MainWindow
        self.win = MainWindow(project_service=EmptySvc())

    def tearDown(self):
        self.win.close()

    def test_all_17_views_registered(self):
        self.assertEqual(set(self.win._views.keys()), set(nav_model.all_view_ids()))

    def test_nav_has_16_leaf_items(self):
        leaves = []
        for i in range(self.win._nav.topLevelItemCount()):
            g = self.win._nav.topLevelItem(i)
            for j in range(g.childCount()):
                leaves.append(g.child(j).data(0, QtCore.Qt.ItemDataRole.UserRole))
        self.assertEqual(len(leaves), 16)
        self.assertEqual(set(leaves), set(nav_model.nav_view_ids()))

    def test_navigate_every_view_including_onboard(self):
        for vid in nav_model.all_view_ids():
            self.assertTrue(self.win.navigate(vid), f"无法跳转到 {vid}")
            self.assertEqual(self.win.current_view_id(), vid)

    def test_status_bar_four_sections(self):
        for attr in ("_st_ready", "_st_project", "_st_tasks", "_st_data"):
            self.assertIsNotNone(getattr(self.win, attr))


if __name__ == "__main__":
    unittest.main()
