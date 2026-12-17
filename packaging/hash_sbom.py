"""发布候选逐文件 SHA-256 / 大小 / SBOM 生成器（方案 12.3 第5条 / 阶段7清单）。

对给定目录/文件生成：
  - filelist_sha256.csv：逐文件 sha256 + 字节数 + 相对路径
  - sbom.json：Python 解释器版本、第三方依赖（requirements.txt 声明 + 实际 importlib.metadata 版本）、
    平台、文件计数与总大小、时间戳
纯只读（只写输出文件），不联网、不执行业务代码。

用法：
  python packaging/hash_sbom.py --paths evidence/phase7/dist/geolook ... \
      --out evidence/phase7 --label pre_setup
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata as md
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(paths: list[Path]) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for root in paths:
        if not root.exists():
            continue
        if root.is_file():
            out.append((root.name, root))
        else:
            for f in sorted(root.rglob("*")):
                if f.is_file():
                    rel = f"{root.name}/{f.relative_to(root).as_posix()}"
                    out.append((rel, f))
    return out


def declared_requirements(source: Path) -> list[str]:
    req = source / "requirements.txt"
    if not req.exists():
        return []
    return [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def installed_versions(names: list[str]) -> dict[str, str]:
    result = {}
    for base in ("requests", "beautifulsoup4", "lxml", "pytest", "PySide6", "PyInstaller"):
        try:
            result[base] = md.version(base)
        except md.PackageNotFoundError:
            result[base] = "not-installed"
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", nargs="+", required=True)
    ap.add_argument("--source", default=".")
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="candidate")
    a = ap.parse_args(argv)
    out_dir = Path(a.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    source = Path(a.source).resolve()
    paths = [Path(p).resolve() for p in a.paths]

    entries = collect(paths)
    csv_path = out_dir / f"filelist_sha256_{a.label}.csv"
    total = 0
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["relative_path", "size_bytes", "sha256"])
        for rel, p in entries:
            size = p.stat().st_size
            total += size
            w.writerow([rel, size, sha256_file(p)])

    sbom = {
        "label": a.label,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "declared_requirements": declared_requirements(source),
        "installed_versions": installed_versions([]),
        "artifacts": [str(p) for p in paths],
        "file_count": len(entries),
        "total_bytes": total,
    }
    sbom_path = out_dir / f"sbom_{a.label}.json"
    sbom_path.write_text(json.dumps(sbom, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"哈希清单：{csv_path}（{len(entries)} 文件，{total} 字节）")
    print(f"SBOM：{sbom_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
