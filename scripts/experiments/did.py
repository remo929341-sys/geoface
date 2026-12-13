"""DID 双重差分（V1.2 第 12.3 节）。

核心公式：DID = (T1 − T0) − (C1 − C0)
- T1：处理组优化后指标；T0：处理组优化前指标
- C1：对照组同期后指标；C0：对照组同期前指标
意义：扣除对照组同期变化后，估计处理组的额外变化。

本模块把四格数据 → DID 点估计 → 效果量（12.5）→ 置信区间（12.6）串成
可复核的计算链，输出中回带四格原值、公式与逐项中间量。纯函数，不读写文件；
不宣称因果效果（第 12.7 节：须配合假设披露，由 EvaluationService 附加）。
"""

from __future__ import annotations

from evaluation import confidence as C
from evaluation import statistics as ST


def did_point(t1: float | None, t0: float | None,
              c1: float | None, c0: float | None) -> dict:
    """四格 DID 点估计，回带中间量供复核。任一格缺失 → point=None。"""
    missing = [k for k, v in {"T1": t1, "T0": t0, "C1": c1, "C0": c0}.items()
               if v is None]
    if missing:
        return {
            "point": None, "difference_treatment": None, "difference_control": None,
            "cells": {"T1": t1, "T0": t0, "C1": c1, "C0": c0},
            "formula": "DID=(T1−T0)−(C1−C0)",
            "missing": missing,
        }
    t1, t0, c1, c0 = float(t1), float(t0), float(c1), float(c0)
    dt = t1 - t0
    dc = c1 - c0
    return {
        "point": round(dt - dc, 6),
        "difference_treatment": round(dt, 6),
        "difference_control": round(dc, 6),
        "cells": {"T1": t1, "T0": t0, "C1": c1, "C0": c0},
        "formula": "DID=(T1−T0)−(C1−C0)",
        "missing": [],
    }


def analyze(metric: str, kind: str,
            cell_values: dict, cell_stats: dict,
            *, level: float = 0.95) -> dict:
    """对单个指标执行完整 DID 分析链。

    cell_values: {"T1","T0","C1","C0"} → 指标均值（float 或 None）
    cell_stats : {"T1","T0","C1","C0"} → {"n": int, "variance": float|None}
    返回结构含：四格原值、DID 点估计、处理/对照组绝对与相对变化、
    标准误明细、置信区间、样本量稳定性、统计方法。
    """
    t1, t0 = cell_values.get("T1"), cell_values.get("T0")
    c1, c0 = cell_values.get("C1"), cell_values.get("C0")

    point = did_point(t1, t0, c1, c0)
    se, se_detail = C.did_standard_error(cell_stats)
    ci = C.confidence_interval(point["point"], se, level=level)
    stab = C.stability(cell_stats)

    # 12.5 效果量：处理组与对照组各自的前后变化（绝对 + 相对）
    abs_treat = ST.absolute_change(t0, t1, kind=kind)
    abs_ctrl = ST.absolute_change(c0, c1, kind=kind)
    rel_treat = ST.relative_change(t0, t1)
    rel_ctrl = ST.relative_change(c0, c1)

    # DID 本身的绝对变化口径：rate → 百分点，score → 分值
    did_abs = ST.absolute_change(0.0, point["point"], kind=kind) if point["point"] is not None else None

    return {
        "metric": metric,
        "kind": kind,
        "cells": point["cells"],
        "did": point,
        "effect_size": {
            "treatment_absolute": abs_treat,
            "control_absolute": abs_ctrl,
            "treatment_relative": rel_treat,
            "control_relative": rel_ctrl,
            "did_absolute": ({**did_abs, "delta": did_abs["delta"]} if did_abs else None),
        },
        "statistics": se_detail,
        "confidence_interval": ci,
        "stability": stab,
        "significance_disclaimer": ("差异不等于因果效果；须结合第 12.7 节假设与限制判断。"),
    }
