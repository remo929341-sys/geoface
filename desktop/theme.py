"""主题（dark/light）与语言（zh/en/ja）偏好管理（方案 04.4 / 05 / 06）。

对齐 scripts/ui.html 既有语义：
- 主题：dark 为默认，可跟随系统；只操作 QPalette/色值 + QSettings 偏好键，不写业务数据。
- 语言：中文为源文案，en/ja 用字典整句映射，未覆盖优雅降级回中文；项目数据语言不在此处理。
QSettings 只存非秘密偏好（窗口/主题/语言/最近项目），绝不存 API Key/Token/Cookie。
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui

# 扩展语义色与 stylesheet.py 同源（后者令牌逐项移植自 ui.html）。
# stylesheet 只依赖 re，不反向导入 theme，无循环依赖。
from desktop.stylesheet import TOKENS as _UI_TOKENS

ORG = "GeoLook"
APP = "Desktop"

THEMES = ("dark", "light")
LANGS = ("zh", "en", "ja")

# QPalette 语义键 -> stylesheet/ui.html 令牌键；ok 无对应令牌，不参与漂移校验。
_PALETTE_TOKEN_MAP = {
    "window": "bg", "window_text": "text", "base": "surface", "alt": "deep",
    "text": "text", "muted": "t500", "accent": "accent",
    "accent_text": "on-accent", "border": "grid-line",
    "warn": "warn", "err": "err",
}

# 语义色直接从 stylesheet.TOKENS 生成（UI-F2 同源约束），消除第二套硬编码：
# 令牌随 ui.html 设计系统演进时，QPalette 自动跟随，杜绝手工同步漂移。
# ok（成功色）不单设令牌（保持 TOKENS 无 ok 键的契约），但取值复用 iOS
# positive 令牌，随设计系统同步为 Apple 语义绿，不再保留旧硬编码绿。
_OK = {theme: _UI_TOKENS[theme]["positive"] for theme in THEMES}
_PALETTES = {
    theme: {
        **{pkey: _UI_TOKENS[theme][tkey] for pkey, tkey in _PALETTE_TOKEN_MAP.items()},
        "ok": _OK[theme],
    }
    for theme in THEMES
}

# 框架级文案 + 16 NAV 标签。中文为源，en/ja 未覆盖项回中文。
_TEXT = {
    "en": {
        "总览": "Overview", "引擎表现": "Engines", "竞品对比": "Competitors",
        "问题库": "Questions", "样本库": "Samples", "站点体检": "Site Audit",
        "差距诊断": "Gaps", "阵地地图": "Channels", "品牌事实库": "Facts",
        "行动计划": "Plan", "内容工作台": "Workbench", "部署资产": "Assets",
        "效果验收": "Verify", "报告与交付": "Report", "设置": "Settings",
        "发布渠道": "Publishing", "新用户接入": "Onboarding",
        "现状 · 我在 AI 里什么样": "STATUS · HOW AI SEES ME",
        "诊断 · 为什么是这样": "DIAGNOSIS · WHY",
        "提升 · 该做什么": "IMPROVE · WHAT TO DO",
        "成效 · 做了有没有用": "RESULTS · DID IT WORK",
        "账号": "ACCOUNT",
        "就绪": "Ready", "当前项目": "Project", "后台任务": "Tasks",
        "数据目录": "Data dir", "项目": "Project", "任务": "Tasks",
        "帮助": "Help", "语言": "Language", "主题": "Theme",
        "待迁移": "Pending migration", "选择项目": "Select project",
        "未选择项目": "No project selected",
    },
    "ja": {
        "总览": "概要", "引擎表现": "エンジン", "竞品对比": "競合比較",
        "问题库": "質問庫", "样本库": "サンプル", "站点体检": "サイト診断",
        "差距诊断": "ギャップ", "阵地地图": "チャネル", "品牌事实库": "事実ライブラリ",
        "行动计划": "計画", "内容工作台": "ワークベンチ", "部署资产": "アセット",
        "效果验收": "検証", "报告与交付": "レポート", "设置": "設定",
        "发布渠道": "公開チャネル", "新用户接入": "初期設定",
        "现状 · 我在 AI 里什么样": "現状 · AIでの見え方",
        "诊断 · 为什么是这样": "診断 · なぜそうなるか",
        "提升 · 该做什么": "改善 · 何をすべきか",
        "成效 · 做了有没有用": "効果 · 効いたか",
        "账号": "アカウント",
        "就绪": "準備完了", "当前项目": "プロジェクト", "后台任务": "タスク",
        "数据目录": "データ目录", "项目": "プロジェクト", "任务": "タスク",
        "帮助": "ヘルプ", "语言": "言語", "主题": "テーマ",
        "待迁移": "移行待ち", "选择项目": "プロジェクト選択",
        "未选择项目": "プロジェクト未選択",
    },
}


class ThemeManager:
    """dark/light 主题；偏好写入 QSettings，不触碰业务数据。"""

    def __init__(self, settings: QtCore.QSettings | None = None):
        self.settings = settings or QtCore.QSettings(ORG, APP)
        saved = self.settings.value("ui/theme", "", str)
        self.current = saved if saved in THEMES else "dark"

    def set_theme(self, name: str) -> str:
        if name not in THEMES:
            raise ValueError(f"未知主题：{name}")
        self.current = name
        self.settings.setValue("ui/theme", name)
        return name

    def palette(self) -> QtGui.QPalette:
        c = _PALETTES[self.current]
        p = QtGui.QPalette()
        role = QtGui.QPalette
        p.setColor(role.Window, QtGui.QColor(c["window"]))
        p.setColor(role.WindowText, QtGui.QColor(c["window_text"]))
        p.setColor(role.Base, QtGui.QColor(c["base"]))
        p.setColor(role.AlternateBase, QtGui.QColor(c["alt"]))
        p.setColor(role.Text, QtGui.QColor(c["text"]))
        p.setColor(role.Button, QtGui.QColor(c["alt"]))
        p.setColor(role.ButtonText, QtGui.QColor(c["text"]))
        p.setColor(role.Highlight, QtGui.QColor(c["accent"]))
        p.setColor(role.HighlightedText, QtGui.QColor(c["accent_text"]))
        p.setColor(role.Link, QtGui.QColor(c["accent"]))
        return p

    def color(self, key: str) -> str:
        """供自定义控件读取的 QPalette 语义色（十六进制字符串）。"""
        return _PALETTES[self.current][key]

    def token(self, key: str) -> str:
        """读取 ui.html 扩展语义令牌（surface/side/t400/t600/a900/n800/line/
        divider/nav-hover/row-hover/accent-wash/err/warn/font 等）。

        与 stylesheet.TOKENS 同源，避免主题色出现第二套定义；未知 key 抛
        KeyError（与 stylesheet.build_qss 的严格边界一致，不静默回退配色）。
        """
        return _UI_TOKENS[self.current][key]


class LangManager:
    """zh/en/ja 语言；中文为源文案，字典未覆盖回中文。"""

    def __init__(self, settings: QtCore.QSettings | None = None):
        self.settings = settings or QtCore.QSettings(ORG, APP)
        saved = self.settings.value("ui/lang", "", str)
        self.current = saved if saved in LANGS else "zh"

    def set_lang(self, code: str) -> str:
        if code not in LANGS:
            raise ValueError(f"未知语言：{code}")
        self.current = code
        self.settings.setValue("ui/lang", code)
        return code

    def t(self, source: str) -> str:
        """翻译框架文案；中文源或 en/ja 未覆盖项原样返回。"""
        if self.current == "zh":
            return source
        return _TEXT.get(self.current, {}).get(source, source)
