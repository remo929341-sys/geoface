"""桌面版阶段6：辅助视图薄委托契约测试（方案 07.3 / 6.2）。

覆盖：
- 审核/样本/资产/配置/密钥/发布/建项目均委托现有函数（注入 mock，不触碰真实数据）
- 危险写方法只委托、不自动触发；参数原样透传
- asset_write 路径穿越拒绝（目录内才允许）
- review_submit 必填校验（ReviewServiceError → ValueError）
- publish_info 只暴露凭证变量名，不暴露凭证值
不依赖真实写入、不发布、不建项目、不联网。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts"))

from desktop.facade import DesktopFacade


class TestFacadeAuxDelegation(unittest.TestCase):
    def setUp(self):
        self.f = DesktopFacade(root=_ROOT)

    # ---------- 审核 ----------
    def test_review_pending_delegates(self):
        with mock.patch("services.review_service.ReviewService") as cls:
            cls.return_value.list_pending.return_value = [{"analysis_id": "a1"}]
            got = self.f.review_pending("nongpinzidian", limit=5)
        cls.return_value.list_pending.assert_called_once_with("nongpinzidian", limit=5)
        self.assertEqual(got, [{"analysis_id": "a1"}])

    def test_review_submit_delegates(self):
        payload = {"analysis_id": "a1", "field": "f", "old_value": "o",
                   "new_value": "n", "reason": "r"}
        with mock.patch("services.review_service.ReviewService") as cls:
            cls.return_value.submit_review.return_value = {"annotation_id": "an1"}
            got = self.f.review_submit("nongpinzidian", payload)
        cls.return_value.submit_review.assert_called_once_with("nongpinzidian", payload)
        self.assertEqual(got["annotation_id"], "an1")

    def test_review_submit_validation_error_maps_valueerror(self):
        from services.review_service import ReviewServiceError
        with mock.patch("services.review_service.ReviewService") as cls:
            cls.return_value.submit_review.side_effect = ReviewServiceError("缺参数：field")
            with self.assertRaises(ValueError):
                self.f.review_submit("nongpinzidian", {})

    # ---------- 样本 ----------
    def test_sample_all_get_delegate(self):
        with mock.patch("services.SampleService") as cls:
            cls.return_value.read_all.return_value = [{"sample_id": "s1"}]
            cls.return_value.get_sample.return_value = {"sample_id": "s1", "text": "x"}
            self.assertEqual(len(self.f.sample_all("nongpinzidian")), 1)
            self.assertEqual(self.f.sample_get("nongpinzidian", "s1")["text"], "x")

    # ---------- 资产：委托 + 路径穿越 ----------
    def test_asset_tree_read_delegate(self):
        with mock.patch("dashboard.asset_tree", return_value=[{"path": "a.txt"}]), \
             mock.patch("dashboard.read_asset", return_value={"path": "a.txt", "text": "hi"}):
            self.assertEqual(len(self.f.asset_tree("nongpinzidian")), 1)
            self.assertEqual(self.f.asset_read("nongpinzidian", "a.txt")["text"], "hi")

    def test_asset_write_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "work" / "p1" / "assets").mkdir(parents=True)
            f = DesktopFacade(root=root)
            with mock.patch("services.ProjectService.resolve", return_value="p1"):
                with self.assertRaises(PermissionError):
                    f.asset_write("p1", "../../evil.txt", "bad")

    def test_asset_write_within_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "work" / "p1" / "assets").mkdir(parents=True)
            (root / "work" / "p1" / "assets" / "a.txt").write_text("old", "utf-8")
            f = DesktopFacade(root=root)
            with mock.patch("services.ProjectService.resolve", return_value="p1"):
                res = f.asset_write("p1", "a.txt", "new")
            self.assertEqual(res["path"], "a.txt")
            self.assertEqual((root / "work" / "p1" / "assets" / "a.txt").read_text("utf-8"), "new")

    # ---------- 配置 / 密钥 ----------
    def test_save_config_delegates(self):
        with mock.patch("geolib.save_config", return_value={"ok": True}) as save:
            self.f.save_config("nongpinzidian", {"slug": "nongpinzidian"})
        save.assert_called_once()

    def test_write_env_delegates(self):
        with mock.patch("dashboard.write_env") as we:
            self.f.write_env({"GITHUB_TOKEN": "secret"})
        we.assert_called_once_with({"GITHUB_TOKEN": "secret"})

    # ---------- 发布 ----------
    def test_publish_info_exposes_env_names_not_values(self):
        with mock.patch("publish.PUBLISHERS", {"demo": {
                "name": "Demo", "note": "n", "env": ["DEMO_TOKEN"],
                "cfg": [("k", "hint")], "market": "general"}}), \
             mock.patch("publish.missing_env", return_value=["DEMO_TOKEN"]), \
             mock.patch("publish.records", return_value=[]), \
             mock.patch("publish._cfg", return_value={}):
            info = self.f.publish_info("nongpinzidian")
        p = info["publishers"][0]
        self.assertEqual(p["missing"], ["DEMO_TOKEN"])
        self.assertEqual(p["env"], ["DEMO_TOKEN"])  # 都是变量名，无凭证值

    def test_publish_cfg_whitelists_keys(self):
        with mock.patch("publish.PUBLISHERS", {"demo": {"cfg": [("repo", "hint")]}}), \
             mock.patch("geolib.load_config", return_value={}), \
             mock.patch("geolib.save_config") as save:
            self.f.publish_cfg("nongpinzidian", "demo", {"repo": "o/r", "evil": "x"})
        saved_cfg = save.call_args[0][1]
        self.assertEqual(saved_cfg["publishing"]["demo"], {"repo": "o/r"})
        self.assertNotIn("evil", saved_cfg["publishing"]["demo"])

    def test_publish_now_delegates(self):
        with mock.patch("publish.publish", return_value={"ok": True}) as pub:
            res = self.f.publish_now("nongpinzidian", "github", "content/a.md")
        pub.assert_called_once_with("nongpinzidian", "github", "content/a.md", "")
        self.assertTrue(res["ok"])

    def test_create_project_delegates(self):
        with mock.patch("dashboard.create_project", return_value={"slug": "new"}) as cp:
            res = self.f.create_project("https://x.com", "名", "new", "cn", 50)
        cp.assert_called_once_with("https://x.com", "名", "new", "cn", 50)
        self.assertEqual(res["slug"], "new")


if __name__ == "__main__":
    unittest.main()
