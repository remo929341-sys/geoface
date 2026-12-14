"""V1.3 阶段 1：项目查询与标识解析服务（方案 14 章 ProjectService）。

职责严格限定为：项目列表、详情、标识解析和状态查询。
- 复用现有 ProjectRepository，不新建数据读写层（方案 13.1）。
- 标识解析按方案 13.1：project_id / project_code / slug 由统一逻辑处理，无法匹配返回 PROJECT_NOT_FOUND，不猜测项目。
- 现有项目 geo.json 仅含 slug 字段；project_id / project_code 若显式存在则参与匹配，否则按兼容映射视为与 slug 一致（方案 13.1「当前值一致时通过兼容映射保持一致」）。
"""
from __future__ import annotations

from pathlib import Path

from core.exceptions import ProjectNotFoundError
from repositories.local_json import LocalProjectRepository
from repositories.protocols import ProjectRepository


class ProjectServiceError(Exception):
    """ProjectService 无法完成查询时抛出。"""


class ProjectService:
    def __init__(self, repo: ProjectRepository | None = None, root: Path | str | None = None):
        self._repo = repo if repo is not None else LocalProjectRepository(root)

    def list(self) -> list[dict]:
        """项目列表：逐个读取现有 Repository 枚举出的项目。"""
        out = []
        for slug in self._repo.list():
            out.append(self._repo.get(slug))
        return out

    def resolve(self, identifier: str) -> str:
        """把 project_id / project_code / slug 解析为内部稳定标识（当前 = slug）。

        无法匹配时抛 ProjectNotFoundError（PROJEcT_NOT_FOUND 语义），不猜测项目。
        """
        if not identifier:
            raise ProjectNotFoundError("项目标识不能为空")
        for slug in self._repo.list():
            try:
                cfg = self._repo.get(slug)
            except Exception:  # noqa: BLE001 - 单个项目损坏不阻断其它项目解析
                continue
            candidates = {slug, cfg.get("slug"), cfg.get("project_code"), cfg.get("project_id")}
            candidates.discard(None)
            if identifier in candidates:
                return slug
        raise ProjectNotFoundError(f"PROJECT_NOT_FOUND：{identifier}")

    def get(self, identifier: str) -> dict:
        """项目详情。"""
        return self._repo.get(self.resolve(identifier))

    def status(self, identifier: str) -> str:
        """项目状态查询：返回原始状态值，缺失时返回 unknown，不臆造 active。"""
        cfg = self.get(identifier)
        value = cfg.get("status")
        return value if value else "unknown"
