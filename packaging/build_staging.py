"""独立干净 staging 构建器（方案 12.3 第1/2条 / 阶段7清单）。

职责：从冻结源码仓库按 whitelist.rules 精确拷贝运行所需文件到独立 staging，
每次先清空重建，不复用残留目录。不复制 work/、.env、.jobs、tests、.git、.venv、
build/dist 等任何用户数据或个人痕迹。

纯构建脚本：不 import 业务模块、不触发联网、不执行 CLI 动作、不写业务数据。

用法：
  python packaging/build_staging.py --source D:/geolook-main \
      --out evidence/phase7/staging --rules packaging/whitelist.rules
"""

from __future__ import annotations

import argparse
import fnmatch
import shutil
import sys
from pathlib import Path


def load_rules(path: Path):
    includes, excludes, deny_names = [], [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        kind, val = parts[0], parts[1].strip()
        if kind == "include":
            includes.append(val)
        elif kind == "exclude":
            excludes.append(val)
        elif kind == "deny-name":
            deny_names.append(val)
    return includes, excludes, deny_names


def _match_prefix(rel: str, rules: list[str]) -> bool:
    """rel 为 '/' 分隔相对路径；规则为路径前缀或 glob。"""
    for r in rules:
        r = r.replace("\\", "/").rstrip("/")
        if r.endswith("/"):
            r = r[:-1]
        if "/" in r or r in ("README.md", "LICENSE", "requirements.txt"):
            # 目录前缀或精确文件/含路径规则
            if rel == r or rel.startswith(r + "/") or fnmatch.fnmatch(rel, r):
                return True
        else:
            # 无斜杠的单段：匹配任意层级同名段
            segs = rel.split("/")
            if r in segs or fnmatch.fnmatch(Path(rel).name, r):
                return True
    return False


def _deny_segment(rel: str, deny_names: list[str]) -> bool:
    segs = rel.split("/")
    for name in deny_names:
        if name in segs:
            return True
    return False


def build(source: Path, out: Path, rules_path: Path) -> dict:
    if not source.is_dir():
        raise SystemExit(f"源码目录不存在：{source}")
    includes, excludes, deny_names = load_rules(rules_path)

    # 每次先清空重建，不复用残留目录（方案 12.3 第1条）
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    copied: list[str] = []
    skipped_deny: list[str] = []
    # 先按 include 收集候选根，再逐文件判定（精确路径优先，exclude 覆盖 include）
    candidates: list[Path] = []
    for inc in includes:
        inc = inc.replace("\\", "/").rstrip("/")
        p = source / inc
        if p.is_file():
            candidates.append(p)
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    candidates.append(f)

    for f in sorted(candidates):
        rel = f.relative_to(source).as_posix()
        if _match_prefix(rel, excludes) or _deny_segment(rel, deny_names):
            skipped_deny.append(rel)
            continue
        if "__pycache__" in rel.split("/") or f.suffix == ".pyc":
            skipped_deny.append(rel)
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
        copied.append(rel)

    return {
        "source": str(source),
        "out": str(out),
        "rules": str(rules_path),
        "copied": copied,
        "skipped": skipped_deny,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rules", required=True)
    a = ap.parse_args(argv)
    result = build(Path(a.source).resolve(), Path(a.out).resolve(), Path(a.rules).resolve())
    copied = result["copied"]
    print(f"staging 拷贝完成：{len(copied)} 文件")
    print(f"排除（含 deny-name / exclude / pycache）：{len(result['skipped'])} 项")
    # 阻断自检：任何用户数据/凭证片段不得出现在 copied
    banned = ("work/", ".env", ".jobs", "tests/", ".git/", ".venv", "logs/")
    leaks = [r for r in copied if any(b in ("/" + r) for b in banned)]
    if leaks:
        print("阻断：staging 命中禁止片段：", file=sys.stderr)
        for r in leaks:
            print("  " + r, file=sys.stderr)
        return 3
    # 业务代码模块保留自检（名称消歧）
    must_have = ["scripts/report.py", "scripts/deliver.py", "scripts/deliverables.py"]
    missing = [m for m in must_have if m not in copied]
    if missing:
        print("阻断：业务代码模块被误伤：", file=sys.stderr)
        for m in missing:
            print("  " + m, file=sys.stderr)
        return 4
    print("自检通过：无用户数据/凭证泄漏；report.py/deliver.py/deliverables.py 业务模块保留")
    return 0


if __name__ == "__main__":
    sys.exit(main())
