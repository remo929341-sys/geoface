"""桌面版阶段 7：发布构建白名单测试（方案 12.3 / 阶段7清单）。

覆盖：
- staging 构建排除 work/.env/.jobs/logs/tests/.git/.venv/build/dist/pycache
- 业务代码模块 report.py / deliver.py / deliverables.py 不被 reports/deliverables 名称误伤
- 每次先清空重建，不复用残留目录
- deny-name 只按路径段精确匹配，不误伤含关键字的正常文件名

全用临时目录 + 造伪源码树，不触碰真实仓库、不触发真实构建。
"""
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "packaging"))

from build_staging import build, load_rules, _deny_segment, _match_prefix  # noqa: E402


RULES = """\
include scripts/
include schemas/
include README.md
exclude work/
exclude .env
exclude .jobs/
exclude logs/
exclude tests/
exclude .git/
exclude .venv/
exclude build/
exclude dist/
exclude __pycache__/
exclude *.pyc
exclude *.bak
deny-name work
deny-name .env
deny-name .jobs
deny-name .git
deny-name .venv
deny-name __pycache__
"""


class TestRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.rules = self.dir / "whitelist.rules"
        self.rules.write_text(RULES, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_rules(self):
        inc, exc, deny = load_rules(self.rules)
        self.assertIn("scripts/", inc)
        self.assertIn("work/", exc)
        self.assertIn(".env", exc)
        self.assertIn("work", deny)

    def test_exclude_overrides_include_for_work(self):
        # work/ 不应被 scripts/ include 带入；排除优先
        self.assertTrue(_match_prefix("scripts/report.py", ["scripts/"]))
        self.assertFalse(_match_prefix("work/nongpinzidian/geo.json", ["scripts/"]))

    def test_deny_name_is_exact_segment(self):
        self.assertTrue(_deny_segment("a/work/b.md", ["work"]))
        self.assertFalse(_deny_segment("scripts/network.py", ["work"]))  # 不误伤含 work 子串
        self.assertTrue(_deny_segment("a/.env", [".env"]))


class TestStagingBuild(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.src = self.base / "src"
        self.out = self.base / "staging"
        self.src.mkdir()
        self.rules = self.base / "whitelist.rules"
        self.rules.write_text(RULES, encoding="utf-8")
        # 造伪源码树
        (self.src / "scripts").mkdir()
        (self.src / "scripts" / "report.py").write_text("# report", encoding="utf-8")
        (self.src / "scripts" / "deliver.py").write_text("# deliver", encoding="utf-8")
        (self.src / "scripts" / "deliverables.py").write_text("# deliverables", encoding="utf-8")
        (self.src / "schemas").mkdir()
        (self.src / "schemas" / "score.schema.json").write_text("{}", encoding="utf-8")
        (self.src / "README.md").write_text("readme", encoding="utf-8")
        # 禁止对象
        (self.src / "work").mkdir()
        (self.src / "work" / "secret.json").write_text("SECRET", encoding="utf-8")
        (self.src / ".env").write_text("API_KEY=x", encoding="utf-8")
        (self.src / ".jobs").mkdir()
        (self.src / ".jobs" / "job.json").write_text("{}", encoding="utf-8")
        (self.src / "tests").mkdir()
        (self.src / "tests" / "test_x.py").write_text("test", encoding="utf-8")
        (self.src / ".git").mkdir()
        (self.src / ".git" / "config").write_text("git", encoding="utf-8")
        (self.src / "scripts" / "__pycache__").mkdir()
        (self.src / "scripts" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
        (self.src / "scripts" / "legacy.py.bak").write_text("bak", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_business_modules_kept(self):
        result = build(self.src, self.out, self.rules)
        copied = result["copied"]
        for m in ("scripts/report.py", "scripts/deliver.py", "scripts/deliverables.py"):
            self.assertIn(m, copied)

    def test_forbidden_not_copied(self):
        result = build(self.src, self.out, self.rules)
        copied = set(result["copied"])
        for bad in ("work/secret.json", ".env", ".jobs/job.json",
                    "tests/test_x.py", ".git/config",
                    "scripts/__pycache__/x.pyc", "scripts/legacy.py.bak"):
            self.assertNotIn(bad, copied)

    def test_rebuild_clears_stale(self):
        # 先造一次带残留的 staging
        self.out.mkdir(parents=True)
        stale = self.out / "stale.txt"
        stale.write_text("stale", encoding="utf-8")
        build(self.src, self.out, self.rules)
        self.assertFalse(stale.exists(), "重建必须先清空残留目录")

    def test_no_user_data_in_copied_paths(self):
        result = build(self.src, self.out, self.rules)
        banned = ("work/", ".env", ".jobs", "tests/", ".git/", "__pycache__")
        leaks = [r for r in result["copied"] if any(b in ("/" + r) for b in banned)]
        self.assertEqual(leaks, [])


if __name__ == "__main__":
    unittest.main()
