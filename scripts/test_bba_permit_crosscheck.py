import unittest

from bba_permit_crosscheck import audit, check_permit, clearance_link, work_observations
from bba_permit_search import SearchError

PERMIT = """Building Permit # 12608859
<input id="cphBody_txtName" value="Taco Bell">
<input id="cphBody_txtPrjAddr" value="1549 COUNTY ROAD 210 W">
<input id="cphBody_txtIssueDt" value="08/04/2026">
<a id="cphBody_HyperLinkClrsht">C2026-002260</a>"""
CLEARANCE = """
<a id="cphBody_HyperLinkClrsht">C2026-002260</a>
<a id="cphBody_HyperLinkPermit">12608859</a>
<span id="cphBody_LabelAddress">1549 COUNTY ROAD 210 W Saint Johns</span>
<span id="cphBody_LabelDevelopment">COMM-2026000043 Taco Bell</span>"""
INSPECTIONS = """Permit # 12608859
<table id="cphBody_gvInspection">
<tr><td>12608859-101</td><td>FND/FT</td><td></td><td></td><td></td><td>8/25/2026</td><td>Approv</td></tr>
<tr><td>12608859-125</td><td>BL FNL</td><td></td><td></td><td></td><td>12/9/2026</td><td>DisApprov</td></tr>
<tr><td>12608858-101</td><td>FND/FT</td><td></td><td></td><td></td><td>8/24/2026</td><td>Approv</td></tr>
</table>"""


class FakeCounty:
    def read(self, url):
        for name, html in (
            ("BLPermit.aspx", PERMIT), ("ClrshtStatus.aspx", CLEARANCE),
            ("Inspection.aspx", INSPECTIONS),
        ):
            if name in url:
                return html, url
        raise AssertionError(url)


class PermitCrosscheckTests(unittest.TestCase):
    def test_exact_cr210_cases_discover_both_failures(self):
        feed = {
            "projects": [{
                "projectId": "COMM2026000109", "title": "Dutch Bros Coffee FL1110",
                "status": "Application listed; decision not provided", "plannedYear": "Not provided",
            }],
            "researchProjects": [{"projectId": "SJC-BP-12608859"}],
        }
        result = audit({"status": "completed", "records": []}, feed, FakeCounty(), 0)
        taco, = result["permitFindings"]
        dutch, = result["undatedCommercialApplications"]
        self.assertEqual(taco["finding"], "issued-permit-missing-from-map-feed")
        self.assertEqual(taco["commercialApplicationID"], "COMM2026000043")
        self.assertEqual(taco["researchMatches"], ["SJC-BP-12608859"])
        self.assertEqual(taco["approvedWorkInspections"], [{"date": "2026-08-25", "inspectionCode": "FND/FT"}])
        self.assertEqual(dutch["projectId"], "COMM2026000109")
        self.assertEqual(dutch["finding"], "map-feed-present-timing-unverified")
        self.assertFalse(result["publicationAllowed"])
        self.assertNotIn("projectedStartDate", taco)

    def test_commercial_case_match_prevents_duplicate_missing_flag(self):
        row = check_permit(FakeCounty(), "12608859", {"COMM2026000043"}, set())
        self.assertEqual(row["finding"], "exact-map-feed-match")

    def test_adjacent_address_and_wrong_identity_are_rejected(self):
        with self.assertRaises(SearchError):
            clearance_link(CLEARANCE, "C2026-002260", "12608859", "1545 COUNTY ROAD 210 W")
        with self.assertRaises(SearchError):
            work_observations(INSPECTIONS, "12608858")

    def test_dated_commercial_project_is_not_queued_as_undated(self):
        feed = {"projects": [{
            "projectId": "COMM2026000109", "status": "Application listed; decision not provided",
            "projectedStartDate": "2027-02-01",
        }]}
        result = audit({"status": "completed", "records": []}, feed, FakeCounty(), 0)
        self.assertEqual(result["undatedCommercialApplications"], [])

    def test_suffixed_clearance_groups_two_building_permits_under_one_case(self):
        class CountyWithChild(FakeCounty):
            def read(self, url):
                if "12610737" in url or "%2A002" in url:
                    html, _ = super().read(url)
                    return html.replace("12608859", "12610737").replace("C2026-002260", "C2026-002260*002"), url
                return super().read(url)

        intake = {"status": "completed", "records": [{"permitNumber": "12610737", "developmentLead": True}]}
        report = audit(intake, {"projects": []}, CountyWithChild())
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["missingMapProjects"], [{
            "projectId": "COMM2026000043", "permitNumbers": ["12608859", "12610737"],
        }])
        mapped = audit(intake, {"projects": [{"projectId": "SJC-BP-12608859"}]}, CountyWithChild())
        self.assertEqual(mapped["missingMapProjects"], [])
