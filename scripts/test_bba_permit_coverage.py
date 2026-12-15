import unittest
from bba_permit_coverage import compare_coverage


class PermitCoverageTests(unittest.TestCase):
    def test_counts_a_missing_case_once_and_detects_undated_beta(self):
        report = {
            "reviewOnly": True, "countyID": "FL-12109", "status": "completed",
            "permitFindings": [
                {"permitNumber": "12608859", "commercialApplicationID": "COMM2026000043"},
                {"permitNumber": "12610737", "commercialApplicationID": "COMM2026000043"},
            ],
        }
        dutch = {"projectId": "COMM2026000109", "status": "Application listed; decision not provided"}
        result = compare_coverage(report, {
            "production": [],
            "beta": {"projects": [dutch]},
            "bundled": [{"projectId": "SJC-BP-12610737"}],
        })["channels"]
        self.assertEqual(result["production"]["missingExactCases"], ["COMM2026000043"])
        self.assertEqual(result["production"]["timingWatchCasesAbsentFromChannel"], ["COMM2026000109"])
        self.assertEqual(result["beta"]["missingExactCases"], ["COMM2026000043"])
        self.assertEqual(result["beta"]["undatedCommercialApplications"][0]["projectId"], dutch["projectId"])
        self.assertEqual(result["bundled"]["missingExactCases"], [])
        self.assertEqual(result["bundled"]["presentExactCases"]["COMM2026000043"], ["SJC-BP-12610737"])

    def test_rejects_an_unrelated_electrical_permit_as_project_evidence(self):
        from bba_permit_coverage import audit_address_watches

        class Client:
            def search(self, criteria, start, end):
                return [
                    {"permitNumber": "22500530", "address": "1545 COUNTY ROAD 210 W"},
                    {"permitNumber": "12608859", "address": "1549 COUNTY ROAD 210 W"},
                ], False, "fixture"

        result, = audit_address_watches(
            [{"projectId": "COMM2026000109", "address": "1545 COUNTY ROAD 210 W"}], Client()
        )
        self.assertEqual(result["finding"], "no-linked-building-permit-found")
        self.assertEqual(result["otherExactAddressPermitNumbers"], ["22500530"])
        self.assertEqual(result["permits"], [])
