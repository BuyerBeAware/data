import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from publish_verified_status import events
from service import create_app


class AppleDouble:
    temporary_errors = (TimeoutError,)

    def __init__(self):
        self.active = True
        self.sent = []

    def verify_registration(self, proof):
        return "original" if proof == "verified" else None

    def has_active_subscription(self, original):
        return self.active and original == "original"

    def send(self, token, project, status):
        self.sent.append((token, project, status))
        return "sent"


class AlertsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.apple = AppleDouble()
        self.client = create_app(Path(self.temp.name) / "alerts.sqlite", self.apple, "publisher").test_client()
        self.publisher = {"Authorization": "Bearer publisher"}
        self.device = {"Authorization": f"Bearer {uuid4()}"}

    def register(self, projects, proof="verified"):
        return self.client.put("/v1/alerts/registration", headers=self.device, json={
            "token": "a" * 64, "projectIDs": projects, "transaction": proof,
        }).status_code

    def post(self, project="A & B", before="Permitted", after="Construction", headers=None):
        time.sleep(0.003)
        return self.client.post("/internal/verified-status", headers=headers or self.publisher, json={
            "projectID": project, "previousStatus": before, "status": after,
            "verifiedAtMillis": time.time_ns() // 1_000_000, "sourceURL": "https://county.gov/permit",
        }).status_code

    def deliver(self):
        return self.client.post("/internal/deliver", headers=self.publisher).json["sent"]

    def test_exact_saved_pin_and_duplicate_suppression(self):
        self.assertEqual(self.register(["A & B"]), 204)
        self.assertEqual(self.post(project="Other"), 204)
        self.assertEqual(self.post(after=" permitted "), 204)
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.deliver(), 1)
        self.assertEqual(self.apple.sent, [("a" * 64, "A & B", "Construction")])
        self.assertEqual(self.deliver(), 0)

    def test_unverified_proof_expired_pro_and_opt_out(self):
        self.assertEqual(self.register(["A & B"], "unverified"), 403)
        self.assertEqual(self.register(["A & B"]), 204)
        self.assertEqual(self.post(), 204)
        self.apple.active = False
        self.assertEqual(self.deliver(), 0)
        self.apple.active = True
        self.assertEqual(self.post(before="Construction", after="Completed"), 204)
        self.assertEqual(self.client.delete("/v1/alerts/registration", headers=self.device).status_code, 204)
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.apple.sent, [])

    def test_unfollow_clears_queue_and_publisher_is_required(self):
        self.assertEqual(self.register(["A & B"]), 204)
        self.assertEqual(self.post(headers=self.device), 401)
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.register([]), 204)
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.apple.sent, [])

    def test_review_manifest_requires_matching_live_evidence(self):
        proof = {"sourceURL": "https://county.gov/permit", "sourceSHA256": "0" * 64,
                 "checkedAt": "2025-01-01T00:00:00Z"}
        before = [{"projectId": "A", "status": "Permitted"}]
        current = [{"projectId": "A", "status": "Construction",
                    "evidenceEvents": [dict(proof, applicationID="A")]}]
        review = dict(proof, projectId="A", previousStatus="Permitted", status="Construction")
        self.assertEqual(len(list(events(before, current, [review]))), 1)
        self.assertEqual(list(events(before, current, [])), [])
        self.assertEqual(list(events(before, current, [dict(review, status="Completed")])), [])
        current[0]["evidenceEvents"][0]["applicationID"] = "B"
        self.assertEqual(list(events(before, current, [review])), [])


if __name__ == "__main__":
    unittest.main()
