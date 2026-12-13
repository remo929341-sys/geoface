"""原子存储与哈希工具（V1.2 阶段 2）。

从 geolib.py 收拢 JSON/JSONL 读写与原子替换，新增 hash 工具供证据链使用。
行为与原 geolib 保持一致，确保兼容层切换后现有数据读写无差异。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable

from .exceptions import StorageError


def sha256_file(path: Path | str) -> str:
    """计算文件 SHA256，分块读取以支持大文件。"""
    p = Path(path)
    h = hashlib.sha256()
    try:
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError as e:
        raise StorageError(f"无法读取文件计算哈希：{p}（{e}）") from e
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    """临时文件 + os.replace 原子写，避免中断导致文件损坏。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(text, "utf-8")
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise StorageError(f"写入失败：{path}（{e}）") from e


def write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def read_json(path: Path, default: Any = None, on_corrupt=None) -> Any:
    """读取 JSON；损坏时调用 on_corrupt 回调并返回 default。"""
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text("utf-8"))
    except json.JSONDecodeError:
        if on_corrupt:
            on_corrupt(p)
        return default


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """JSONL 全量覆盖写（兼容原 geolib.write_jsonl 语义）。

    追加式写入应使用 append_jsonl，保证原始证据不可覆盖。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def append_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """追加写入 JSONL——原始样本/证据必须使用此函数，不覆盖历史。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()


def read_jsonl(path: Path) -> list[dict]:
    """按 \n 切分，避免 splitlines 在 U+2028 等处误断行。"""
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text("utf-8").split("\n"):
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out
