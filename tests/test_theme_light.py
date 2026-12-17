"""亮/暗双主题 —— 静态契约测试（方案外新增功能）。

约束：
- 默认跟随系统偏好：:root 承载暗色基准（iOS 设计系统），亮色为首选回退；
- html[data-theme="light"] 覆盖全部语义色，不留硬编码颜色残留；
- 主题偏好 localStorage 键固定，首次跟随系统 prefers-color-scheme；
- 切换入口在设置页，不新增 NAV/VIEWS；
- 不改计算/评分/数据/API，只改展示层 ui.html。
"""
import re
import unittest
from pathlib import Path

UI = Path(__file__).parent.parent / "scripts" / "ui.html"


class ThemeTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def _root_block(self):
        m = re.search(r":root\{([\s\S]*?)\n\}", self.html)
        self.assertIsNotNone(m, ":root 令牌块缺失")
        return m.group(1)

    def _light_block(self):
        m = re.search(r'html\[data-theme="light"\]\{([\s\S]*?)\n\}', self.html)
        self.assertIsNotNone(m, "亮色令牌块缺失")
        return m.group(1)

    def test_dark_root_keeps_original_values(self):
        """暗色基准锁定 iOS 设计系统令牌，防止令牌块被意外回改。"""
        root = self._root_block()
        baseline = {
            "--bg": "#000000", "--surface": "#1c1c1e", "--side": "#1c1c1e",
            "--text": "#ffffff", "--accent": "#0a84ff", "--a900": "rgba(10,132,255,.14)",
            "--n800": "var(--ios-gray4)", "--divider": "var(--ios-separator)",
        }
        for k, v in baseline.items():
            m = re.search(re.escape(k) + r"\s*:\s*([^;]+);", root)
            self.assertIsNotNone(m, f"暗色令牌 {k} 缺失")
            self.assertEqual(m.group(1).strip(), v, f"暗色令牌 {k} 被改动")

    def test_light_overrides_core_tokens(self):
        light = self._light_block()
        self.assertIn("color-scheme:light", light)
        for k in ("--bg", "--surface", "--side", "--deep", "--text", "--accent",
                  "--divider", "--line", "--sh-sm", "--sh-md"):
            self.assertRegex(light, re.escape(k) + r"\s*:", f"亮色未覆盖 {k}")

    def test_light_overrides_all_semantic_colors(self):
        """暗色引入的语义变量，亮色必须逐一覆盖，否则亮模式会残留暗色硬编码观感。"""
        root_keys = set(re.findall(r"(--[\w-]+)\s*:", self._root_block()))
        light_keys = set(re.findall(r"(--[\w-]+)\s*:", self._light_block()))
        # 语义色：暗色块有、但非几何/字体的那些
        semantic = {k for k in root_keys if k.startswith(
            ("--on-", "--hover", "--accent-wash", "--accent-sel", "--tab-",
             "--field-", "--input-", "--row-", "--nav-", "--side-inner",
             "--mask", "--err", "--warn", "--fg-", "--grid-", "--chart-", "--scroll-"))}
        missing = semantic - light_keys
        self.assertFalse(missing, f"亮色未覆盖语义变量: {sorted(missing)}")

    def test_no_hardcoded_colors_outside_token_and_print_blocks(self):
        """除令牌定义与独立打印样式外，不得残留颜色字面量。"""
        s = self.html
        # 去掉令牌块（按 iOS 设计系统注释锚点定位，不依赖行号）
        s = re.sub(r"/\* iOS 设计系统令牌[\s\S]*?\n\}\nhtml\[data-theme=\"light\"\]\{[\s\S]*?\n\}", "", s)
        # 去掉独立打印样式与其内联灰字（本身是白底黑字，不适用于主题）
        s = re.sub(r"<style>body\{font:15px/1\.7 Inter[\s\S]*?</style>", "", s)
        s = re.sub(r'<div class="big">\$\{h\.score[\s\S]*?</div>', "", s)
        leftovers = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", s)
        self.assertFalse(leftovers, f"仍有硬编码颜色: {leftovers[:8]}")

    def test_print_style_intact(self):
        """打印报告是独立白底黑字，不应被主题化。"""
        self.assertIn("body{font:15px/1.7 Inter,system-ui,sans-serif;max-width:720px", self.html)
        self.assertIn("color:#111", self.html)


class ThemeSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")

    def test_theme_storage_key(self):
        self.assertIn("geolook.theme", self.html)

    def test_follows_system_preference(self):
        # 默认亮色：仅在系统偏好暗色时切暗，否则保持 light
        self.assertIn("prefers-color-scheme: dark", self.html)

    def test_set_and_get_theme_functions(self):
        self.assertRegex(self.html, r"function\s+getTheme\s*\(")
        self.assertRegex(self.html, r"function\s+setTheme\s*\(")

    def test_theme_applied_before_first_paint(self):
        """初始化脚本须在 <style> 之前，避免首屏闪烁。"""
        head = self.html[:self.html.find("<style>")]
        self.assertIn("data-theme", head, "首屏主题初始化脚本未置于 style 之前")

    def test_switch_in_settings_not_nav(self):
        self.assertIn('id="themeSeg"', self.html)
        self.assertIn('data-theme-opt="dark"', self.html)
        self.assertIn('data-theme-opt="light"', self.html)
        # 主题开关不进入 NAV
        nav = re.search(r"const NAV=\[[\s\S]*?\n\];", self.html).group(0)
        self.assertNotIn("themeSeg", nav)

    def test_no_business_logic_touched(self):
        """主题改动不得影响核心页数与评分双状态。"""
        views = re.findall(r"(\w+):v[A-Z]", re.search(r"const VIEWS=\{[\s\S]*?\};", self.html).group(0))
        self.assertEqual(len(views), 17)
        self.assertIn("input_completeness_status", self.html)


if __name__ == "__main__":
    unittest.main()
