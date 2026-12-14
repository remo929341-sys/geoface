"""EvaluationService：GEO 优化效果实验编排（V1.2 第 5 / 12 章）。

只编排：校验实验定义（design）→ 汇总四格指标（metrics 口径 + 样本方差）→
逐指标 DID（did）→ 效果量（12.5）→ 置信区间（12.6）→ 附加假设披露（12.7）。
不读写文件、不新增仓储端口、不新增 CLI 命令（16.1 未列 experiment 命令）；
返回结果 dict 供上层（报告/调用方）使用，业务计算全在 experiments/ 与 evaluation/。

输入：experiment（7.9 结构） + cell_values（四格逐行指标值）
输出：含实验条件、逐指标结果、假设披露、限制清单的完整结果 dict
失败：实验定义非法 → EvaluationServiceError
"""

from __future__ import annotations

from datetime import datetime, timezone

from evaluation import confidence as C
from evaluation import metrics as M
from experiments import did as DID
from experiments import groups as G
from experiments.design import assumptions, validate_experiment
from repositories import ExperimentRepository, LocalExperimentRepository

METHOD_VERSION = "1.0"


class EvaluationServiceError(Exception):
    """实验定义非法或无法评估。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def summarize_metric(values: list[float | int | None]) -> dict:
    """由逐行指标值汇总单格统计量：样本量、均值、样本方差。

    逐行值来自调用方按 12.4 口径提取（如品牌提及为 1/0、BGS 为分数）。
    方差不可估计（样本 < 2 或全未测）时记 None，不臆造。
    """
    vals = [float(v) for v in (values or []) if v is not None]
    return {
        "n": len(vals),
        "value": (round(sum(vals) / len(vals), 6) if vals else None),
        "variance": C.sample_variance(vals),
    }


class EvaluationService:
    def __init__(self, experiment_repo: ExperimentRepository | None = None,
                 *, root=None):
        """experiment_repo 缺省用本地 JSON 仓储；root 供测试隔离目录。"""
        self.experiments = experiment_repo or LocalExperimentRepository(root)

    def evaluate(self, experiment: dict, cell_values: dict, *,
                 metric_names: list[str] | None = None,
                 level: float = 0.95) -> dict:
        """对实验执行 DID 评估，返回完整可复核结果（不落盘）。

        cell_values: {"T0"|"T1"|"C0"|"C1": {metric_name: [逐行值, ...]}}
        缺失的格或指标视为未测（该指标 DID point=None），不填 0。
        """
        ok, errors = validate_experiment(experiment)
        if not ok:
            raise EvaluationServiceError("实验定义非法：" + "; ".join(errors))

        names = metric_names or M.metric_names()
        unknown = [n for n in names if n not in M.METRIC_DEFINITIONS]
        if unknown:
            raise EvaluationServiceError("未定义的实验指标：" + ", ".join(unknown))

        # 先按格、按指标汇总均值与方差
        summaries: dict[str, dict[str, dict]] = {}
        for key in G.CELL_KEYS:
            per_metric = (cell_values or {}).get(key) or {}
            summaries[key] = {n: summarize_metric(per_metric.get(n)) for n in names}

        results: dict[str, dict] = {}
        unstable: list[str] = []
        for name in names:
            kind = M.METRIC_DEFINITIONS[name]["kind"]
            values = {k: summaries[k][name]["value"] for k in G.CELL_KEYS}
            stats = {k: {"n": summaries[k][name]["n"],
                         "variance": summaries[k][name]["variance"]}
                     for k in G.CELL_KEYS}
            res = DID.analyze(name, kind, values, stats, level=level)
            results[name] = res
            if not res["stability"]["stable"] or res["did"]["missing"]:
                unstable.append(name)

        limitations = self._limitations(unstable, cell_values, names)
        return {
            "experiment_id": experiment["experiment_id"],
            "project_id": experiment["project_id"],
            "experiment_name": experiment["experiment_name"],
            "status": "analyzed",
            "analyzed_at": _now_iso(),
            "method_version": METHOD_VERSION,
            "conditions": {
                "treatment_group": list(experiment["treatment_group"]),
                "control_group": list(experiment["control_group"]),
                "before_window": dict(experiment["before_window"]),
                "after_window": dict(experiment["after_window"]),
                "cell_windows": G.cell_windows(experiment),
                "metric_definition": {
                    n: M.METRIC_DEFINITIONS[n] for n in names
                },
                "confidence_level": level,
            },
            "results": results,
            "assumptions": assumptions(),  # 12.7 七条，随结果披露
            "limitations": limitations,
            "causal_disclaimer": "DID 为观察性估计；不能仅凭优化前后差异宣称因果效果（第 12.7 节）。",
        }

    # -- V1.3 阶段 4：实验数据读取 / 查询 / 结果持久化（方案 10.5 / 15.1）--
    # 结果继续内嵌 Experiment.result（10.5），不新建 ExperimentService 或独立结果仓储（15.3）。
    def load_experiment(self, project_id: str, experiment_id: str) -> dict:
        """读取并校验单个 Experiment；不存在或定义非法均抛 EvaluationServiceError。"""
        exp = self.experiments.get(project_id, experiment_id)
        if exp is None:
            raise EvaluationServiceError(
                f"实验不存在：{project_id}/{experiment_id}")
        ok, errors = validate_experiment(exp)
        if not ok:
            raise EvaluationServiceError(
                f"实验定义非法：{experiment_id}：" + "; ".join(errors))
        return exp

    def list_experiments(self, project_id: str) -> list[dict]:
        """查询项目的全部实验（按仓储顺序），不读取或修改实验内容。"""
        return self.experiments.list(project_id)

    def evaluate_and_save(self, project_id: str, experiment_id: str,
                          cell_values: dict, *,
                          metric_names: list[str] | None = None,
                          level: float = 0.95) -> dict:
        """按 id 读取 Experiment → 评估 → 结果内嵌写回（方案阶段 4 完整链路）。

        完整走"实验数据读取 → DID/置信区间 → 内嵌持久化"：先 load_experiment，
        再复用现有 evaluate()（计算链完全不变），最后在实验主体追加计算状态与
        内嵌 result。不新建结果表、不覆盖原始定义字段、不虚构 p-value。
        返回写回后的完整 Experiment dict（含内嵌 result）。
        """
        experiment = self.load_experiment(project_id, experiment_id)
        result = self.evaluate(experiment, cell_values,
                               metric_names=metric_names, level=level)
        saved = dict(experiment)  # 不改动传入对象，保留全部原始定义字段
        saved["status"] = "analyzed"
        saved["analyzed_at"] = result["analyzed_at"]
        saved["result"] = result  # 内嵌结构，不拆分、不新建结果存储
        try:
            self.experiments.save(experiment["project_id"], saved)
        except Exception as exc:  # noqa: BLE001 - 存储失败统一转为服务异常
            raise EvaluationServiceError(f"实验结果落盘失败：{exc}") from exc
        return saved

    @staticmethod
    def _limitations(unstable: list[str], cell_values: dict, names: list[str]) -> list[str]:
        out: list[str] = []
        if unstable:
            out.append("以下指标样本不足或数据缺失，结果不稳定：" + ", ".join(unstable))
        for key in G.CELL_KEYS:
            if key not in (cell_values or {}):
                out.append(f"{key}（{G.CELL_LABELS[key]}）无数据，相关指标无法测算。")
        if not names:
            out.append("未指定任何实验指标。")
        return out
