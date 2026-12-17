"""16 NAV 分组 + 17 视图 ID 的单一事实来源（方案 06 / 14 阶段4）。

数据严格提取自冻结 HEAD 的 scripts/ui.html：
- NAV（16 项，5 组）：ui.html:1359-1368
- VIEWS（17 项）：ui.html:3303-3304，含不在 NAV 的 onboard 独立入口。

本模块是桌面导航与视图注册的唯一元数据来源；不得在 UI 代码里另写一份。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ViewDef:
    id: str
    label: str       # 中文源文案（theme.LangManager.t 负责翻译）
    in_nav: bool


@dataclass(frozen=True)
class NavGroup:
    title: str       # 中文源文案
    view_ids: tuple[str, ...]


# 与 ui.html NAV 顺序、分组、标签逐项一致（16 项）。
NAV_GROUPS: tuple[NavGroup, ...] = (
    NavGroup("现状 · 我在 AI 里什么样", ("overview", "engines", "competitors", "questions", "samples")),
    NavGroup("诊断 · 为什么是这样", ("siteaudit", "gaps", "channels", "facts")),
    NavGroup("提升 · 该做什么", ("plan", "workbench", "assets")),
    NavGroup("成效 · 做了有没有用", ("verify", "report")),
    NavGroup("账号", ("settings", "publishing")),
)

# 17 视图元数据（16 入 NAV + onboard 独立入口）。顺序与 ui.html VIEWS 一致。
VIEWS: tuple[ViewDef, ...] = (
    ViewDef("overview", "总览", True),
    ViewDef("engines", "引擎表现", True),
    ViewDef("competitors", "竞品对比", True),
    ViewDef("questions", "问题库", True),
    ViewDef("samples", "样本库", True),
    ViewDef("siteaudit", "站点体检", True),
    ViewDef("gaps", "差距诊断", True),
    ViewDef("channels", "阵地地图", True),
    ViewDef("facts", "品牌事实库", True),
    ViewDef("plan", "行动计划", True),
    ViewDef("workbench", "内容工作台", True),
    ViewDef("assets", "部署资产", True),
    ViewDef("verify", "效果验收", True),
    ViewDef("report", "报告与交付", True),
    ViewDef("settings", "设置", True),
    ViewDef("publishing", "发布渠道", True),
    ViewDef("onboard", "新用户接入", False),  # 独立入口，不在 NAV
)


def nav_view_ids() -> list[str]:
    """按 NAV 顺序返回 16 个入导航的视图 ID。"""
    return [vid for g in NAV_GROUPS for vid in g.view_ids]


def all_view_ids() -> list[str]:
    return [v.id for v in VIEWS]


def view_by_id(view_id: str) -> ViewDef | None:
    for v in VIEWS:
        if v.id == view_id:
            return v
    return None


def standalone_view_ids() -> list[str]:
    """不在 NAV 但必须可达的独立入口视图（onboard）。"""
    return [v.id for v in VIEWS if not v.in_nav]


def counts() -> tuple[int, int]:
    """返回 (NAV 项数, 视图数)，用于与 ui.html 冻结基线比对。"""
    return len(nav_view_ids()), len(VIEWS)
