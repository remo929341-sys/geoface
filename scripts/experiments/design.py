"""实验数据结构与假设披露（V1.2 第 7.9 / 12.2 / 12.7 节）。

纯函数层：构造与校验 Experiment 结构，不读写文件、不调仓储。
- make_experiment：按 7.9 生成实验记录，状态默认 draft。
- validate_experiment：校验 7.9 必填字段与 12.2 四格结构，返回 (ok, errors)。
- DISCLOSURE_ASSUMPTIONS：第 12.7 节要求 DID 分析必须披露的七条假设/限制。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

# 第 12.7 节：DID 分析应披露的 7 项假设和限制。
# 不能仅凭优化前后差异就宣称因果效果（第 12.7 节末句）。
DISCLOSURE_ASSUMPTIONS: tuple[tuple[str, str], ...] = (
    ("parallel_trend", "平行趋势假设：无优化时处理组与对照组指标应沿相同趋势变化。"),
    ("group_selection", "处理组与对照组选择方式：分组依据须可追溯且非随结果事后挑选。"),
    ("external_changes", "同期外部变化：窗口内可能存在影响指标的平台/市场外部因素。"),
    ("selection_bias", "样本选择偏差：样本量或覆盖范围差异可能扭曲组间比较。"),
    ("platform_algorithm", "平台算法变化：AI 平台检索/排序算法更新可能影响采样结果。"),
    ("sampling_timing", "采样时间差异：前后窗口采样时间不一致会引入时间混淆。"),
    ("sample_size_limit", "样本数量限制：样本不足时点估计不稳定，须结合置信区间判断。"),
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def assumptions() -> list[dict]:
    """返回结构化的假设披露清单（供分析结果内嵌，满足 12.7 可追溯）。"""
    return [{"id": key, "description": text} for key, text in DISCLOSURE_ASSUMPTIONS]


def make_experiment(project_id: str, experiment_name: str,
                    treatment_group: list[str], control_group: list[str],
                    before_window: dict, after_window: dict,
                    metric_definition: dict | None = None,
                    *, experiment_id: str | None = None,
                    created_at: str | None = None) -> dict:
    """按 7.9 生成实验记录；状态初始为 draft。不落盘。"""
    return {
        "experiment_id": experiment_id or ("experiment_" + uuid.uuid4().hex[:16]),
        "project_id": project_id,
        "experiment_name": experiment_name,
        "treatment_group": list(treatment_group),
        "control_group": list(control_group),
        "before_window": dict(before_window),
        "after_window": dict(after_window),
        "metric_definition": dict(metric_definition or {}),
        "status": "draft",
        "created_at": created_at or _now_iso(),
    }


_REQUIRED_FIELDS = (
    "experiment_id", "project_id", "experiment_name", "treatment_group",
    "control_group", "before_window", "after_window", "metric_definition",
    "status", "created_at",
)


def validate_experiment(exp: dict) -> tuple[bool, list[str]]:
    """校验 7.9 必填字段与 12.2 四格结构。返回 (ok, errors)。

    不做业务计算，只保证实验条件结构完整可追溯（阶段 6 验收「实验条件可追溯」）。
    """
    errors: list[str] = []
    if not isinstance(exp, dict):
        return False, ["实验记录不是字典"]

    for field in _REQUIRED_FIELDS:
        if field not in exp or exp[field] is None:
            errors.append(f"缺少必填字段：{field}")

    for group_field in ("treatment_group", "control_group"):
        val = exp.get(group_field)
        if val is not None and (not isinstance(val, list) or not val):
            errors.append(f"{group_field} 必须是非空列表")

    for win_field in ("before_window", "after_window"):
        val = exp.get(win_field)
        if val is not None:
            if not isinstance(val, dict):
                errors.append(f"{win_field} 必须是字典")
            elif "start" not in val or "end" not in val:
                errors.append(f"{win_field} 缺少 start/end（第 12.2 节前后窗口）")

    # 处理组与对照组不得重叠（第 12.2 节分组互斥）
    t, c = exp.get("treatment_group"), exp.get("control_group")
    if isinstance(t, list) and isinstance(c, list):
        overlap = set(t) & set(c)
        if overlap:
            errors.append(f"处理组与对照组存在重叠标识：{sorted(overlap)}")

    status = exp.get("status")
    if status is not None and status not in ("draft", "analyzed"):
        errors.append(f"未知实验状态：{status}")

    return (not errors), errors
