"""Workspace 与路径解析：全项目唯一的路径真相源（V1.2 阶段 2）。

约束：
- 路径处理统一用 pathlib，禁止硬编码盘符、斜杠和用户主目录。
- 业务代码不再自行拼接工作目录，改用 PathResolver。
- 保留 geolib.ROOT / geolib.WORK 兼容别名，现有调用方无需改动。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .exceptions import InvalidSlugError

SLUG_OK = re.compile(r"^[a-z0-9一-鿿][a-z0-9一-鿿-]{0,47}$")


class PathResolver:
    """把根目录与项目标识解析为稳定路径。

    root 默认取环境变量 GEOLOOK_ROOT，否则取脚本所在项目的上一级目录。
    这样同一套代码可在本地、CI 或未来服务器目录布局下工作。
    """

    def __init__(self, root: Path | str | None = None):
        if root is None:
            root = os.environ.get("GEOLOOK_ROOT")
        self.root = Path(root).resolve() if root else Path(__file__).resolve().parents[2]
        self.work = self.root / "work"

    def check_slug(self, slug: str) -> str:
        if not SLUG_OK.match(slug or ""):
            raise InvalidSlugError(f"非法项目标识：{slug!r}")
        return slug

    def project_dir(self, slug: str) -> Path:
        return self.work / self.check_slug(slug)

    def project_file(self, slug: str, rel: str) -> Path:
        return self.project_dir(slug) / rel

    def schema_path(self, name: str) -> Path:
        return self.root / "schemas" / name


_default: PathResolver | None = None


def resolver() -> PathResolver:
    global _default
    if _default is None:
        _default = PathResolver()
    return _default


def configure(root: Path | str | None = None) -> PathResolver:
    """显式设置默认 resolver（测试与未来服务器模式可替换根目录）。"""
    global _default
    _default = PathResolver(root)
    return _default


def project_dir(slug: str) -> Path:
    return resolver().project_dir(slug)
