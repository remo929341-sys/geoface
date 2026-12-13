"""处理组/对照组与前后窗口（V1.2 第 12.2 节）。

把一批带标识与日期的观测行分配到四格：T0 / T1 / C0 / C1。
- 分组依据：行的 group_key 命中 experiment.treatment_group / control_group；
  也支持行直接带 group 字段（"treatment" / "control"）。
- 窗口依据：行的 date 落在 before_window / after_window 的 [start, end] 内。
纯函数，不读写文件。未命中任一格的行被忽略并返回 unassigned 计数，
保证实验条件可追溯（阶段 6 验收）。
"""

from __future__ import annotations

CELL_KEYS = ("T0", "T1", "C0", "C1")

CELL_LABELS = {
    "T0": "处理组优化前",
    "T1": "处理组优化后",
    "C0": "对照组优化前",
    "C1": "对照组优化后",
}


def _in_window(date: str | None, window: dict) -> bool:
    """判断日期是否落在窗口 [start, end]（闭区间，ISO 日期字符串比较）。"""
    if not date or not isinstance(window, dict):
        return False
    start, end = window.get("start"), window.get("end")
    if start and date < start:
        return False
    if end and date > end:
        return False
    return True


def _group_of(row: dict, experiment: dict) -> str | None:
    """判定行的分组归属，返回 treatment / control / None。"""
    direct = row.get("group")
    if direct in ("treatment", "control"):
        return direct
    key = row.get("group_key")
    if key is None:
        return None
    if key in set(experiment.get("treatment_group", [])):
        return "treatment"
    if key in set(experiment.get("control_group", [])):
        return "control"
    return None


def build_cells(experiment: dict, rows: list[dict]) -> dict:
    """把观测行分配到 T0/T1/C0/C1 四格。

    返回 {"cells": {key: {"rows": [...], "sample_count": int}}, "unassigned": int}。
    每格保存原始行引用，供后续 metrics 计算与过程复核，不裁剪字段。
    """
    cells = {k: {"rows": [], "sample_count": 0, "label": CELL_LABELS[k]}
             for k in CELL_KEYS}
    unassigned = 0
    for row in rows or []:
        grp = _group_of(row, experiment)
        if grp is None:
            unassigned += 1
            continue
        before = _in_window(row.get("date"), experiment.get("before_window") or {})
        after = _in_window(row.get("date"), experiment.get("after_window") or {})
        if grp == "treatment" and before:
            key = "T0"
        elif grp == "treatment" and after:
            key = "T1"
        elif grp == "control" and before:
            key = "C0"
        elif grp == "control" and after:
            key = "C1"
        else:
            unassigned += 1
            continue
        cells[key]["rows"].append(row)
        cells[key]["sample_count"] += 1
    return {"cells": cells, "unassigned": unassigned}


def cell_windows(experiment: dict) -> dict:
    """返回四格各自的时间窗口与分组，供结果回带、实验条件可追溯。"""
    return {
        "T0": {"group": "treatment", "window": "before", "period": dict(experiment.get("before_window") or {})},
        "T1": {"group": "treatment", "window": "after", "period": dict(experiment.get("after_window") or {})},
        "C0": {"group": "control", "window": "before", "period": dict(experiment.get("before_window") or {})},
        "C1": {"group": "control", "window": "after", "period": dict(experiment.get("after_window") or {})},
    }
