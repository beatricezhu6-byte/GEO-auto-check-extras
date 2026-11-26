from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DetectionJobPortalContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.portal = (ROOT / "portal.html").read_text(encoding="utf-8")

    def test_portal_submits_stable_key_to_background_job_endpoint(self):
        self.assertIn("geo_detection_submission_v1", self.portal)
        self.assertIn("/api/check/jobs", self.portal)
        self.assertIn("submission_key", self.portal)

    def test_portal_persists_and_restores_active_job(self):
        self.assertIn("geo_active_detection_job_v1", self.portal)
        self.assertIn("resumeActiveDetectionJob", self.portal)
        self.assertIn("pollDetectionJob", self.portal)

    def test_transient_poll_error_does_not_invite_duplicate_submission(self):
        self.assertIn("检测仍在后台继续", self.portal)
        self.assertIn("setTimeout(poll", self.portal)
        self.assertIn("clearActiveDetectionJob", self.portal)

    def test_logout_and_missing_job_release_the_browser(self):
        self.assertIn("clearDetectionBrowserState", self.portal)
        self.assertIn("if(job.error||!['queued','running'].includes(job.status))", self.portal)


if __name__ == "__main__":
    unittest.main()
