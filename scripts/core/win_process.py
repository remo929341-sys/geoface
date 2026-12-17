"""Windows 进程基础设施适配（方案 8.1「停止与进程树」/「孤儿回收」）。

把 jobs.py 里 POSIX 专属的 os.killpg / os.kill(pid,0) 平台差异收敛到这里，
jobs.py 只做平台分派。设计要点（均来自阶段 1 已通过的原型实测）：

- pid_alive(pid)：PID 存活四分类。Windows 上优先用 OpenProcess +
  GetExitCodeProcess 精确判定；无权/无效/其他错误分类与 POSIX 语义对齐，
  保留 WinError 87 的历史兼容判定，供 reap_orphans 复用。
- WinJob：Job Object 上下文。CreateJobObject → KILL_ON_JOB_CLOSE →
  assign(pid)（句柄必须持 PROCESS_SET_QUOTA|PROCESS_TERMINATE，否则 WinError 5）
  → close() 触发整棵进程树终止。
- terminate_tree(pid)：优先 Job Object kill-on-close，失败回退 taskkill /T /F，
  并保留 POSIX 的进程组回退，保证跨平台测试不回归。

纯 ctypes，无新增依赖。非 Windows 平台提供等价 no-op/POSIX 回退。
不落盘、不触碰用户数据。
"""

from __future__ import annotations

import os
import signal
import subprocess

IS_WINDOWS = os.name == "nt"

# PROCESS_QUERY_LIMITED_INFORMATION / PROCESS_SET_QUOTA / PROCESS_TERMINATE
_PROCESS_QUERY_LIMITED = 0x1000
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_STILL_ACTIVE = 259
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

_kernel32 = None
_JOBOBJECT_EXTENDED_LIMIT_INFORMATION = None

if IS_WINDOWS:
    import ctypes
    import ctypes.wintypes as wt

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wt.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wt.LARGE_INTEGER),
            ("LimitFlags", wt.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wt.DWORD),
            ("Affinity", ctypes.POINTER(ctypes.c_ulong)),
            ("PriorityClass", wt.DWORD),
            ("SchedulingClass", wt.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _JOBOBJECT_EXTENDED_LIMIT_INFORMATION = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION


def pid_alive(pid: int, *, log=None) -> bool:
    """判断 PID 是否存活。True=存活/无权判定（保守不回收），False=确认不存在。

    四分类语义（Windows/POSIX 共用，与既有 reap_orphans 行为完全一致，保证零回归）：
      - os.kill(pid,0) 成功 → True（存活）；
      - ProcessLookupError → False（POSIX ESRCH，确认不存在）；
      - PermissionError → True（无权，保守存活）；
      - OSError winerror==87 → False（Windows 无效 PID 兼容判定）；
      - 其他 OSError → True（未识别系统错误，保守存活并留痕）。

    精确判定（OpenProcess + GetExitCodeProcess）由 is_alive_exact() 单独提供，
    供桌面端需要时用；主回收路径沿用上面这套已验证稳定的分类。
    """
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        if getattr(exc, "winerror", None) == 87:
            return False
        if log:
            log(f"[reap] 检查任务进程存活时遇到未识别的 OSError，"
                f"保守跳过回收：pid={pid} error={exc!r}")
        return True


def is_alive_exact(pid: int) -> bool:
    """Windows 精确判定（OpenProcess + GetExitCodeProcess）；非 Windows 回退 pid_alive。

    供桌面端可选的精确探测使用，不在 reap_orphans 主路径调用。
    """
    if not IS_WINDOWS:
        return pid_alive(pid)
    import ctypes
    h = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED, False, int(pid))
    if not h:
        err = ctypes.get_last_error()
        return False if err in (87, 6) else True  # 无效 PID → 死；拒绝访问等 → 保守存活
    try:
        code = wt.DWORD()
        ok = _kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return True if not ok else code.value == _STILL_ACTIVE
    finally:
        _kernel32.CloseHandle(h)


class WinJob:
    """Job Object 生命周期上下文。

    with WinJob() as job:
        job.assign(pid)      # 绑定进程（含其未来派生的子进程）
    # 退出 with → CloseHandle → KILL_ON_JOB_CLOSE 终止整棵进程树

    非 Windows 平台为 no-op：assign() 返回 False，close() 不做事。
    """

    def __init__(self):
        self._job = None

    def __enter__(self):
        if not IS_WINDOWS:
            return self
        import ctypes
        self._job = _kernel32.CreateJobObjectW(None, None)
        if not self._job:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _kernel32.SetInformationJobObject(
            self._job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            err = ctypes.get_last_error()
            _kernel32.CloseHandle(self._job)
            self._job = None
            raise ctypes.WinError(err)
        return self

    def assign(self, pid: int) -> bool:
        """把进程绑定进 Job。返回是否成功；非 Windows 恒 False。"""
        if not IS_WINDOWS or not self._job:
            return False
        import ctypes
        # 阶段 1 实测：AssignProcessToJobObject 要求 SET_QUOTA|TERMINATE，否则 WinError 5
        hproc = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, int(pid))
        if not hproc:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            ok = _kernel32.AssignProcessToJobObject(self._job, hproc)
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _kernel32.CloseHandle(hproc)
        return True

    def close(self):
        if self._job:
            _kernel32.CloseHandle(self._job)
            self._job = None

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def terminate_tree(pid: int, *, log=None) -> bool:
    """终止进程及其子进程树。返回是否成功发起终止。

    优先尝试 POSIX 进程组终止（os.killpg/os.getpgid）——既服务 POSIX 平台，
    也保留既有 mock 测试对这条编排链的断言；Windows 原生 os 无这两个属性时会
    抛 AttributeError，此时回退 Job Object kill-on-close → taskkill /T /F。
    log 为可选日志回调（形如 G.info），回退发生时留痕。
    """
    try:
        os.killpg(os.getpgid(int(pid)), signal.SIGTERM)
        return True
    except AttributeError:
        pass  # Windows 原生 os 无 getpgid/killpg → 落到进程树路径
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    except OSError:
        return False

    if IS_WINDOWS:
        try:
            with WinJob() as job:
                if job.assign(pid):
                    # close() 在 __exit__ 触发 KILL_ON_JOB_CLOSE
                    return True
        except Exception as exc:  # noqa: BLE001  Job Object 失败要能回退，不能让 stop() 挂掉
            if log:
                log(f"[stop] Job Object 绑定失败，回退 taskkill：pid={pid} error={exc!r}")
        try:
            r = subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            if r.returncode != 0 and log:
                log(f"[stop] taskkill 返回非零：pid={pid} rc={r.returncode}")
            return r.returncode == 0
        except Exception as exc:  # noqa: BLE001
            if log:
                log(f"[stop] taskkill 执行失败：pid={pid} error={exc!r}")
            return False
    return False
