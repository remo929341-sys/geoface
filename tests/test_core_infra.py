"""阶段 2 工程基础设施测试：core + repositories + 旧项目兼容。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from core import (
    PathResolver,
    append_jsonl,
    file_lock,
    project_lock,
    read_json,
    read_jsonl,
    sha256_file,
    sha256_text,
    write_json,
    write_jsonl,
)
from core.exceptions import InvalidSlugError, LockTimeout, ProjectNotFoundError
from repositories import (
    LocalAnnotationRepository,
    LocalEvidenceRepository,
    LocalProjectRepository,
    LocalSampleRepository,
    LocalScoreRepository,
)
from repositories.protocols import (
    AnnotationRepository,
    EvidenceRepository,
    ProjectRepository,
    SampleRepository,
    ScoreRepository,
)


class TestStorage(unittest.TestCase):
    def test_atomic_write_json_no_tmp_left(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            write_json(p, {"a": 1})
            self.assertEqual(read_json(p), {"a": 1})
            self.assertEqual(list(Path(d).glob("*.tmp")), [])

    def test_hash_file_and_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_text("hello", "utf-8")
            self.assertEqual(sha256_file(p), sha256_text("hello"))

    def test_append_jsonl_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.jsonl"
            append_jsonl(p, [{"n": 1}])
            append_jsonl(p, [{"n": 2}])
            self.assertEqual([r["n"] for r in read_jsonl(p)], [1, 2])

    def test_read_jsonl_unicode_line_separator(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.jsonl"
            p.write_text('{"t":"a\u2028b"}\n', "utf-8")
            self.assertEqual(read_jsonl(p), [{"t": "a\u2028b"}])

    def test_corrupt_json_returns_default(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.json"
            p.write_text("{bad", "utf-8")
            self.assertEqual(read_json(p, default={}), {})


class TestPathResolver(unittest.TestCase):
    def test_rejects_traversal_slug(self):
        r = PathResolver()
        for bad in ["../etc", "a/b", "", "A B"]:
            with self.assertRaises(InvalidSlugError):
                r.project_dir(bad)

    def test_custom_root(self):
        with tempfile.TemporaryDirectory() as d:
            r = PathResolver(d)
            self.assertEqual(r.project_dir("p1"), Path(d) / "work" / "p1")


class TestCrossPlatformLock(unittest.TestCase):
    def test_file_lock_serializes_threads(self):
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d) / ".lock"
            order = []

            def worker(tag):
                with file_lock(lock, timeout=5):
                    order.append(f"{tag}-in")
                    threading.Event().wait(0.01)
                    order.append(f"{tag}-out")

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            # 每个线程 in 必须紧跟自己的 out（无交叉 = 锁生效）
            for i in range(0, len(order), 2):
                self.assertEqual(order[i].split("-")[0], order[i + 1].split("-")[0])

    @unittest.skipIf(os.name != "nt", "Windows 专属：验证 msvcrt 适配器")
    def test_windows_adapter_is_used(self):
        from core.locking import WindowsLockAdapter, _provider

        self.assertIsInstance(_provider(), WindowsLockAdapter)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".lock"
            with file_lock(p, timeout=5):
                self.assertTrue(p.exists())


class TestRepositories(unittest.TestCase):
    def test_protocol_conformance(self):
        for cls, proto in [
            (LocalProjectRepository, ProjectRepository),
            (LocalSampleRepository, SampleRepository),
            (LocalEvidenceRepository, EvidenceRepository),
            (LocalAnnotationRepository, AnnotationRepository),
            (LocalScoreRepository, ScoreRepository),
        ]:
            self.assertIsInstance(cls(), proto)

    def test_legacy_projects_readable(self):
        root = Path(__file__).parent.parent
        repo = LocalProjectRepository(root)
        self.assertEqual(set(repo.list()), {"cnipa", "nongpinzidian", "sotik"})
        cfg = repo.get("nongpinzidian")
        self.assertEqual(cfg["brand"]["name"], "农品字典")

    def test_legacy_samples_readable(self):
        root = Path(__file__).parent.parent
        repo = LocalSampleRepository(root)
        rows = repo.read_all("nongpinzidian")
        self.assertEqual(len(rows), 110)

    def test_missing_project_raises(self):
        with tempfile.TemporaryDirectory() as d:
            repo = LocalProjectRepository(d)
            with self.assertRaises(ProjectNotFoundError):
                repo.get("nope")


if __name__ == "__main__":
    unittest.main()
