"""UI-F1 样式表测试：令牌与 ui.html 精确比对 + QSS 命中点齐全 + 无秘密。

关键：令牌真值从冻结的 scripts/ui.html 现场解析，而非照抄 stylesheet.TOKENS，
避免自证。ui.html 的 :root = dark，html[data-theme="light"] = light。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from desktop.stylesheet import (
    DEFAULT_THEME,
    DUAL_STATE_HINTS,
    OBJECT_NAMES,
    TOKENS,
    _qt_color,
    build_qss,
)

ROOT = Path(__file__).resolve().parents[1]
UI_HTML = ROOT / "scripts" / "ui.html"


def _block(css: str, selector: str) -> dict[str, str]:
    """提取 CSS 中某个选择器块内的 --var: value; 对。"""
    start = css.find(selector)
    assert start >= 0, f"ui.html 缺少选择器：{selector}"
    brace = css.find("{", start)
    end = css.find("}", brace)
    body = css[brace + 1 : end]
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body))


@pytest.fixture(scope="module")
def css_tokens():
    css = UI_HTML.read_text(encoding="utf-8")
    dark_raw = _block(css, ":root{")
    light_raw = _block(css, 'html[data-theme="light"]{')
    dark = {k[2:]: v.strip() for k, v in dark_raw.items()}
    light = {k[2:]: v.strip() for k, v in light_raw.items()}
    # light 未覆盖的键继承 :root（r-md/r-lg/font 等）
    merged_light = {**dark, **light}
    return {"dark": dark, "light": merged_light}


class TestTokenFidelity:
    """令牌与 ui.html 逐项一致。"""

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_all_tokens_match_ui_html(self, theme, css_tokens):
        src = css_tokens[theme]
        ours = TOKENS[theme]
        for key, expected in src.items():
            assert key in ours, f"{theme} 缺失令牌：{key}"
            assert ours[key] == expected, (
                f"{theme}.{key} 不一致：ours={ours[key]!r}, ui.html={expected!r}"
            )

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_no_extra_or_missing_keys(self, theme, css_tokens):
        assert set(TOKENS[theme]) == set(css_tokens[theme])

    def test_default_is_dark(self):
        assert DEFAULT_THEME == "dark"

    def test_dark_default_matches_ui_html(self, css_tokens):
        assert TOKENS["dark"]["bg"] == css_tokens["dark"]["bg"]
        assert TOKENS["dark"]["accent"] == css_tokens["dark"]["accent"]


class TestQSSGeneration:
    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_qss_builds(self, theme):
        qss = build_qss(theme)
        assert isinstance(qss, str) and len(qss) > 1000
        assert qss.strip().endswith("}")

    def test_default_qss_is_dark(self):
        assert build_qss() == build_qss("dark")

    def test_unknown_theme_rejected(self):
        with pytest.raises(ValueError):
            build_qss("unknown")

    def test_themes_differ(self):
        assert build_qss("dark") != build_qss("light")

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_all_object_names_covered(self, theme):
        qss = build_qss(theme)
        missing = [name for name in OBJECT_NAMES if f"#{name}" not in qss]
        assert not missing, f"QSS 未命中 objectName：{missing}"

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_dual_state_hints_present(self, theme):
        qss = build_qss(theme)
        for hint in DUAL_STATE_HINTS:
            assert hint in qss, f"双状态样式标记缺失：{hint}"

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_token_colors_applied(self, theme, css_tokens):
        qss = build_qss(theme)
        src = css_tokens[theme]
        # 关键令牌的精确色值必须出现在 QSS 中（经过 rgba→% 转换）
        for key in ("bg", "surface", "side", "text", "accent", "a900", "err", "warn"):
            assert _qt_color(src[key]) in qss, f"QSS 未应用令牌 {theme}.{key}={src[key]}"

    def test_rgba_conversion(self):
        assert _qt_color("rgba(233,233,237,0.16)") == "rgba(233,233,237,16%)"
        assert _qt_color("rgba(30,33,48,.035)") == "rgba(30,33,48,4%)"
        assert _qt_color("#161826") == "#161826"


class TestNoBusinessLeak:
    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_no_secrets_or_user_paths_in_qss(self, theme):
        qss = build_qss(theme).lower()
        for bad in ("api_key", "token=", "password", "c:\\users", "/users/", ".env"):
            assert bad not in qss, f"QSS 含敏感片段：{bad}"

    @pytest.mark.parametrize("theme", ["dark", "light"])
    def test_no_webengine_or_third_party(self, theme):
        qss = build_qss(theme)
        for bad in ("WebEngine", "qtwebengine", "matplotlib", "echarts"):
            assert bad not in qss
