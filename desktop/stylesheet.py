"""桌面 UI 全局样式表生成器（UI-F1，对齐 ui.html 视觉母版）。

令牌逐键精确镜像 scripts/ui.html 的两个令牌块（按注释锚点定位，不依赖行号）：
- :root 为 dark，html[data-theme="light"] 为 light 覆盖；
- light 未覆盖的键继承 :root，故两套字典键集合完全相同（现场解析校验）。
- 当前设计系统：iOS 风格，单一强调色 Apple Blue；默认亮色。

职责边界（UI 最终实施方案）：
- 只生成 QSS 字符串，不改任何业务源码、不建第二套 Repository、不碰双状态逻辑；
- 所有控件按真实仓库已有的 29 个 objectName 精准命中（见 OBJECT_NAMES）；
- Qt QSS 不支持的 CSS 特性做等价降级：CSS 变量→字面值（_resolve 解 var 别名）、
  :has()→状态选择器、伪元素左侧竖条→border-left、表头分隔渐变→qlineargradient；
- DEFAULT_THEME=dark 仅表示 QSS 生成函数的缺省入参，与 ui.html 首屏默认亮色
  是两个独立关注点（Web 端默认亮色；桌面端未指定主题时仍显式走 dark 参数）。
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 视觉令牌：与 ui.html 第 36—103 行逐项一致（原始 CSS 值，供测试精确比对）
# ---------------------------------------------------------------------------

TOKENS: dict[str, dict[str, str]] = {
    "dark": {
        "ios-gray6": '#1c1c1e',
        "ios-gray5": '#2c2c2e',
        "ios-gray4": '#3a3a3c',
        "ios-gray3": '#48484a',
        "ios-gray2": '#636366',
        "ios-separator": 'rgba(84,84,88,.65)',
        "ios-separator-thin": 'rgba(84,84,88,.35)',
        "bg": '#000000',
        "surface": '#1c1c1e',
        "side": '#1c1c1e',
        "deep": '#2c2c2e',
        "text": '#ffffff',
        "t400": 'rgba(235,235,245,.85)',
        "t500": 'rgba(235,235,245,.60)',
        "t600": 'rgba(235,235,245,.42)',
        "t700": 'rgba(235,235,245,.30)',
        "accent": '#0a84ff',
        "accent-deep": '#0074e8',
        "a100": '#e5f2ff',
        "a300": '#7cc0ff',
        "a400": '#409cff',
        "a700": '#0a84ff',
        "a800": 'rgba(10,132,255,.18)',
        "a900": 'rgba(10,132,255,.14)',
        "n800": 'var(--ios-gray4)',
        "n900": 'var(--ios-gray5)',
        "positive": '#30d158',
        "positive-ink": '#30d158',
        "negative": '#ff453a',
        "negative-ink": '#ff453a',
        "warn": '#ff9f0a',
        "warn-ink": '#ff9f0a',
        "info": '#0a84ff',
        "info-ink": '#0a84ff',
        "positive-wash": 'rgba(52,199,89,.16)',
        "warn-wash": 'rgba(255,159,10,.16)',
        "err": '#ff453a',
        "on-accent": '#ffffff',
        "on-positive": '#ffffff',
        "on-negative": '#ffffff',
        "on-info": '#ffffff',
        "glass-bg": 'rgba(28,28,30,.72)',
        "glass-bg-strong": 'rgba(28,28,30,.82)',
        "glass-border": 'rgba(255,255,255,.10)',
        "glass-blur": 'saturate(180%) blur(20px)',
        "divider": 'var(--ios-separator)',
        "line": 'var(--ios-separator-thin)',
        "grid-line": 'rgba(84,84,88,.45)',
        "r-sm": '8px',
        "r-md": '10px',
        "r-lg": '16px',
        "r-xl": '20px',
        "r-pill": '999px',
        "sh-sm": '0 1px 2px rgba(0,0,0,.28)',
        "sh-md": '0 8px 24px rgba(0,0,0,.40)',
        "sh-focus": '0 0 0 2px rgba(10,132,255,.55)',
        "hover-wash": 'rgba(235,235,245,.06)',
        "hover-strong": 'rgba(235,235,245,.11)',
        "accent-wash": 'rgba(10,132,255,.14)',
        "accent-wash-2": 'rgba(10,132,255,.10)',
        "accent-sel": 'rgba(10,132,255,.32)',
        "tab-cnt-bg": 'rgba(120,120,128,.24)',
        "tab-on-cnt": 'rgba(255,255,255,.22)',
        "field-label": 'rgba(235,235,245,.60)',
        "input-hover": 'rgba(235,235,245,.28)',
        "row-hover": 'rgba(235,235,245,.04)',
        "nav-hover": 'rgba(235,235,245,.06)',
        "side-inner": 'rgba(255,255,255,.08)',
        "mask": 'rgba(0,0,0,.50)',
        "fg-on-dark": '#ffffff',
        "fg-on-dark-2": 'rgba(235,235,245,.92)',
        "fg-excerpt": 'rgba(235,235,245,.75)',
        "chart-accent": '#0a84ff',
        "chart-muted": '#636366',
        "scroll-thumb": '#48484a',
        "sp-1": '4px',
        "sp-2": '8px',
        "sp-3": '12px',
        "sp-4": '16px',
        "sp-5": '20px',
        "sp-6": '24px',
        "sp-8": '32px',
        "sp-10": '40px',
        "sp-12": '48px',
        "fs-display": '34px',
        "fs-h1": '28px',
        "fs-h2": '22px',
        "fs-h3": '17px',
        "fs-body": '15px',
        "fs-body-sm": '14px',
        "fs-cap": '13px',
        "fs-micro": '11px',
        "font": '-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif',
        "font-mono": '"SF Mono",ui-monospace,SFMono-Regular,Menlo,monospace',
        "num": 'tabular-nums lining-nums',
    },
    "light": {
        "ios-gray6": '#f2f2f7',
        "ios-gray5": '#e5e5ea',
        "ios-gray4": '#d1d1d6',
        "ios-gray3": '#c7c7cc',
        "ios-gray2": '#aeaeb2',
        "ios-separator": 'rgba(60,60,67,.29)',
        "ios-separator-thin": 'rgba(60,60,67,.13)',
        "bg": '#f2f2f7',
        "surface": '#ffffff',
        "side": '#f2f2f7',
        "deep": '#f2f2f7',
        "text": '#000000',
        "t400": 'rgba(60,60,67,.80)',
        "t500": 'rgba(60,60,67,.60)',
        "t600": 'rgba(60,60,67,.45)',
        "t700": 'rgba(60,60,67,.30)',
        "accent": '#007aff',
        "accent-deep": '#0062cc',
        "a100": '#0040a0',
        "a300": '#0056c4',
        "a400": '#007aff',
        "a700": '#007aff',
        "a800": 'rgba(0,122,255,.10)',
        "a900": 'rgba(0,122,255,.08)',
        "n800": 'var(--ios-gray4)',
        "n900": 'var(--ios-gray5)',
        "positive": '#34c759',
        "positive-ink": '#248a3d',
        "negative": '#ff3b30',
        "negative-ink": '#c6271d',
        "warn": '#ff9500',
        "warn-ink": '#a55400',
        "info": '#007aff',
        "info-ink": '#0056c4',
        "positive-wash": 'rgba(52,199,89,.16)',
        "warn-wash": 'rgba(255,159,10,.16)',
        "err": '#ff3b30',
        "on-accent": '#ffffff',
        "on-positive": '#ffffff',
        "on-negative": '#ffffff',
        "on-info": '#ffffff',
        "glass-bg": 'rgba(255,255,255,.72)',
        "glass-bg-strong": 'rgba(255,255,255,.82)',
        "glass-border": 'rgba(255,255,255,.60)',
        "glass-blur": 'saturate(180%) blur(20px)',
        "divider": 'var(--ios-separator)',
        "line": 'var(--ios-separator-thin)',
        "grid-line": 'rgba(60,60,67,.16)',
        "r-sm": '8px',
        "r-md": '10px',
        "r-lg": '16px',
        "r-xl": '20px',
        "r-pill": '999px',
        "sh-sm": '0 1px 3px rgba(0,0,0,.08)',
        "sh-md": '0 8px 24px rgba(0,0,0,.14)',
        "sh-focus": '0 0 0 2px rgba(0,122,255,.35)',
        "hover-wash": 'rgba(0,0,0,.045)',
        "hover-strong": 'rgba(0,0,0,.075)',
        "accent-wash": 'rgba(0,122,255,.10)',
        "accent-wash-2": 'rgba(0,122,255,.07)',
        "accent-sel": 'rgba(0,122,255,.20)',
        "tab-cnt-bg": 'rgba(120,120,128,.16)',
        "tab-on-cnt": 'rgba(60,60,67,.10)',
        "field-label": 'rgba(60,60,67,.60)',
        "input-hover": 'rgba(0,0,0,.25)',
        "row-hover": 'rgba(0,0,0,.03)',
        "nav-hover": 'rgba(0,0,0,.04)',
        "side-inner": 'rgba(0,0,0,.06)',
        "mask": 'rgba(0,0,0,.32)',
        "fg-on-dark": '#ffffff',
        "fg-on-dark-2": 'rgba(255,255,255,.92)',
        "fg-excerpt": 'rgba(60,60,67,.75)',
        "chart-accent": '#007aff',
        "chart-muted": '#aeaeb2',
        "scroll-thumb": '#c7c7cc',
        "sp-1": '4px',
        "sp-2": '8px',
        "sp-3": '12px',
        "sp-4": '16px',
        "sp-5": '20px',
        "sp-6": '24px',
        "sp-8": '32px',
        "sp-10": '40px',
        "sp-12": '48px',
        "fs-display": '34px',
        "fs-h1": '28px',
        "fs-h2": '22px',
        "fs-h3": '17px',
        "fs-body": '15px',
        "fs-body-sm": '14px',
        "fs-cap": '13px',
        "fs-micro": '11px',
        "font": '-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif',
        "font-mono": '"SF Mono",ui-monospace,SFMono-Regular,Menlo,monospace',
        "num": 'tabular-nums lining-nums',
    },
}
DEFAULT_THEME = "dark"

# 真实仓库 desktop/*.py 中已存在的 objectName（QSS 命中点）。
# 本模块不要求这些控件改代码，仅按 objectName 命中。
OBJECT_NAMES: tuple[str, ...] = (
    "navTree", "projectCombo", "viewStack", "viewTitle", "viewBadge", "viewContext",
    "viewState", "btnOnboard", "dataTable", "planTable", "jobTable", "reportTable",
    "overviewCards", "scoreCard", "reportScoreCard", "factsText", "jobLog",
    "reportPreview", "auditSummary", "sampleFull", "btnAssetSave", "btnSaveConfig",
    "btnSaveSecret", "btnSubmitReview", "btnPublishOne", "btnOnboardCheck",
    "btnOnboardCreate", "publishPath", "secretValue", "assetEditor",
)

# 双状态中性披露的样式标记（不新增业务状态，只提供呈现样式）。
DUAL_STATE_HINTS: tuple[str, ...] = ("v1-flag-partial", "v1-flag-error", "v1-dual")

_CSS_RGBA_RE = re.compile(
    r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([0-9.]+)\s*\)"
)
_VAR_RE = re.compile(r"^var\(\s*--([\w-]+)\s*\)$")
_MAX_VAR_DEPTH = 8  # 防循环引用，超出则原样返回


def _resolve(value: str, tokens: dict[str, str], depth: int = 0) -> str:
    """把 CSS var(--x) 递归解引用为字面色值（Qt QSS 不支持 CSS 变量）。

    ui.html 的 --divider/--line/--n800/--n900 是 var(--ios-*) 别名，
    直接写进 QSS 会变成无效声明；此处按当前主题令牌表解到字面值。
    """
    v = value.strip()
    for _ in range(_MAX_VAR_DEPTH):
        m = _VAR_RE.match(v)
        if not m:
            return v
        key = m.group(1)
        if key not in tokens:
            return v
        v = tokens[key].strip()
    return v


def _qt_color(value: str) -> str:
    """把 CSS rgba(r,g,b,0.x) 转为 Qt QSS 可识别的 rgba(r,g,b,N%)。"""
    m = _CSS_RGBA_RE.fullmatch(value)
    if not m:
        return value
    r, g, b, a = m.groups()
    pct = int(round(float(a) * 100))
    return f"rgba({r},{g},{b},{pct}%)"


def _font_family(css_font: str) -> str:
    """QSS 的 font-family 取 CSS 字体栈中的第一个中文字体，保证 Windows 中文可见。"""
    # Inter 在多数 Windows 机器缺失；微软雅黑为方案指定的兜底字体。
    if "Microsoft YaHei" in css_font:
        return '"Microsoft YaHei"'
    if "PingFang SC" in css_font:
        return '"PingFang SC"'
    return css_font.split(",", 1)[0]


def build_qss(theme_name: str = DEFAULT_THEME) -> str:
    """返回指定主题的全局 QSS 字符串。

    theme_name 只接受 "dark" / "light"；未知值抛 ValueError（避免静默回退到错误配色）。
    """
    if theme_name not in TOKENS:
        raise ValueError(f"未知主题：{theme_name}")
    t = TOKENS[theme_name]
    # 先解 var(--x) 别名再转 Qt 色值；非 var 令牌（含测试比对的
    # bg/surface/side/text/accent/a900/err/warn）解引用后值不变。
    c = lambda key: _qt_color(_resolve(t[key], t))  # noqa: E731
    font = _font_family(t["font"])
    rm = t["r-md"]
    rl = t["r-lg"]

    parts: list[str] = []

    # 1) 全局基础：QPalette 提供语义色，QSS 负责背景/字体/控件外观。
    parts.append(f"""
/* GeoLook Nocturne · {theme_name} · 令牌与 ui.html 逐项对齐（UI-F1） */
QWidget, QMainWindow {{
    background: {c('bg')};
    color: {c('text')};
    font-family: {font};
    font-size: {t['fs-body-sm']};
}}
QToolTip {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    padding: 4px 8px;
}}
""")

    # 2) 左侧导航：分组头小字 + 子项 hover/选中 + 2px 强调竖条（伪元素降级）。
    parts.append(f"""
/* 左侧导航（对应 ui.html #side / .navgrp / .navit） */
QTreeWidget#navTree {{
    background: {c('side')};
    border: 0;
    border-right: 1px solid {c('side-inner')};
    padding: {t['sp-3']} {t['sp-2']};
    outline: 0;
}}
QTreeWidget#navTree::item {{
    background: transparent;
    color: {c('t400')};
    padding: {t['sp-2']};
    border-radius: {t['r-sm']};
    border-left: 2px solid transparent;
}}
QTreeWidget#navTree::item:hover {{
    background: {c('nav-hover')};
    color: {c('text')};
}}
QTreeWidget#navTree::item:selected {{
    background: {c('a900')};
    color: {c('text')};
    border-left: 2px solid {c('accent')};
}}
QTreeWidget#navTree::branch {{
    background: transparent;
}}
QTreeWidget#navTree[navGroup="true"]::item {{
    color: {c('t600')};
    font-size: {t['fs-micro']};
}}
""")

    # 3) 顶部工具按钮 / 普通按钮（对应 ui.html .btn / .btn-primary / .btn-ghost）。
    parts.append(f"""
/* 按钮（对应 ui.html .btn 系列） */
QToolButton, QPushButton {{
    background: transparent;
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    padding: {t['sp-2']} {t['sp-3']};
}}
QToolButton:hover, QPushButton:hover {{
    background: {c('hover-wash')};
}}
QToolButton:pressed, QPushButton:pressed {{
    background: {c('hover-strong')};
}}
QPushButton:disabled, QToolButton:disabled {{
    color: {c('t700')};
    border-color: {c('line')};
}}
QPushButton[primary="true"] {{
    color: {c('accent')};
    border-color: {c('accent')};
}}
QPushButton[primary="true"]:hover {{
    background: {c('accent-wash')};
}}
QToolButton#btnOnboard {{
    color: {c('accent')};
    border-color: {c('accent')};
}}
/* 危险操作：只做视觉区分，二次确认仍由业务层负责 */
QPushButton#btnPublishOne {{
    color: {c('err')};
    border-color: {c('err')};
}}
""")

    # 4) 输入类控件（对应 ui.html .input / textarea.input）。
    parts.append(f"""
/* 输入类控件（对应 ui.html .input） */
QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    padding: {t['sp-2']} {t['sp-3']};
    selection-background-color: {c('accent-sel')};
}}
QComboBox:hover, QLineEdit:hover, QPlainTextEdit:hover {{
    border-color: {c('input-hover')};
}}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus {{
    border-color: {c('accent')};
}}
QComboBox QAbstractItemView {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    selection-background-color: {c('accent-wash')};
}}
QComboBox#projectCombo {{
    min-height: 30px;
}}
QLineEdit#secretValue {{
    color: {c('text')};
}}
""")

    # 5) 视图文本与状态卡（对应 ui.html .kicker / .tag / .v1-state / .v1-dual）。
    parts.append(f"""
/* 视图标题与状态（对应 ui.html h2 / .tag / .v1-state） */
QLabel#viewTitle {{
    color: {c('text')};
    font-size: {t['fs-h1']};
    font-weight: 500;
}}
QLabel#viewBadge {{
    color: {c('accent')};
    background: {c('a900')};
    border-radius: {t['r-pill']};
    padding: {t['sp-1']} {t['sp-3']};
    font-size: {t['fs-micro']};
}}
QLabel#viewContext {{
    color: {c('t500')};
    font-size: {t['fs-cap']};
}}
QWidget#viewState, QLabel#viewState {{
    background: {c('surface')};
    color: {c('t500')};
    border: 1px dashed {c('line')};
    border-radius: {rm};
    padding: {t['sp-4']};
    font-size: {t['fs-body-sm']};
}}
/* 双状态中性披露：部分/错误只改呈现色，不改 status 语义 */
QWidget[v1-flag-partial="true"] {{ color: {c('warn')}; }}
QWidget[v1-flag-error="true"] {{ color: {c('err')}; }}
QWidget[v1-dual="true"] {{ background: {c('surface')}; border-radius: {rm}; }}
""")

    # 6) 数据卡片（对应 ui.html .card / .kpis，承载既有五态呈现）。
    parts.append(f"""
/* 数据卡片（对应 ui.html .card / .kpis） */
QLabel#overviewCards, QLabel#scoreCard, QLabel#reportScoreCard {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    padding: {t['sp-4']};
}}
""")

    # 7) 表格（对应 ui.html .table：小写灰色表头 + 细横线 + 行 hover）。
    parts.append(f"""
/* 表格（对应 ui.html .table） */
QTableView {{
    background: {c('surface')};
    alternate-background-color: {c('deep')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    gridline-color: {c('line')};
    selection-background-color: {c('accent-wash')};
    selection-color: {c('text')};
}}
QTableView::item:hover {{
    background: {c('row-hover')};
}}
QHeaderView::section {{
    background: {c('surface')};
    color: {c('t600')};
    border: 0;
    border-bottom: 1px solid {c('divider')};
    padding: {t['sp-2']};
    font-size: {t['fs-micro']};
}}
QTableView#dataTable, QTableView#planTable,
QTableView#jobTable, QTableView#reportTable {{
    border-radius: {rm};
}}
""")

    # 8) 文本预览/日志与路径显示。
    parts.append(f"""
/* 文本预览与日志（对应 ui.html pre.log / .input） */
QPlainTextEdit#factsText, QPlainTextEdit#jobLog,
QPlainTextEdit#reportPreview, QLabel#auditSummary,
QLabel#sampleFull, QLineEdit#publishPath, QWidget#assetEditor {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('divider')};
    border-radius: {rm};
    padding: 8px;
}}
""")

    # 9) 其余业务按钮按既有 objectName 命中，仅统一外观，不改行为。
    parts.append(f"""
/* 业务按钮（只统一外观，动作仍走既有 Handler） */
QPushButton#btnAssetSave, QPushButton#btnSaveConfig,
QPushButton#btnSaveSecret, QPushButton#btnSubmitReview,
QPushButton#btnOnboardCheck, QPushButton#btnOnboardCreate {{
    background: {c('surface')};
    color: {c('accent')};
    border: 1px solid {c('accent')};
    border-radius: {rm};
}}
QPushButton#btnAssetSave:hover, QPushButton#btnSaveConfig:hover,
QPushButton#btnSaveSecret:hover, QPushButton#btnSubmitReview:hover,
QPushButton#btnOnboardCheck:hover, QPushButton#btnOnboardCreate:hover {{
    background: {c('accent-wash')};
}}
""")

    # 10) 状态栏与滚动条（对应 ui.html --scroll-thumb）。
    parts.append(f"""
/* 状态栏与滚动条 */
QStatusBar {{
    background: {c('side')};
    border-top: 1px solid {c('divider')};
    color: {c('t500')};
    font-size: {t['fs-cap']};
}}
QStatusBar QLabel {{ color: {c('t500')}; }}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {c('scroll-thumb')};
    border-radius: {t['r-md']};
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {c('scroll-thumb')};
    border-radius: {t['r-md']};
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QStackedWidget#viewStack {{ background: {c('bg')}; }}
/* 弹窗：保留系统原生标题栏，仅统一内容区 */
QDialog {{
    background: {c('surface')};
    border-radius: {rl};
}}
""")

    return "\n".join(parts).strip() + "\n"
