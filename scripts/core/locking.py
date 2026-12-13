"""跨平台文件锁（V1.2 阶段 2）。

修复 geolib.py 原实现：Windows 原生 Python 无 fcntl，旧代码在 Windows 上
直接 yield（等于完全不加锁），并发 load-modify-write 会丢数据。

本模块提供统一 LockProvider 接口与两个适配器：
- PosixLockAdapter：fcntl.flock
- WindowsLockAdapter：msvcrt.locking（阻塞重试 + 超时）

带锁超时，避免死锁永久挂起。业务侧只依赖 project_lock(slug) / file_lock(path)。
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .exceptions import LockTimeout
from .paths import project_dir

DEFAULT_TIMEOUT = 15.0


class LockProvider:
    """锁适配器接口。未来服务器阶段可替换为分布式锁实现。"""

    def acquire(self, fh, timeout: float) -> None:
        raise NotImplementedError

    def release(self, fh) -> None:
        raise NotImplementedError


class PosixLockAdapter(LockProvider):
    def __init__(self):
        import fcntl

        self._fcntl = fcntl

    def acquire(self, fh, timeout: float) -> None:
        self._fcntl.flock(fh.fileno(), self._fcntl.LOCK_EX)

    def release(self, fh) -> None:
        self._fcntl.flock(fh.fileno(), self._fcntl.LOCK_UN)


class WindowsLockAdapter(LockProvider):
    """msvcrt.locking 是字节范围锁，对整个文件锁 1 个字节即可。

    LK_LOCK 本身会重试若干次，但不可控；这里用 LK_NBLCK 自行轮询以实现明确超时。
    """

    def __init__(self):
        import msvcrt

        self._msvcrt = msvcrt

    def acquire(self, fh, timeout: float) -> None:
        fh.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                self._msvcrt.locking(fh.fileno(), self._msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise LockTimeout(f"获取文件锁超时（{timeout}s）")
                time.sleep(0.05)

    def release(self, fh) -> None:
        try:
            fh.seek(0)
            self._msvcrt.locking(fh.fileno(), self._msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


def _provider() -> LockProvider:
    return WindowsLockAdapter() if os.name == "nt" else PosixLockAdapter()


@contextmanager
def file_lock(lock_path: Path, timeout: float = DEFAULT_TIMEOUT) -> Iterator[None]:
    """对任意锁文件加排他锁。锁文件不存在会自动创建，不删除。"""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    provider = _provider()
    with lock_path.open("a+b") as fh:
        provider.acquire(fh, timeout)
        try:
            yield
        finally:
            provider.release(fh)


@contextmanager
def project_lock(slug: str, timeout: float = DEFAULT_TIMEOUT) -> Iterator[None]:
    """项目级跨进程锁：load-modify-write 操作必须走它。

    签名与原 geolib.project_lock 保持一致（原只接受 slug），新增 timeout 可选参数。
    """
    d = project_dir(slug)
    d.mkdir(parents=True, exist_ok=True)
    with file_lock(d / ".lock", timeout):
        yield
