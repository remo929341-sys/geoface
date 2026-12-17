"""AppPaths / RuntimePaths 兼容层（GeoLook 桌面版 V1.2.2 方案 9.2）。

把方案 9.1 规定的九类路径集中为唯一真相源，供桌面端、CLI、Worker 共用：

    install_dir     程序安装目录（只读；EXE/Qt DLL/Python 运行时/只读资源）
    resource_dir    只读资源（Schema/图标/字体/默认空模板）
    workspace_root  项目工作区（work/<slug>/业务数据，用户可写）
    user_data_dir   日志/缓存/任务 UI 元数据/诊断包
    config_dir      应用配置与非秘密偏好
    secret_store    秘密存储（API Key/Token，优先凭据管理器）
    jobs_dir        任务记录/锁/任务元数据
    log_dir         日志目录
    temp_dir        迁移暂存/导出临时文件

设计约束（方案 9.2 / 1.2）：
- 纯增量模块，不改动 geolib.ROOT / geolib.WORK / PathResolver 等现有调用方；
- development() 工厂返回的路径与现有 resolver() 完全一致，保证本地现有版本可用；
- installed() 工厂按桌面安装布局分离九类目录；
- 保留 root/work 旧别名，语义与 geolib.ROOT/WORK 一致；
- 安装目录默认只读：write_target() 对落在 install_dir/resource_dir 下的写入请求抛错。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .exceptions import ConfigError
from .paths import resolver


@dataclass(frozen=True)
class AppPaths:
    """九类运行时路径的不可变集合。所有字段均为绝对路径。"""

    install_dir: Path
    resource_dir: Path
    workspace_root: Path
    user_data_dir: Path
    config_dir: Path
    secret_store: Path
    jobs_dir: Path
    log_dir: Path
    temp_dir: Path

    # ---- 旧别名兼容（方案 9.2：保留 geolib.ROOT/WORK 旧语义）----
    @property
    def root(self) -> Path:
        """兼容别名：等价于现有 G.ROOT（开发模式=仓库根，安装模式=安装目录）。"""
        return self.install_dir

    @property
    def work(self) -> Path:
        """兼容别名：等价于现有 G.WORK（项目工作区根）。"""
        return self.workspace_root

    def ensure_dirs(self) -> None:
        """仅在可写目录上创建目录；绝不触碰 install_dir/resource_dir。"""
        for p in (
            self.workspace_root,
            self.user_data_dir,
            self.config_dir,
            self.jobs_dir,
            self.log_dir,
            self.temp_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)

    def is_readonly(self, path: Path | str) -> bool:
        """判断目标路径是否落在只读安装区（安装目录或资源目录）。"""
        p = Path(path).resolve()
        return _is_within(p, self.install_dir.resolve()) or _is_within(
            p, self.resource_dir.resolve()
        )

    def write_target(self, path: Path | str) -> Path:
        """写入前的路径守卫：拒绝把业务数据写进只读安装区。

        方案 9.2：「安装目录只读测试必须通过；任何业务数据写入安装目录均视为失败。」
        """
        p = Path(path).resolve()
        if self.is_readonly(p):
            raise ConfigError(f"拒绝写入只读安装区：{p}")
        return p


def _is_within(path: Path, root: Path) -> bool:
    """path 是否位于 root 之内（含 root 自身）。"""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def development(root: Path | str | None = None) -> AppPaths:
    """开发模式工厂：所有路径沿用现有仓库布局，保证本地现有版本可用。

    - workspace_root = resolver().work（即现有 G.WORK）
    - jobs_dir = root/.jobs（与现有 jobs.py 的 JOBS_DIR 一致）
    - 其余可写目录默认落在 root 下，便于现有代码平滑过渡。
    """
    r = resolver() if root is None else _resolver_for(root)
    base = r.root
    return AppPaths(
        install_dir=base,
        resource_dir=base,
        workspace_root=r.work,
        user_data_dir=base / ".userdata",
        config_dir=base / ".config",
        secret_store=base / ".env",
        jobs_dir=base / ".jobs",
        log_dir=base / "logs",
        temp_dir=base / ".tmp",
    )


def installed(
    install_dir: Path | str,
    workspace_root: Path | str,
    user_data_dir: Path | str | None = None,
) -> AppPaths:
    """桌面安装模式工厂：按方案 9.1 分离九类目录。

    install_dir    只读安装区；resource_dir = install_dir/resources
    workspace_root 用户首次启动选择（可建议 Documents/GeoLookWorkspace）
    user_data_dir  默认 %LOCALAPPDATA%/GeoLook
    """
    inst = Path(install_dir).resolve()
    ws = Path(workspace_root).resolve()
    if user_data_dir is None:
        local = os.environ.get("LOCALAPPDATA")
        udd = Path(local) / "GeoLook" if local else ws / ".userdata"
    else:
        udd = Path(user_data_dir).resolve()
    return AppPaths(
        install_dir=inst,
        resource_dir=inst / "resources",
        workspace_root=ws,
        user_data_dir=udd,
        config_dir=udd / "config",
        secret_store=udd / "secrets",
        jobs_dir=udd / "jobs",
        log_dir=udd / "logs",
        temp_dir=udd / "tmp",
    )


def _resolver_for(root: Path | str):
    """基于显式 root 构造 resolver，不污染全局默认 resolver。"""
    from .paths import PathResolver

    return PathResolver(root)


__all__ = ["AppPaths", "development", "installed"]
