"""桌面版阶段 2：AppPaths 路径隔离测试（方案 9.1 / 9.2）。

覆盖：
- development() 与现有 resolver() 完全兼容（保证本地现有版本可用）
- installed() 九类目录分离且互不重叠
- 安装目录只读守卫（写入安装区必须失败）
- 旧工作区只读探测（只读识别，不自动移动/覆盖/改写）
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from core.app_paths import AppPaths, development, installed
from core.exceptions import ConfigError
from core.paths import resolver


class TestDevelopmentCompat(unittest.TestCase):
    """development() 必须与现有 G.ROOT / G.WORK 语义一致。"""

    def test_matches_existing_resolver(self):
        r = resolver()
        p = development()
        self.assertEqual(p.root.resolve(), r.root.resolve())
        self.assertEqual(p.work.resolve(), r.work.resolve())
        self.assertEqual(p.workspace_root.resolve(), r.work.resolve())

    def test_jobs_dir_matches_legacy(self):
        p = development()
        # 现有 jobs.py: JOBS_DIR = G.ROOT / ".jobs"
        self.assertEqual(p.jobs_dir.resolve(), (p.root / ".jobs").resolve())

    def test_old_aliases(self):
        p = development()
        self.assertEqual(p.root, p.install_dir)
        self.assertEqual(p.work, p.workspace_root)


class TestInstalledSeparation(unittest.TestCase):
    """installed() 九类目录必须分离，工作区不落在安装区内。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.inst = self.base / "Program Files" / "GeoLook"
        self.ws = self.base / "Workspace"
        self.udd = self.base / "LocalAppData" / "GeoLook"
        self.p = installed(self.inst, self.ws, user_data_dir=self.udd)

    def tearDown(self):
        self.tmp.cleanup()

    def test_nine_fields_present(self):
        for name in (
            "install_dir", "resource_dir", "workspace_root", "user_data_dir",
            "config_dir", "secret_store", "jobs_dir", "log_dir", "temp_dir",
        ):
            self.assertTrue(hasattr(self.p, name), name)
            self.assertTrue(getattr(self.p, name).is_absolute(), name)

    def test_workspace_outside_install(self):
        self.assertFalse(_within(self.p.workspace_root, self.p.install_dir))
        self.assertFalse(_within(self.p.workspace_root, self.p.resource_dir))

    def test_user_data_dirs_under_user_data(self):
        for p in (self.p.config_dir, self.p.jobs_dir, self.p.log_dir, self.p.temp_dir):
            self.assertTrue(_within(p, self.p.user_data_dir), str(p))

    def test_secret_store_not_in_config(self):
        # 秘密存储独立，不与普通偏好目录混放
        self.assertNotEqual(self.p.secret_store, self.p.config_dir)

    def test_ensure_dirs_skips_readonly(self):
        self.p.ensure_dirs()
        self.assertFalse(self.p.install_dir.exists())
        self.assertFalse(self.p.resource_dir.exists())
        self.assertTrue(self.p.workspace_root.exists())
        self.assertTrue(self.p.jobs_dir.exists())


class TestReadonlyGuard(unittest.TestCase):
    """安装目录只读：写入安装区必须失败。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.p = installed(
            self.base / "install", self.base / "ws", user_data_dir=self.base / "udd"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_into_install_rejected(self):
        with self.assertRaises(ConfigError):
            self.p.write_target(self.p.install_dir / "geo.py")

    def test_write_into_resource_rejected(self):
        with self.assertRaises(ConfigError):
            self.p.write_target(self.p.resource_dir / "schema.json")

    def test_is_readonly(self):
        self.assertTrue(self.p.is_readonly(self.p.install_dir / "x"))
        self.assertTrue(self.p.is_readonly(self.p.resource_dir / "x"))
        self.assertFalse(self.p.is_readonly(self.p.workspace_root / "x"))

    def test_write_to_workspace_allowed(self):
        target = self.p.write_target(self.p.workspace_root / "ok.json")
        self.assertFalse(self.p.is_readonly(target))


class TestOldWorkspaceReadOnlyProbe(unittest.TestCase):
    """旧工作区只读探测：识别 geo.json / work/<slug> / .jobs / .env，不改写。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe_readonly(self):
        (self.base / "geo.json").write_text("{}", encoding="utf-8")
        (self.base / "work" / "demo").mkdir(parents=True)
        (self.base / ".jobs").mkdir()
        (self.base / ".env").write_text("K=V", encoding="utf-8")
        before = {str(p): p.stat().st_mtime_ns for p in self.base.rglob("*") if p.is_file()}
        found = probe_old_workspace(self.base)
        self.assertTrue(found["geo_json"])
        self.assertTrue(found["work_dir"])
        self.assertTrue(found["jobs_dir"])
        self.assertTrue(found["env"])
        after = {str(p): p.stat().st_mtime_ns for p in self.base.rglob("*") if p.is_file()}
        self.assertEqual(before, after, "探测不应改写任何文件")

    def test_probe_empty(self):
        found = probe_old_workspace(self.base)
        self.assertFalse(any(found.values()))


def _within(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def probe_old_workspace(path: Path | str) -> dict:
    """只读探测旧工作区结构；不移动、不覆盖、不改写。"""
    root = Path(path)
    return {
        "geo_json": (root / "geo.json").is_file(),
        "work_dir": (root / "work").is_dir(),
        "jobs_dir": (root / ".jobs").is_dir(),
        "env": (root / ".env").is_file(),
    }


if __name__ == "__main__":
    unittest.main()
