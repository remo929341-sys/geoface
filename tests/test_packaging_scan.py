"""桌面版阶段 7：发布包敏感扫描测试（方案 12.3 / 阶段7清单）。

覆盖：
- 阻断项：GitHub/OpenAI/AWS 凭证、Windows 用户绝对路径、开发机 home 路径、内网 IP
- 需分级项：疑似凭证文件名、邮箱地址（提示非阻断）
- 误报抑制：placeholder 值不高熵阻断；示例代码中的假路径不当真实凭证
- classify 正确分流，render 报告含阻断表

全用临时目录造伪文件，只读扫描，不触碰真实仓库。
"""
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "packaging"))

from scan_release import (  # noqa: E402
    scan_dirs, classify, render_md, shannon_entropy, _looks_like_placeholder,
    CONTENT_PATTERNS, USER_PATH_RE, HOME_PATH_RE, PRIVATE_IP_RE,
)


class TestDetectors(unittest.TestCase):
    def test_entropy(self):
        self.assertGreater(shannon_entropy("aB3!xY9@pQ2#wR7%zL"), 3.0)
        self.assertEqual(shannon_entropy("aaaa"), 0.0)

    def test_placeholder_suppressed(self):
        self.assertTrue(_looks_like_placeholder("your_api_key_here"))
        self.assertTrue(_looks_like_placeholder("EXAMPLE_TOKEN_XXXX"))
        self.assertFalse(_looks_like_placeholder("aB3xY9pQ2wR7zL4mV8"))

    def test_patterns_present(self):
        self.assertTrue(any("GitHub" in lab for _, lab in CONTENT_PATTERNS))
        self.assertTrue(USER_PATH_RE.search(r'C:\Users\zhangsan\project'))
        self.assertTrue(HOME_PATH_RE.search("/home/developer/geo"))
        self.assertTrue(PRIVATE_IP_RE.search("host 192.168.1.10 is up"))
        self.assertFalse(PRIVATE_IP_RE.search("host 8.8.8.8 is up"))


class TestScanDirs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_blocks_real_secret(self):
        self._write("leak.py", 'token = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"\n')
        r = scan_dirs([self.dir])
        blocking, _, _ = classify(r["findings"])
        self.assertTrue(any(f["label"] == "GitHub Token" for f in blocking))

    def test_blocks_user_path(self):
        self._write("note.md", r"log at C:\Users\zhangsan\AppData\Local\GeoLook")
        r = scan_dirs([self.dir])
        blocking, _, _ = classify(r["findings"])
        self.assertTrue(any(f["kind"] == "userpath" for f in blocking))

    def test_blocks_private_ip(self):
        self._write("cfg.txt", "proxy http://10.0.0.5:8080")
        r = scan_dirs([self.dir])
        blocking, _, _ = classify(r["findings"])
        self.assertTrue(any(f["label"] == "内网 IP" for f in blocking))

    def test_name_blacklist(self):
        (self.dir / "work").mkdir()
        (self.dir / "work" / "proj.json").write_text("{}", encoding="utf-8")
        r = scan_dirs([self.dir])
        blocking, _, _ = classify(r["findings"])
        self.assertTrue(any("用户工作区数据" in f["label"] for f in blocking))

    def test_email_is_info_not_blocking(self):
        self._write("contact.md", "mail support@example.com for help")
        r = scan_dirs([self.dir])
        blocking, _, infos = classify(r["findings"])
        self.assertFalse(any(f["kind"] == "info" for f in blocking))
        self.assertTrue(any("邮箱" in f["label"] for f in infos))

    def test_placeholder_not_blocking(self):
        self._write("example.py", 'api_key = "YOUR_API_KEY_HERE_XXXXXXXXXXXXXXXX"\n')
        r = scan_dirs([self.dir])
        blocking, _, _ = classify(r["findings"])
        self.assertEqual([f for f in blocking if f["label"] == "高熵疑似凭证"], [])

    def test_render_md_contains_blocking_table(self):
        self._write("leak.py", 'token = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"\n')
        r = scan_dirs([self.dir])
        md = render_md(r, [self.dir])
        self.assertIn("## 阻断项", md)
        self.assertIn("GitHub Token", md)


if __name__ == "__main__":
    unittest.main()
