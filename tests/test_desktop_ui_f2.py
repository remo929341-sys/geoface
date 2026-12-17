"""UI-F2 契约测试（方案第五节清单：theme.py 令牌对齐 + main_window.py 三处）。

验证点（一次列全）：
1. theme._PALETTES 11 键与 stylesheet.TOKENS 映射值逐项精确一致（ok 无令牌故豁免）；
2. ThemeManager.token(key) 与 stylesheet.TOKENS 同源、未知键报错；
3. set_theme/set_lang/palette/color 接口与 dark 默认不变（既有行为零回归）；
4. 主窗口构造即注入 QSS，切主题 QSS 随之变化；
5. 3 颗原空壳按钮（任务/设置/帮助）已有真实动作：导航跳转 + 本地关于框；
6. 导航分组头不可选但仍启用可展开、子项仍可选可导航（16 NAV 结构不变）；
7. 双状态/三语/17 视图/危险按钮 objectName 不被本次改动破坏。

全测试用 offscreen 平台 + 注入空项目服务，不碰真实用户数据与业务源码。
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6 import QtCore, QtGui, QtWidgets

from desktop import nav_model
from desktop.theme import THEMES, ThemeManager, _PALETTES, _PALETTE_TOKEN_MAP
from desktop.stylesheet import TOKENS

_QAPP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _settings(tag="f2"):
    s = QtCore.QSettings(QtCore.QSettings.Format.IniFormat,
                         QtCore.QSettings.Scope.UserScope,
                         "geolook-test", tag)
    s.clear()  # 隔离上一轮 run 残留的偏好，保证默认 dark 断言稳定
    return s


def _make_win():
    from desktop.main_window import MainWindow

    class EmptySvc:
        def list(self):
            return []

    return MainWindow(project_service=EmptySvc())


class PaletteAlignmentTest(unittest.TestCase):
    """清单①：_PALETTES 精确对齐 Nocturne；token() 与 TOKENS 同源。"""

    def test_palette_keys_map_exactly_to_tokens(self):
        for theme in THEMES:
            for pkey, tkey in _PALETTE_TOKEN_MAP.items():
                self.assertEqual(
                    _PALETTES[theme][pkey], TOKENS[theme][tkey],
                    f"{theme}.{pkey} 应精确等于 TOKENS.{tkey}",
                )

    def test_ok_has_no_ui_token_and_is_kept(self):
        # ui.html 与方案令牌表均无成功色令牌，ok 按"未提及即不改"保留原值。
        for theme in THEMES:
            self.assertIn("ok", _PALETTES[theme])
            self.assertNotIn("ok", TOKENS[theme])

    def test_token_same_source_and_strict_unknown(self):
        t = ThemeManager(_settings("token"))
        for theme in THEMES:
            t.set_theme(theme)
            for key in ("surface", "side", "t400", "t500", "t600", "a900",
                        "n800", "line", "divider", "nav-hover", "row-hover",
                        "accent-wash", "err", "warn", "font"):
                self.assertEqual(t.token(key), TOKENS[theme][key])
        t.set_theme("dark")
        with self.assertRaises(KeyError):
            t.token("__unknown__")

    def test_palette_and_color_interface_intact(self):
        t = ThemeManager(_settings("iface"))
        self.assertEqual(t.current, "dark")  # 默认 dark 不变
        p = t.palette()
        self.assertIsInstance(p, QtGui.QPalette)
        self.assertEqual(p.color(QtGui.QPalette.Highlight).name().lower(),
                         _PALETTES["dark"]["accent"])
        self.assertEqual(t.set_theme("light"), "light")
        self.assertEqual(t.color("base"), _PALETTES["light"]["base"])
        with self.assertRaises(ValueError):
            t.set_theme("ultra")


class WindowUiF2Test(unittest.TestCase):
    """清单②③④：QSS 注入、按钮动作、分组头 flags。"""

    def setUp(self):
        self.win = _make_win()

    def tearDown(self):
        _QAPP.setStyleSheet("")  # 避免跨测试样式残留
        self.win.close()

    def test_qss_injected_on_construct_and_follows_theme(self):
        css_dark = str(_QAPP.styleSheet())
        self.assertIn("Nocturne", css_dark)
        self.assertIn("navTree", css_dark)
        self.win._toggle_theme()  # dark -> light
        css_light = str(_QAPP.styleSheet())
        self.assertIn("Nocturne", css_light)
        self.assertNotEqual(css_dark, css_light, "切主题后 QSS 应变化")
        self.win._toggle_theme()  # 回到 dark

    def test_task_and_settings_buttons_navigate(self):
        self.win._btn_tasks.click()
        self.assertEqual(self.win.current_view_id(), "workbench")
        self.win._btn_settings.click()
        self.assertEqual(self.win.current_view_id(), "settings")

    def test_help_button_shows_local_dialog_no_network(self):
        """关于框只走 QMessageBox.information，不联网、不写数据。"""
        calls = []
        orig = QtWidgets.QMessageBox.information

        def fake_information(parent, title, text, *a, **kw):
            calls.append((title, text))
            return QtWidgets.QMessageBox.StandardButton.Ok

        QtWidgets.QMessageBox.information = fake_information
        try:
            self.win._btn_help.click()
        finally:
            QtWidgets.QMessageBox.information = orig
        self.assertEqual(len(calls), 1)
        title, text = calls[0]
        self.assertEqual(title, self.win._lang.t("帮助"))
        self.assertIn("GeoLook Desktop 1.2.2", text)
        # 只含入口说明，不含任何网络动作/密钥字样
        self.assertNotIn("http", text)
        self.assertNotIn("api", text.lower())

    def test_nav_group_header_not_selectable_but_enabled_and_expandable(self):
        for i in range(self.win._nav.topLevelItemCount()):
            group = self.win._nav.topLevelItem(i)
            self.assertFalse(group.flags() & QtCore.Qt.ItemFlag.ItemIsSelectable)
            self.assertTrue(group.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.assertGreater(group.childCount(), 0)
            # 子项仍可选、可导航
            for j in range(group.childCount()):
                child = group.child(j)
                self.assertTrue(child.flags() & QtCore.Qt.ItemFlag.ItemIsSelectable)
                vid = child.data(0, QtCore.Qt.ItemDataRole.UserRole)
                self.assertTrue(self.win.navigate(vid))
                self.assertEqual(self.win.current_view_id(), vid)


class FrozenInvariantsTest(unittest.TestCase):
    """清单冻结项：本次 UI 改动不得触碰 NAV/VIEWS/三语/双状态/危险按钮。"""

    def setUp(self):
        self.win = _make_win()

    def tearDown(self):
        _QAPP.setStyleSheet("")
        self.win.close()

    def test_counts_and_ids_unchanged(self):
        self.assertEqual(nav_model.counts(), (16, 17))
        self.assertEqual(set(self.win._views), set(nav_model.all_view_ids()))

    def test_trilingual_switch_still_works(self):
        for code in ("en", "ja", "zh"):
            self.win._lang.set_lang(code)
            self.win._retranslate()
            self.assertEqual(self.win._btn_help.text(), self.win._lang.t("帮助"))

    def test_dual_state_and_danger_button_objectnames_intact(self):
        from desktop.stylesheet import DUAL_STATE_HINTS, OBJECT_NAMES
        self.assertEqual(DUAL_STATE_HINTS, ("v1-flag-partial", "v1-flag-error", "v1-dual"))
        self.assertIn("btnPublishOne", OBJECT_NAMES)
        self.assertIn("dataTable", OBJECT_NAMES)


if __name__ == "__main__":
    unittest.main()
