import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DetectionJobApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "app.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_authenticated_create_and_status_routes_exist(self):
        routes = set()
        for node in ast.walk(self.tree):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or not decorator.args:
                    continue
                function = decorator.func
                if isinstance(function, ast.Attribute) and isinstance(decorator.args[0], ast.Constant):
                    routes.add((function.attr, decorator.args[0].value))

        self.assertIn(("post", "/api/check/jobs"), routes)
        self.assertIn(("get", "/api/check/jobs/{job_id}"), routes)

    def test_job_endpoint_reuses_existing_check_pipeline_and_payment_gate(self):
        self.assertIn("create_or_get_detection_job", self.source)
        self.assertIn("run_detection_job", self.source)
        self.assertIn("await api_check(background_request)", self.source)
        self.assertIn("build_payment_required(order, payment_status())", self.source)
        self.assertIn("_detection_scheduler_loop", self.source)
        self.assertIn('@app.on_event("startup")', self.source)
        self.assertIn("_create_background_session", self.source)

    def test_status_response_never_exposes_saved_payload_or_session_cookie(self):
        self.assertIn("public_detection_job(job)", self.source)
        self.assertNotIn('"session_token":', self.source)
        self.assertNotIn('_resume_detection_job(job, int(user["id"]), req.cookies', self.source)


if __name__ == "__main__":
    unittest.main()
