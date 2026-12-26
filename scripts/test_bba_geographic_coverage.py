import unittest

from bba_geographic_coverage import scope_report, search_tasks


class GeographicCoverageTests(unittest.TestCase):
    def test_area_comparison_never_promotes_indexed_leads(self):
        county = {"id": "FL-12031", "name": "Duval County"}
        scope = {"name": "Herlong", "terms": ["Herlong"], "bounds": [-82, 30, -81, 31]}
        query = search_tasks(county, scope)[0][0]
        point = {"latitude": 30.27, "longitude": -81.80}
        feed = [{"countyID": county["id"], "projectId": "pin-1", "relatedApplicationIDs": ["record-1"], **point},
                {"countyID": "other", "projectId": "pin-2", **point}]
        report = {
            "records": [{"id": "source-1", "record_number": "record-1", "location_candidate": point},
                        {"id": "source-2", "location_candidate": point},
                        {"id": "archived", "in_current_snapshot": False, "location_candidate": point}],
            "coverage": [{"source": "news", "status": "search_index_only", "query": query}],
            "leads": [{"queries": [query], "title": "Area lead"}, {"query": "Unrelated"}],
            "known_gaps": ["Civil sitework"],
        }
        result = scope_report(county, scope, report, feed)
        self.assertEqual([item["id"] for item in result["localMapPins"]], ["pin-1"])
        self.assertEqual([item["exactIDMatch"] for item in result["nearbySourceRecords"]], [True, False])
        self.assertEqual(len(result["indexedLeadsForReview"]), 1)
        self.assertFalse(result["coverageComplete"])
        self.assertFalse(result["publicationAllowed"])
