"""Application Facade 薄适配层（方案 04.1 / 07.3 / 14 阶段5）。

职责仅限：项目上下文校验、DTO 整理、动作编排。
- 只读方法全部委托现有函数：dashboard.list_projects/project、analytics.build、
  ScoreService.latest/computability_report、各 Service、jobs.py。
- facts / report 文件清单：限定在 project_dir 下的只读枚举 + 路径穿越校验，
  这是文件元数据适配，不是第二套业务真相。
- 不复制任何业务算法、不建第二套 Repository、不新建任务状态系统。
- GUI 与 CLI 走同一批 Service/函数，相同输入遵守相同业务规则。

纯新增模块，不改动任何现有业务代码。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _REPO_ROOT / "scripts"
# dashboard/services/jobs/analytics 均位于 scripts/ 下（与 geo.py CLI 同目录）；
# 桌面入口从仓库根启动，须显式把 scripts/ 纳入 path，否则延迟 import 失败。
for _p in (str(_REPO_ROOT), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class DesktopFacade:
    """桌面视图与现有业务层之间的薄适配层。

    默认 root 指向 G.ROOT（本地现有 work 目录，保证本地版本可用），可注入替换。
    """

    def __init__(self, root: Path | str | None = None, *, svc=None):
        self._root = Path(root) if root is not None else None
        self._svc = svc  # 可选：外部注入 project_service，便于测试

    # ---------- 根路径（延迟导入 geolib，保持模块可独立导入） ----------
    def _geolib(self):
        import geolib as G
        return G

    def _v1_root(self):
        return self._root if self._root is not None else self._geolib().ROOT

    def _project_dir(self, slug: str) -> Path:
        return self._v1_root() / "work" / slug

    def _resolve(self, slug: str) -> str:
        """项目标识解析走真实 ProjectService.resolve，不自行拼路径猜测。"""
        from services import ProjectService
        return ProjectService(root=self._v1_root()).resolve(slug)

    # ---------- 只读：项目 / 总览 ----------
    def projects(self) -> list[dict]:
        import dashboard as D
        return D.list_projects()

    def project(self, slug: str) -> dict:
        import dashboard as D
        return D.project(self._resolve(slug))

    def config(self, slug: str) -> dict:
        """项目配置（geo.json），委托 ProjectService.get，不自行读文件。"""
        from services import ProjectService
        return ProjectService(root=self._v1_root()).get(self._resolve(slug))


    def analytics(self, slug: str) -> dict:
        import analytics as A
        return A.build(self._resolve(slug))

    # ---------- 只读：评分（双状态来源） ----------
    def score(self, slug: str) -> dict | None:
        from services import ScoreService
        return ScoreService(root=self._v1_root()).latest(self._resolve(slug))

    def computability(self, slug: str) -> dict:
        from services import ScoreService
        return ScoreService(root=self._v1_root()).computability_report(self._resolve(slug))

    # ---------- 只读：样本 / 分析 / 实验 ----------
    def samples(self, slug: str, **kwargs) -> list[dict]:
        from services import SampleService
        return SampleService(root=self._v1_root()).list_samples(self._resolve(slug), **kwargs)

    def analyses(self, slug: str) -> list[dict]:
        from services import AnalysisService
        return AnalysisService(root=self._v1_root()).read_all(self._resolve(slug))

    def experiments(self, slug: str) -> list[dict]:
        from services import EvaluationService
        return EvaluationService(root=self._v1_root()).list_experiments(self._resolve(slug))

    # ---------- 只读：任务（复用 jobs.py 契约，不建第二套状态） ----------
    def tasks(self, slug: str | None = None) -> dict:
        import jobs as J
        return {"jobs": J.recent(slug), "running": J.running_for(slug) if slug else None}

    def task_log(self, job_id: str, offset: int = 0) -> dict:
        import jobs as J
        text, new_off = J.tail(job_id, offset)
        job = J.get(job_id)
        return {"job": job, "log": text, "offset": new_off}

    def actions(self) -> dict:
        """任务动作白名单，直接来自 jobs.ACTIONS（方案 7.2，不另造清单）。"""
        import jobs as J
        return J.ACTIONS


    def start_task(self, slug: str, action: str, params: dict | None = None) -> dict:
        import jobs as J
        if action not in J.ACTIONS:
            raise ValueError(f"未授权的任务动作：{action}")
        return J.start(self._resolve(slug), action, params)

    def stop_task(self, job_id: str) -> bool:
        import jobs as J
        return J.stop(job_id)

    # ---------- 只读文件元数据适配（限定 project_dir + 路径穿越校验） ----------
    def _safe_text(self, slug: str, rel: str) -> str | None:
        base = self._project_dir(self._resolve(slug)).resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return None  # 路径穿越拒绝
        if not target.is_file():
            return None
        return target.read_text("utf-8", "replace")

    def facts_text(self, slug: str) -> str | None:
        return self._safe_text(slug, "content/facts.md")

    def factcheck(self, slug: str) -> list[dict]:
        import json
        txt = self._safe_text(slug, "factcheck.json")
        if not txt:
            return []
        try:
            data = json.loads(txt)
            return data if isinstance(data, list) else []
        except (ValueError, TypeError):
            return []

    def files(self, slug: str) -> dict:
        """报告/交付文件清单（只读枚举，路径限定在项目目录内）。"""
        pdir = self._project_dir(self._resolve(slug)).resolve()

        def names(sub: str, pat: str) -> list[str]:
            d = pdir / sub
            if not d.exists():
                return []
            return sorted((x.name for x in d.glob(pat)), reverse=True)

        return {
            "reports": names("reports", "*"),
            "deliveries": [d for d in names("delivery", "*") if d[:1].isdigit()],
            "deliverables": names("deliverables", "*.html"),
        }

    def report_preview(self, slug: str, rel: str) -> str | None:
        # 仅允许读取 reports/ 与 deliverables/ 下的文本/md/html，不越界。
        if ".." in Path(rel).parts:
            return None
        if not (rel.startswith("reports/") or rel.startswith("deliverables/")):
            return None
        return self._safe_text(slug, rel)

    # ---------- 阶段6：辅助视图薄委托（审核/样本/资产/配置/密钥/发布/建项目）----------
    # 全部委托现有函数；不复制业务算法、不建第二套 Repository。
    # 危险写操作（review_submit/asset_write/save_config/write_env/publish_cfg/
    # publish_now/create_project）由 UI 层负责二次确认后调用，facade 不擅自触发。

    def review_pending(self, slug: str, limit: int | None = None) -> list[dict]:
        """待人工复核列表，委托 ReviewService.list_pending（只读）。"""
        from services.review_service import ReviewService
        return ReviewService(root=self._v1_root()).list_pending(self._resolve(slug), limit=limit)

    def review_submit(self, slug: str, payload: dict) -> dict:
        """提交人工复核：只追加 Annotation，不覆盖原始 Sample/Analysis（幂等）。"""
        from services.review_service import ReviewService, ReviewServiceError
        try:
            return ReviewService(root=self._v1_root()).submit_review(self._resolve(slug), payload)
        except ReviewServiceError as exc:
            raise ValueError(str(exc)) from exc

    def sample_all(self, slug: str) -> list[dict]:
        from services import SampleService
        return SampleService(root=self._v1_root()).read_all(self._resolve(slug))

    def sample_get(self, slug: str, key: str) -> dict | None:
        from services import SampleService
        return SampleService(root=self._v1_root()).get_sample(self._resolve(slug), key)

    def asset_tree(self, slug: str) -> list[dict]:
        """资产列表（只读），委托 dashboard.asset_tree。"""
        import dashboard as D
        return D.asset_tree(self._resolve(slug))

    def asset_read(self, slug: str, rel: str) -> dict:
        """资产全文（只读），委托 dashboard.read_asset（含路径穿越校验）。"""
        import dashboard as D
        return D.read_asset(self._resolve(slug), rel)

    def asset_write(self, slug: str, rel: str, text: str) -> dict:
        """受控写入资产：与 dashboard POST /api/asset/ 同一路径穿越校验语义。"""
        base = (self._project_dir(self._resolve(slug)) / "assets").resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise PermissionError(rel) from None
        if not target.is_file():
            raise FileNotFoundError(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, "utf-8")
        return {"path": rel, "size": target.stat().st_size}

    def save_config(self, slug: str, cfg: dict) -> dict:
        """保存项目非敏感配置（geo.json），委托 G.save_config。"""
        G = self._geolib()
        return G.save_config(self._resolve(slug), cfg)

    def write_env(self, updates: dict[str, str]) -> None:
        """写密钥到根 .env（chmod 600），委托 dashboard.write_env。秘密绝不进 QSettings。"""
        import dashboard as D
        D.write_env(updates)

    def publish_info(self, slug: str) -> dict:
        """发布渠道清单 + 记录（只读）：只展示缺失凭证名，不展示凭证值。"""
        import publish as P
        real = self._resolve(slug)
        pubs = []
        for code, spec in P.PUBLISHERS.items():
            cfg = P._cfg(real, code)
            pubs.append({
                "code": code,
                "name": spec["name"],
                "note": spec["note"],
                "market": spec.get("market", "general"),
                "env": spec["env"],
                "missing": P.missing_env(code),  # 凭证变量名，非值
                "cfg": [{"key": k, "hint": h, "value": cfg.get(k, "")}
                        for k, h in spec["cfg"]],
            })
        return {"publishers": pubs, "records": P.records(real)}

    def publish_cfg(self, slug: str, code: str, cfg: dict) -> dict:
        """保存渠道非敏感配置（geo.json publishing 段），键白名单来自 PUBLISHERS。"""
        import publish as P
        real = self._resolve(slug)
        if code not in P.PUBLISHERS:
            raise ValueError(f"未知渠道 {code}")
        keys = {k for k, _ in P.PUBLISHERS[code]["cfg"]}
        G = self._geolib()
        full = G.load_config(real)
        pub = full.setdefault("publishing", {})
        pub[code] = {k: str(v or "").strip() for k, v in (cfg or {}).items() if k in keys}
        G.save_config(real, full)
        return {"ok": True, "code": code}

    def publish_now(self, slug: str, code: str, rel: str, title: str = "") -> dict:
        """逐篇发布（外发动作）：仅由 UI 明确点击 + 二次确认后调用。"""
        import publish as P
        return P.publish(self._resolve(slug), code, rel, title)

    def create_project(self, url: str, name: str, slug: str, market: str, max_pages: int) -> dict:
        """创建项目，委托 dashboard.create_project → CLI.cmd_init；force=False 不覆盖已有项目。"""
        import dashboard as D
        return D.create_project(url, name, slug, market, max_pages)
