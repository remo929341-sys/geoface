"""V1.3 阶段 2：分析数据生产编排服务（方案 7.5 / 14 / 19 阶段 2）。

职责严格限定为方案 7.5：获取 Sample、调用四类分析器、校验结果、生成 Analysis、
生成或关联 Evidence、保存结果、返回 Analysis ID、记录失败原因。**不负责评分**。

契约与数据保护：
- Analysis 结构对齐 schemas/analysis.schema.json（5.5），status 取 7.6 五态
  pending/processing/completed/partial/failed，不覆盖 V1.2 样本原始字段。
- 校验采用手写等价校验（manifest.json validation.strategy），不引入 jsonschema 依赖。
- 原始回答只读：本服务不修改、不写回 Sample 的 answer/citations。
- Evidence 保留 sample_id 与 A–E 等级（5.4），新增可选 analysis_id 直接关联 Analysis；
  不把 sample_id 改成 analysis_id。
- 幂等：相同 (sample_id, analyzer_version) 已有 completed/partial 结果时直接复用，
  重试不重复创建 Analysis/Evidence（方案 16 章）；失败原因落 failed 记录且不重复堆积。
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import geolib as G
from analyzers import (
    BrandAnalyzer, CitationAnalyzer, FactAnalyzer, RecommendationAnalyzer,
)
from core.exceptions import AnalysisError
from repositories.local_json import LocalAnalysisRepository, LocalEvidenceRepository
from repositories.protocols import AnalysisRepository, EvidenceRepository

_ANALYSIS_ID = re.compile(r"^analysis_[0-9a-f]{16}$")
_SAMPLE_ID = re.compile(r"^sample_[0-9a-f]{16}$")
_STATUS_ENUM = {"pending", "processing", "completed", "partial", "failed"}
_GRADES = {"A", "B", "C", "D", "E"}


def new_analysis_id() -> str:
    return "analysis_" + uuid.uuid4().hex[:16]


def validate_analysis(raw: dict) -> list[str]:
    """对齐 analysis.schema.json 的手写等价校验；返回错误列表（空表示通过）。

    覆盖 required、id pattern、status 枚举、confidence 范围与四个结果数组类型。
    未知额外字段允许（additionalProperties: true），不擅自删除。
    """
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["Analysis 必须是对象"]

    for key in ("analysis_id", "sample_id", "status", "created_at"):
        if key not in raw or raw[key] in (None, ""):
            errors.append(f"缺少必填字段 {key}")

    aid = raw.get("analysis_id")
    if aid is not None and not (isinstance(aid, str) and _ANALYSIS_ID.match(aid)):
        errors.append("analysis_id 格式非法（应为 analysis_<16位十六进制>）")
    sid = raw.get("sample_id")
    if sid is not None and not (isinstance(sid, str) and _SAMPLE_ID.match(sid)):
        errors.append("sample_id 格式非法（应为 sample_<16位十六进制>）")
    if raw.get("status") is not None and raw["status"] not in _STATUS_ENUM:
        errors.append(f"status 不在枚举内：{raw.get('status')!r}")

    conf = raw.get("confidence")
    if conf is not None:
        if isinstance(conf, bool) or not isinstance(conf, (int, float)):
            errors.append("confidence 必须是数值")
        elif not 0 <= conf <= 1:
            errors.append("confidence 必须落在 [0,1]")

    for key in ("brand_mentions", "recommendations", "citations", "facts"):
        val = raw.get(key)
        if val is not None and not isinstance(val, list):
            errors.append(f"{key} 必须是数组")
    return errors


class AnalysisServiceError(AnalysisError):
    """分析无法完成（输入不合法、校验不过、分析器异常）时抛出。"""


class AnalysisService:
    def __init__(self,
                 analysis_repo: AnalysisRepository | None = None,
                 evidence_repo: EvidenceRepository | None = None,
                 *,
                 analyzers: dict | None = None,
                 root: Path | str | None = None):
        self._analysis_repo = analysis_repo or LocalAnalysisRepository(root)
        self._evidence_repo = evidence_repo or LocalEvidenceRepository(root)
        a = analyzers or {}
        self._analyzers = {
            "brand": a.get("brand") or BrandAnalyzer(),
            "citation": a.get("citation") or CitationAnalyzer(),
            "fact": a.get("fact") or FactAnalyzer(),
            "recommendation": a.get("recommendation") or RecommendationAnalyzer(),
        }

    # -- 读取：委托 Repository，读取不修改原始样本 --
    def read(self, slug: str, date: str) -> list[dict]:
        return self._analysis_repo.read(slug, date)

    def read_all(self, slug: str) -> list[dict]:
        return self._analysis_repo.read_all(slug)

    # -- 幂等：相同样本 + 版本已有结果时复用，不重复创建 --
    def _find_existing(self, slug: str, sample_id: str, analyzer_version: str,
                       statuses: set[str]) -> dict | None:
        for row in self._analysis_repo.read_all(slug):
            if (row.get("sample_id") == sample_id
                    and row.get("analyzer_version") == analyzer_version
                    and row.get("status") in statuses):
                return row
        return None

    def analyze_sample(self, slug: str, sample: dict, cfg: dict, *,
                       analyzer_version: str = "1.0",
                       prompt_version: str | None = None,
                       date: str | None = None) -> dict:
        """对单条 Sample 运行四类分析器，产出并持久化 Analysis 与关联 Evidence。

        返回符合 analysis.schema.json 的 Analysis dict（含 analysis_id）。
        sample 只读；原始回答不写回。失败抛 AnalysisServiceError，并落 failed 记录。
        """
        sample = sample or {}
        sample_id = sample.get("sample_id", "")
        if not (isinstance(sample_id, str) and _SAMPLE_ID.match(sample_id)):
            raise AnalysisServiceError(
                f"样本缺少合法 sample_id，无法生成可追溯 Analysis：{sample_id!r}")
        answer = sample.get("answer") or sample.get("raw_answer") or ""
        existing = self._find_existing(slug, sample_id, analyzer_version,
                                       {"completed", "partial"})
        if existing is not None:
            return existing  # 重试幂等：已有结果直接复用，不重复建 Analysis/Evidence

        day = date or sample.get("date") or G.today()
        errors: list[str] = []
        results: dict[str, dict] = {}

        # 四个分析器独立调用；单个失败不阻断其余，降级为 partial 并记录原因
        calls = (
            ("brand", lambda: self._analyzers["brand"].analyze(answer, cfg)),
            ("citation", lambda: self._analyzers["citation"].analyze(
                answer, sample.get("citations"), cfg)),
            ("fact", lambda: self._analyzers["fact"].analyze(
                answer, cfg, sample.get("citations"))),
            ("recommendation", lambda: self._recommendations(answer, cfg)),
        )
        for name, call in calls:
            try:
                results[name] = call() or {}
            except Exception as e:  # noqa: BLE001 - 分析器异常要记录并降级，不外泄
                errors.append(f"{name} 分析器失败：{type(e).__name__}: {e}")

        if len(results) == 0:
            self._record_failure(slug, sample_id, analyzer_version, day,
                                 "全部分析器失败：" + "; ".join(errors), prompt_version)
            raise AnalysisServiceError("全部分析器失败：" + "; ".join(errors))

        brand = results.get("brand", {})
        citation = results.get("citation", {})
        fact = results.get("fact", {})
        rec = results.get("recommendation", {})

        confidences = [r.get("confidence") for r in results.values()
                       if isinstance(r.get("confidence"), (int, float))
                       and not isinstance(r.get("confidence"), bool)]
        analysis = {
            "analysis_id": new_analysis_id(),
            "sample_id": sample_id,
            "analyzer_version": analyzer_version,
            "prompt_version": prompt_version,
            "status": "partial" if errors else "completed",
            "confidence": round(min(confidences), 2) if confidences else 0.0,
            "brand_mentions": brand.get("brand_mentions", []),
            "recommendations": rec.get("recommendations", []),
            "citations": citation.get("citations", []),
            "facts": fact.get("facts", []),
            "created_at": G.now_iso(),
        }
        if errors:
            analysis["analyzer_errors"] = errors  # additionalProperties 允许，失败原因可追溯
        if any(r.get("needs_review") for r in results.values()):
            analysis["needs_review"] = True  # 低置信度结果标记，供人工审核查询

        issues = validate_analysis(analysis)
        if issues:
            reason = "Analysis 结构校验失败：" + "; ".join(issues)
            self._record_failure(slug, sample_id, analyzer_version, day,
                                 reason, prompt_version)
            raise AnalysisServiceError(reason)

        # Evidence 关联：从引用与事实中生成，保留 sample_id，可选 analysis_id
        evidences = self._build_evidences(sample, analysis)
        if evidences:
            self._evidence_repo.append(slug, day, evidences)
        self._analysis_repo.append(slug, day, [analysis])
        return analysis

    def _recommendations(self, answer: str, cfg: dict) -> dict:
        brand_cfg = (cfg or {}).get("brand") or {}
        name = brand_cfg.get("name", "")
        aliases = [name] + list(brand_cfg.get("aliases") or [])
        row = self._analyzers["recommendation"].analyze(answer, name, aliases)
        return {"recommendations": [row], "confidence": row.get("confidence", 0.0),
                "needs_review": row.get("needs_review", False)}

    def _build_evidences(self, sample: dict, analysis: dict) -> list[dict]:
        """按 5.4：evidence_id/sample_id/evidence_grade(A–E) 保留，新增可选 analysis_id。"""
        sample_id = analysis["sample_id"]
        aid = analysis["analysis_id"]
        now = G.now_iso()
        rows: list[dict] = []

        for c in analysis.get("citations", []):
            url = str(c.get("url") or "")
            snippet = str(c.get("snippet") or "")
            if not url and not snippet:
                continue
            rows.append({
                "evidence_id": "evidence_" + uuid.uuid4().hex[:16],
                "sample_id": sample_id,
                "analysis_id": aid,
                "evidence_type": "citation",
                "content": snippet[:2000],
                "source_url": url[:500],
                "source_name": str(c.get("source_name") or "")[:200],
                "evidence_grade": "B",  # 保守初始等级，升级/降级由人工审核留痕
                "confidence": c.get("confidence", 0.0),
                "created_at": now,
            })
        for f in analysis.get("facts", []):
            snippet = str(f.get("evidence") or f.get("claim") or "")
            if not snippet:
                continue
            rows.append({
                "evidence_id": "evidence_" + uuid.uuid4().hex[:16],
                "sample_id": sample_id,
                "analysis_id": aid,
                "evidence_type": "fact",
                "content": snippet[:2000],
                "source_url": "",
                "evidence_grade": "B",
                "confidence": f.get("confidence", 0.0),
                "created_at": now,
            })
        return rows

    def _record_failure(self, slug: str, sample_id: str, analyzer_version: str,
                        date: str, reason: str, prompt_version: str | None) -> None:
        """落一条 status=failed 的 Analysis 记录；同类失败已存在则不重复堆积。"""
        existing = self._find_existing(slug, sample_id, analyzer_version, {"failed"})
        if existing is not None:
            return
        failed = {
            "analysis_id": new_analysis_id(),
            "sample_id": sample_id,
            "analyzer_version": analyzer_version,
            "prompt_version": prompt_version,
            "status": "failed",
            "confidence": 0.0,
            "brand_mentions": [], "recommendations": [], "citations": [], "facts": [],
            "created_at": G.now_iso(),
            "analyzer_errors": [reason],
        }
        # failed 记录同样过一遍校验，确保落盘数据始终符合契约
        issues = validate_analysis(failed)
        if issues:
            raise AnalysisServiceError("失败记录未能通过结构校验：" + "; ".join(issues))
        self._analysis_repo.append(slug, date, [failed])
