"""效果量计算（V1.2 第 12.5 节）。

第 12.5 节要求：除绝对变化外还要报告效果量，且**必须区分百分点变化与
百分比变化**。方案示例：20% → 35% 等于 +15 个百分点、+75% 相对变化。

- absolute_change：rate 型按百分点（×100，unit=pp），score 型按分值差。
- relative_change：相对变化百分比；基准为 0 或缺失时记未测（None），不除零。
纯函数，输入为数值，不读写文件。
"""

from __future__ import annotations


def absolute_change(before: float | None, after: float | None,
                    *, kind: str = "rate") -> dict | None:
    """绝对变化。rate → 百分点（pp）；score → 分值（point）。

    返回 {"before","after","delta","unit","definition"}；任一缺失返回 None。
    """
    if before is None or after is None:
        return None
    delta = float(after) - float(before)
    if kind == "rate":
        return {
            "before": before, "after": after,
            "delta": round(delta * 100, 4), "unit": "pp",
            "definition": "绝对变化 = (优化后 − 优化前) × 100，单位为百分点。",
        }
    return {
        "before": before, "after": after,
        "delta": round(delta, 4), "unit": "point",
        "definition": "绝对变化 = 优化后 − 优化前，单位为分。",
    }


def relative_change(before: float | None, after: float | None) -> dict | None:
    """相对变化百分比 = (after − before) / before × 100%。

    基准缺失或为 0 时不可计算，返回 None（未测），不做除零或臆造基数。
    """
    if before is None or after is None or float(before) == 0.0:
        return None
    pct = (float(after) - float(before)) / float(before) * 100.0
    return {
        "before": before, "after": after,
        "delta_pct": round(pct, 4), "unit": "%",
        "definition": "相对变化 = (优化后 − 优化前) / 优化前 × 100%。",
    }
