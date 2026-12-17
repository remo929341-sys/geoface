# -*- mode: python ; coding: utf-8 -*-
"""GeoLook 主程序 onedir spec（V1.2.2 阶段7）。

入口 desktop/app.py（QMainWindow + 17 视图 + 单实例守卫）。
排除 WebEngine / Pdf（方案：不引入 WebView）。
datas 纳入只读 Schema / references / 许可，均来自 staging 白名单后的源码，
构建时从仓库根取，绝不打包 work / .env / .jobs / tests。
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
for f in ("README.md", "LICENSE", "requirements.txt"):
    p = REPO / f
    if p.is_file():
        datas.append((str(p), "."))

a = Analysis(
    [str(REPO / "desktop" / "app.py")],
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
        "desktop.facade", "desktop.core_views", "desktop.aux_views",
        "desktop.main_window", "desktop.view_models", "desktop.nav_model",
        "desktop.theme", "desktop.stylesheet",  # UI-F2: theme 新增同源依赖
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6.WebEngine", "PySide6.Pdf", "PySide6.QtWebEngineCore", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GeoLook",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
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
    name="geolook",
)
