"""冻结安全的 Worker 子任务入口协议（方案 8.1「启动 Worker」/ 8.2）。

问题：PyInstaller frozen 后 sys.executable 是 App.exe，不能再当 Python 解释器
去执行 geo.py。解决：统一入口协议——
  - 源码模式：cmd = [sys.executable, "-u", geo.py, action, ...]（与现状完全一致）
  - frozen 模式：cmd = [App.exe, "--_geolook-task", <base64 JSON 载荷>]
    由桌面入口探测该标志 → decode_task_argv 还原 → 调既有 CLI 分派执行，
    不复制任何业务逻辑。

本模块只做"协议封装/解析"，不改 ACTIONS 白名单、不复制任务分派逻辑。
纯标准库，无新增依赖、不落盘。
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

TASK_FLAG = "--_geolook-task"

_GEO_PY = Path(__file__).resolve().parents[1] / "geo.py"  # scripts/core/ -> scripts/geo.py


def is_frozen() -> bool:
    """是否运行在 PyInstaller（或其他冻结器）打包后的可执行文件中。"""
    return bool(getattr(sys, "frozen", False))


def worker_argv(action: str, params: dict | list | None = None,
                app_exe: str | os.PathLike | None = None) -> list[str]:
    """构造子任务 cmd。

    params：dict 时按 flag 展开（与 jobs.py 的白名单参数语义一致，调用方应先过滤）；
            list 时视为已展开的 argv 片段，原样拼接。
    源码模式返回 [python, -u, geo.py, action, ...]；
    frozen 模式返回 [exe, --_geolook-task, payload]，payload 为 base64(JSON)。
    """
    tail = _expand(params)
    if is_frozen():
        payload = _encode({"action": action, "argv": tail})
        return [str(app_exe or sys.executable), TASK_FLAG, payload]
    return [sys.executable, "-u", str(_GEO_PY), action, *tail]


def remap_for_frozen(cmd: list[str], app_exe: str | os.PathLike | None = None) -> list[str]:
    """把已构造好的源码模式 cmd 重映射为 frozen 入口协议。

    供 jobs.py 最小接入：白名单参数循环仍留在 jobs.py（不复制业务逻辑），
    仅在 frozen 时把 [python,-u,geo.py,action,...] 换成 [exe,--_geolook-task,payload]。
    非 frozen 时原样返回 cmd。
    """
    if not is_frozen():
        return list(cmd)
    # cmd 形如 [python, -u, geo.py, action, ...]；第 4 项起为 action 与其参数
    if len(cmd) < 4:
        return [str(app_exe or sys.executable), TASK_FLAG, _encode({"argv": list(cmd)})]
    payload = _encode({"action": cmd[3], "argv": list(cmd[4:])})
    return [str(app_exe or sys.executable), TASK_FLAG, payload]


def decode_task_argv(argv: list[str]) -> dict | None:
    """解析 frozen 入口的任务载荷；不是任务入口时返回 None。

    返回 {"action": str|None, "argv": list[str]}。调用方拿到后应分派到既有
    CLI action 处理函数，本模块不执行任何业务逻辑。载荷损坏时返回 None，
    由调用方决定报错方式（不吞异常、不静默成功）。
    """
    argv = list(argv)
    if TASK_FLAG not in argv:
        return None
    i = argv.index(TASK_FLAG)
    if i + 1 >= len(argv):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(argv[i + 1].encode("ascii")))
    except Exception:  # noqa: BLE001  载荷损坏要由调用方明确处理，这里返回 None
        return None
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    tail = data.get("argv", [])
    if action is not None and not isinstance(action, str):
        return None
    if not isinstance(tail, list) or not all(isinstance(x, str) for x in tail):
        return None
    return {"action": action, "argv": list(tail)}


def run_frozen_task(argv: list[str], cli_dispatch) -> int | None:
    """frozen 入口分派辅助：解析载荷后交给注入的既有 CLI 分派函数。

    cli_dispatch(action: str|None, argv: list[str]) -> int：由桌面入口注入，
    内部调用既有 geo.py 的 action 处理，不在本模块复制任何业务逻辑。
    非任务入口返回 None；载荷损坏抛 ValueError（不静默成功）。
    """
    if TASK_FLAG not in list(argv):
        return None
    task = decode_task_argv(argv)
    if task is None:
        raise ValueError("frozen worker 任务载荷损坏或格式不合法")
    return cli_dispatch(task["action"], task["argv"])


def _expand(params: dict | list | None) -> list[str]:
    if not params:
        return []
    if isinstance(params, list):
        return [str(x) for x in params]
    out: list[str] = []
    for key, value in params.items():
        flag = key if str(key).startswith("--") else "--" + str(key)
        out.append(flag)
        if value not in (None, "", [], False):
            if isinstance(value, (list, tuple)):
                out += [str(x) for x in value]
            else:
                out.append(str(value))
    return out


def _encode(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")
