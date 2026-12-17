"""GeoLook Desktop 应用入口（方案 4.2 单实例 / 05 GUI / 14 阶段4）。

职责：构造 QApplication → 单实例守卫（复用阶段2已验证的 msvcrt 文件锁设计，
锁文件只加锁不写内容、PID 独立文件且获锁后才写、释放显式 LK_UNLCK）→
装配 MainWindow → show → 优雅释放锁。不监听 8765，不以端口判断单实例。

CLI: python desktop/app.py [--offscreen] [--project <slug>]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _REPO_ROOT / "scripts"
for _p in (str(_REPO_ROOT), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, str(_p))

from PySide6 import QtWidgets

from desktop.main_window import MainWindow

_LOCK_NAME = ".desktop_single.lock"
_PID_NAME = ".desktop_single.pid"


def runtime_lock_dir() -> Path:
    """单实例锁文件放用户数据目录，不污染安装目录与工作区。

    默认 %LOCALAPPDATA%/GeoLook；测试环境可通过 GELOOK_RUNTIME_DIR 覆盖。
    """
    override = os.environ.get("GELOOK_RUNTIME_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "GeoLook"
    else:
        base = Path.home() / ".geolook"
    base.mkdir(parents=True, exist_ok=True)
    return base


def try_acquire(lock_path: Path, pid_path: Path):
    """返回持锁文件句柄；None 表示已有实例在运行。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+b")
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # 只锁首字节，不写
        except OSError:
            f.close()
            return None
        pid_path.write_text(str(os.getpid()), encoding="ascii")  # 获锁后才写 PID
        return f
    return f  # POSIX 上由平台单例策略处理；锁文件语义一致


def release_lock(f, pid_path: Path) -> None:
    if f is not None:
        if os.name == "nt":
            import msvcrt
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                f.close()
        else:
            f.close()
    try:
        pid_path.unlink()
    except FileNotFoundError:
        pass


def _dispatch_frozen_task(task: dict) -> int:
    """把 frozen Worker 载荷交给既有 geo.py CLI 分派，不复制任何业务逻辑。

    task = {"action": str|None, "argv": [str, ...]}；构造 sys.argv = [geo, action, *argv]
    后调用 geo.main()（内部 argparse 分派到既有 cmd_*）。main() 正常返回视为 0；
    argparse 的 SystemExit.code 作为退出码（0/1/2）。绝不新建任务/评分/Repository。
    """
    import geo  # scripts/ 已在 sys.path（见文件头）；延迟导入，非任务路径不加载业务模块

    tail = [str(x) for x in task.get("argv", [])]
    action = task.get("action")
    saved = sys.argv
    sys.argv = ["geo"] + ([str(action)] if action else []) + tail
    try:
        try:
            geo.main()  # 既有 argparse 分派；成功返回 None
            return 0
        except SystemExit as e:
            code = e.code
            if code is None:
                return 0
            return code if isinstance(code, int) else 1
    finally:
        sys.argv = saved


def _try_frozen_task(argv: list[str]) -> int | None:
    """探测 frozen 任务载荷；命中则分派并返回退出码，否则返回 None 继续 GUI。

    放在单实例锁与 QApplication 之前：Worker 子任务以 --_geolook-task 启动，
    不应受单实例锁影响（否则与桌面主进程互斥），也不应构造 GUI。
    """
    from core.worker_protocol import decode_task_argv, is_frozen

    if not is_frozen():
        return None
    task = decode_task_argv(argv)
    if task is None:
        return None
    return _dispatch_frozen_task(task)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # frozen Worker 载荷分派（方案 8.1，阶段 3 遗留修复）：先于单实例锁与 GUI。
    frozen_code = _try_frozen_task(argv)
    if frozen_code is not None:
        return frozen_code

    offscreen = "--offscreen" in argv
    if offscreen:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    d = runtime_lock_dir()
    lock_f = try_acquire(d / _LOCK_NAME, d / _PID_NAME)
    if lock_f is None:
        # 单实例：已有窗口在运行。本版本提示后退出；"激活现有窗口"属后续增强，
        # 不以端口占用判断，符合方案 4.2 / 13.2。
        print("GeoLook 已在运行（单实例锁生效）", file=sys.stderr)
        return 2

    try:
        app = QtWidgets.QApplication(argv)
        win = MainWindow()
        win.show()
        return app.exec()
    finally:
        release_lock(lock_f, d / _PID_NAME)


if __name__ == "__main__":
    sys.exit(main())
