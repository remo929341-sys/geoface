"""发布包敏感扫描（方案 12.3 第3/4条 / 阶段7清单）。

扫描源码、staging、onedir 及最终包解包清单：
  - 文件名 / 扩展名：work 数据、.env、.jobs、db/jsonl、日志、密钥文件等
  - 内容：高熵疑似密钥、用户绝对路径（含中文用户名）、内网 IP
命中项逐条分类：真实凭证 / 用户数据 / 用户路径 / 内网 IP / 疑似密钥（误报需人工分级）。
返回码：0=无阻断命中；5=存在需阻断项（真实凭证/用户数据/user path/内网 IP）。

纯只读扫描：不修改任何文件、不联网、不执行业务代码。
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

# 文件名黑名单（路径片段或精确名）
NAME_PATTERNS = [
    (re.compile(r"(^|/)work/"), "用户工作区数据"),
    (re.compile(r"(^|/)\.env($|/)"), "凭证文件 .env"),
    (re.compile(r"(^|/)\.jobs($|/)"), "任务痕迹 .jobs"),
    (re.compile(r"\.(db|sqlite|sqlite3|jsonl)$", re.I), "数据库/JSONL 数据"),
    (re.compile(r"\.(log)$", re.I), "日志"),
    (re.compile(r"(secret|credential|token|password|apikey|api_key)", re.I), "疑似凭证文件名"),
]
# 内容：真实凭证 / 用户路径 / 内网 IP / 高熵
CONTENT_PATTERNS = [
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "GitHub Token"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "GitHub fine-grained Token"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "OpenAI/api 密钥"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS Access Key"),
    (re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}"), "邮箱地址(需分级)"),
]
# Windows 用户绝对路径：C:\Users\<任意>（中文/英文用户名）
USER_PATH_RE = re.compile(r"[A-Za-z]:\\Users\\[^\s\"'<>|]+", re.I)
# 用户路径的 POSIX 形式（开发机 home）
HOME_PATH_RE = re.compile(r"(/(home|Users)/)[^\s\"'<>|]+")
# 内网 IP（RFC1918）
PRIVATE_IP_RE = re.compile(r"\b(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")
# 高熵字符串赋值（key/token/secret = "长随机串"）
HIGH_ENTROPY_RE = re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[\"']([A-Za-z0-9+/=_\-]{24,})[\"']")


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    freq: dict[str, int] = {}
    for c in s:
        freq[c] = freq.get(c, 0) + 1
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in freq.values())


def scan_dirs(paths: list[Path], allow_posix_examples: bool = True) -> dict:
    findings: list[dict] = []
    scanned = 0
    for root in paths:
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        for f in files:
            scanned += 1
            rel = f.as_posix()
            # 文件名黑名单
            for pat, label in NAME_PATTERNS:
                if pat.search(rel):
                    findings.append({"file": rel, "kind": "name", "label": label, "detail": rel})
            # 内容扫描（仅文本/源码；跳过二进制）
            try:
                head = f.read_bytes()[:512_000]
                if b"\x00" in head[:4096]:
                    continue
                text = head.decode("utf-8", errors="ignore")
            except OSError:
                continue
            for pat, label in CONTENT_PATTERNS:
                for m in pat.finditer(text):
                    if label == "邮箱地址(需分级)":
                        # 邮箱多为文档示例；只记录为提示，不阻断
                        findings.append({"file": rel, "kind": "info", "label": label, "detail": m.group(0)})
                    else:
                        findings.append({"file": rel, "kind": "secret", "label": label, "detail": m.group(0)[:40]})
            for m in USER_PATH_RE.finditer(text):
                findings.append({"file": rel, "kind": "userpath", "label": "Windows 用户绝对路径", "detail": m.group(0)[:80]})
            for m in HOME_PATH_RE.finditer(text):
                findings.append({"file": rel, "kind": "userpath", "label": "开发机 home 路径", "detail": m.group(0)[:80]})
            for m in PRIVATE_IP_RE.finditer(text):
                findings.append({"file": rel, "kind": "privateip", "label": "内网 IP", "detail": m.group(0)})
            for m in HIGH_ENTROPY_RE.finditer(text):
                val = m.group(2)
                if shannon_entropy(val) >= 3.5 and not _looks_like_placeholder(val):
                    findings.append({"file": rel, "kind": "secret", "label": "高熵疑似凭证", "detail": m.group(1) + "=<redacted>"})
    return {"scanned": scanned, "findings": findings}


def _looks_like_placeholder(val: str) -> bool:
    low = val.lower()
    return any(x in low for x in ("your_", "example", "placeholder", "changeme", "dummy", "test", "xxxx", "abc123", "todo"))


def classify(findings: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    blocking = [f for f in findings if f["kind"] in ("secret", "userpath", "privateip") or (f["kind"] == "name" and f["label"] != "疑似凭证文件名")]
    review = [f for f in findings if f not in blocking]
    infos = [f for f in findings if f["kind"] == "info"]
    return blocking, [r for r in review if r not in infos], infos


def render_md(result: dict, targets: list[Path]) -> str:
    blocking, review, infos = classify(result["findings"])
    lines = [
        "# 发布包敏感扫描报告",
        "",
        f"扫描对象：{', '.join(str(p) for p in targets)}",
        f"扫描文件数：{result['scanned']}",
        f"命中总数：{len(result['findings'])}（阻断 {len(blocking)} / 需人工分级 {len(review)} / 提示 {len(infos)}）",
        "",
        "## 阻断项",
        "",
    ]
    if not blocking:
        lines.append("无。")
    else:
        lines.append("| 文件 | 类型 | 标签 | 片段 |")
        lines.append("|---|---|---|---|")
        for f in blocking:
            lines.append(f"| `{f['file']}` | {f['kind']} | {f['label']} | {f['detail']} |")
    lines += ["", "## 需人工分级", ""]
    if not review:
        lines.append("无。")
    else:
        lines.append("| 文件 | 类型 | 标签 | 片段 |")
        lines.append("|---|---|---|---|")
        for f in review[:200]:
            lines.append(f"| `{f['file']}` | {f['kind']} | {f['label']} | {f['detail']} |")
    lines += ["", "## 提示（邮箱等，非阻断）", ""]
    lines.append(f"共 {len(infos)} 条（多为 references/docs 联系邮箱示例，逐条见原始 JSON）。")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", help="待扫描文件或目录（可多个）")
    ap.add_argument("--out", help="扫描报告 markdown 输出路径")
    a = ap.parse_args(argv)
    targets = [Path(p).resolve() for p in a.paths]
    result = scan_dirs(targets)
    blocking, review, infos = classify(result["findings"])
    md = render_md(result, targets)
    if a.out:
        out = Path(a.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
    print(f"扫描 {result['scanned']} 文件；阻断 {len(blocking)} / 分级 {len(review)} / 提示 {len(infos)}")
    for f in blocking[:20]:
        print(f"  [阻断] {f['label']} @ {f['file']}")
    return 5 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
