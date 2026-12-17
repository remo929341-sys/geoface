# -*- mode: python ; coding: utf-8 -*-
"""GeoLook frozen Worker onedir spec（V1.2.2 阶段7 / 方案 8.1）。

说明：阶段 1/3 已确立两条 frozen 任务路线，二者均保留为候选，
本 spec 对应“独立 worker.exe + 载荷参数”路线（便于 CLI 侧直接调度）：
  - 入口 scripts/geo.py，接受 action 与其参数（worker_protocol 载荷由入口侧 decode 后传入）。
  - 与主程序同批构建；主程序 exe 亦可经 --_geolook-task 载荷分派（入口接入属阶段3遗留，
    见阶段7报告阻断项，不在本清单边界内自行修改）。

排除 PySide6（Worker 为无界面 CLI，不加载 Qt）。
"""
from pathlib import Path

REPO = Path(SPECPATH).resolve().parents[0]  # SPECPATH=packaging/ 目录，其父级=仓库根
SRC = str(REPO)
SCRIPTS = str(REPO / "scripts")

datas = []
for rel in ("schemas", "references"):
    d = REPO / rel
    if d.is_dir():
        datas.append((str(d), rel))

a = Analysis(
    [str(REPO / "scripts" / "geo.py")],
    pathex=[SRC, SCRIPTS],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "geolib", "dashboard", "analytics", "report", "publish", "verify",
        "jobs", "sample", "audit", "crawl", "generate", "blueprint",
        "expand", "benchmark", "tasks", "deliver", "deliverables",
        "core", "core.app_paths", "core.win_process", "core.worker_protocol",
        "services", "repositories", "scoring", "llm", "analyzers",
        "migrations", "compat", "evaluation", "experiments",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="geolook_worker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="geolook_worker",
)
