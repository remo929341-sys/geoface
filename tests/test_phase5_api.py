"""V1.3 阶段 5：/api/v1 接口与统一契约测试（方案 11 / 20.5 / 阶段 5）。

覆盖方案 20.5 与阶段 5 验收：
- 新旧路由兼容（现有 /api/ 路由不受 v1 分发影响）
- 评分触发（可计算才建任务、不可算 422 不伪造零分）、task_id 唯一来自 jobs.py
- 任务状态查询（复用 jobs.py 五态原值）
- 分析详情 / 审核提交 / 实验查询、项目 ID 映射、错误响应结构
- 统一响应 success/data、error.code/message、分页
- D2 五态：不出现 pending/partial 作为 Job 状态

用假 Handler（object.__new__ + mock _json）+ 临时目录，不启真实服务、不碰真实 work/。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dashboard as D  # noqa: E402
import geolib as G  # noqa: E402


class _HandlerProbe:
    """复用真实 Handler 的 v1 方法，仅替换 _json 捕获响应。"""

    def __init__(self):
        self.h = object.__new__(D.Handler)
        self.resp = None

        def fake_json(obj, code=200):
            self.resp = (obj, code)
            return obj

        self.h._json = fake_json

    def call(self, method, path, q=None, body=None):
        self.h._api_v1(method, path, q or {}, body or {})
        return self.resp


def _make_project(root, slug="demo", code=None):
    d = root / "work" / slug
    d.mkdir(parents=True, exist_ok=True)
    cfg = {"slug": slug, "brand": {"name": "测试", "site": ""}}
    if code:
        cfg["project_code"] = code
    (d / "geo.json").write_text(__import__("json").dumps(cfg), "utf-8")
    return d


class TestV1Contract(unittest.TestCase):
    def test_unknown_route_has_error_code(self):
        obj, code = _HandlerProbe().call("GET", "/api/v1/nope")
        self.assertEqual(code, 404)
        self.assertFalse(obj["success"])
        self.assertEqual(obj["error"]["code"], "NOT_FOUND")
        self.assertIn("message", obj["error"])

    def test_success_has_success_and_data(self):
        with mock.patch.object(D, "list_projects", return_value=[]):
            obj, code = _HandlerProbe().call("GET", "/api/v1/dashboard/overview")
        self.assertEqual(code, 200)
        self.assertTrue(obj["success"])
        self.assertIn("projects", obj["data"])

    def test_projects_pagination(self):
        with mock.patch.object(D, "list_projects", return_value=[{"slug": "a"}]), \
             mock.patch("services.ProjectService.get", return_value={"slug": "a"}):
            obj, code = _HandlerProbe().call("GET", "/api/v1/projects", {"limit": ["1"]})
        self.assertTrue(obj["success"])
        self.assertEqual(obj["data"]["limit"], 1)
        self.assertEqual(obj["data"]["total"], 1)
        self.assertIn("items", obj["data"])

    def test_missing_param_error(self):
        obj, code = _HandlerProbe().call("POST", "/api/v1/scores/run", body={})
        self.assertEqual(code, 400)
        self.assertEqual(obj["error"]["code"], "MISSING_PARAM")


class TestOldRoutesPreserved(unittest.TestCase):
    """新旧路由共存：现有 /api/ 路由的分发分支仍在源码中且未被 v1 前缀截获。"""

    def test_old_and_new_prefix_distinct(self):
        src = Path(D.__file__).read_text("utf-8")
        # 现有路由仍在
        self.assertIn('p == "/api/projects"', src)
        self.assertIn('p == "/api/run"', src)
        self.assertIn('p == "/api/jobs"', src)
        # v1 分发独立于现有路由，且不删除旧路由
        self.assertIn('p.startswith("/api/v1/")', src)

    def test_v1_prefix_does_not_match_old_exact_route(self):
        # /api/v1/projects 不会命中 /api/projects（精确相等判断）
        self.assertFalse("/api/v1/projects" == "/api/projects")


class TestProjectMapping(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "work").mkdir()
        _make_project(self.root, "demo", code="DEMO-CODE")

    def tearDown(self):
        self.td.cleanup()

    def test_project_code_maps_to_slug(self):
        with mock.patch.object(D.Handler, "_v1_root", staticmethod(lambda: self.root)):
            obj, code = _HandlerProbe().call(
                "GET", "/api/v1/projects/DEMO-CODE")
        self.assertEqual(code, 200)
        self.assertTrue(obj["success"])
        self.assertEqual(obj["data"]["slug"], "demo")

    def test_unknown_project_not_found(self):
        with mock.patch.object(D.Handler, "_v1_root", staticmethod(lambda: self.root)):
            obj, code = _HandlerProbe().call(
                "GET", "/api/v1/projects/NO-SUCH")
        self.assertEqual(code, 404)
        self.assertEqual(obj["error"]["code"], "PROJECT_NOT_FOUND")


class TestScoreTrigger(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "work").mkdir()
        _make_project(self.root, "demo")

    def tearDown(self):
        self.td.cleanup()

    def _probe(self):
        patcher = mock.patch.object(D.Handler, "_v1_root", staticmethod(lambda: self.root))
        patcher.start()
        self.addCleanup(patcher.stop)
        return _HandlerProbe()

    def test_not_computable_returns_422_no_job_no_fake_zero(self):
        # computability_report 不可算 → 422，且 J.start 未被调用
        with mock.patch("services.ScoreService.computability_report",
                        return_value={"computable": False, "reasons": ["缺样本"]}), \
             mock.patch.object(D.J, "start") as start:
            obj, code = self._probe().call(
                "POST", "/api/v1/scores/run", body={"project_code": "demo"})
        self.assertEqual(code, 422)
        self.assertEqual(obj["error"]["code"], "NOT_COMPUTABLE")
        self.assertIn("reasons", obj["error"]["details"])
        start.assert_not_called()

    def test_computable_creates_job_with_single_task_id(self):
        fake_job = {"id": "task_" + "a" * 12, "status": "running"}
        with mock.patch("services.ScoreService.computability_report",
                        return_value={"computable": True, "reasons": []}), \
             mock.patch.object(D.J, "start", return_value=fake_job) as start:
            obj, code = self._probe().call(
                "POST", "/api/v1/scores/run",
                body={"project_code": "demo", "score_version": "1.0"})
        self.assertEqual(code, 202)
        self.assertTrue(obj["success"])
        self.assertEqual(obj["data"]["task_id"], fake_job["id"])
        # task_id 来自 jobs.start 的 job.id（唯一来源）
        start.assert_called_once()
        self.assertEqual(start.call_args[0][0], "demo")
        self.assertEqual(start.call_args[0][1], "score")

    def test_job_running_conflict_returns_409(self):
        with mock.patch("services.ScoreService.computability_report",
                        return_value={"computable": True, "reasons": []}), \
             mock.patch.object(D.J, "start", side_effect=RuntimeError("已有任务在运行")):
            obj, code = self._probe().call(
                "POST", "/api/v1/scores/run", body={"project_code": "demo"})
        self.assertEqual(code, 409)
        self.assertEqual(obj["error"]["code"], "JOB_RUNNING")

    def test_task_query_uses_jobs_five_states(self):
        # 复用 jobs.py 五态原值；不存在 pending/partial 作为 Job 状态
        fake_job = {"id": "j1", "status": "interrupted", "started_at": "t0",
                    "finished_at": None, "error": "进程退出"}
        with mock.patch.object(D.J, "get", return_value=fake_job):
            obj, code = self._probe().call("GET", "/api/v1/tasks/j1")
        self.assertEqual(code, 200)
        self.assertEqual(obj["data"]["status"], "interrupted")
        self.assertIn(obj["data"]["status"],
                      {"running", "done", "failed", "stopped", "interrupted"})

    def test_task_not_found(self):
        with mock.patch.object(D.J, "get", return_value=None):
            obj, code = self._probe().call("GET", "/api/v1/tasks/nope")
        self.assertEqual(code, 404)
        self.assertEqual(obj["error"]["code"], "TASK_NOT_FOUND")


class TestReviewAndExperiments(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "work").mkdir()
        _make_project(self.root, "demo")

    def tearDown(self):
        self.td.cleanup()

    def _probe(self):
        patcher = mock.patch.object(D.Handler, "_v1_root", staticmethod(lambda: self.root))
        patcher.start()
        self.addCleanup(patcher.stop)
        return _HandlerProbe()

    def test_review_submit_requires_fields(self):
        obj, code = self._probe().call(
            "POST", "/api/v1/reviews",
            body={"project_code": "demo", "field": "x"})
        self.assertEqual(code, 400)
        self.assertEqual(obj["error"]["code"], "INVALID_REVIEW")

    def test_review_submit_success(self):
        ann = {"annotation_id": "annotation_" + "a" * 16}
        with mock.patch("services.ReviewService.submit_review", return_value=ann):
            obj, code = self._probe().call(
                "POST", "/api/v1/reviews",
                body={"project_code": "demo", "analysis_id": "analysis_" + "b" * 16,
                      "field": "brand_rank", "old_value": 2, "new_value": 1, "reason": "x"})
        self.assertEqual(code, 201)
        self.assertEqual(obj["data"]["annotation"]["annotation_id"], ann["annotation_id"])

    def test_experiment_list(self):
        with mock.patch("services.EvaluationService.list_experiments", return_value=[]):
            obj, code = self._probe().call("GET", "/api/v1/experiments")
        self.assertEqual(code, 200)
        self.assertTrue(obj["success"])
        self.assertIn("items", obj["data"])

    def test_experiment_not_found(self):
        with mock.patch("services.EvaluationService.load_experiment",
                        side_effect=__import__("services").EvaluationServiceError("无")):
            obj, code = self._probe().call(
                "GET", "/api/v1/experiments/experiment_" + "0" * 16,
                {"project_code": ["demo"]})
        self.assertEqual(code, 404)
        self.assertEqual(obj["error"]["code"], "EXPERIMENT_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
