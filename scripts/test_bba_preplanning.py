import unittest
from datetime import datetime, timezone
from bba_procurement_watch import early_leads, scan
from bba_publish_production import opportunity_ended


class PrePlanningTests(unittest.TestCase):
    def test_concession(self):
        lead, = scan("https://example.org/", "<p>Accepting proposals to lease and operate a concession stand at the boat ramp</p>", [])["pre_planning_for_review"]
        self.assertEqual(lead["categoryHints"], ["businesses", "community"])
        self.assertFalse(lead["publicationAllowed"])

    def test_expiration(self):
        now = datetime(2027, 1, 21, 21, tzinfo=timezone.utc)
        for status in ("Denied", "Cancelled", "Canceled", "Expired", "Withdrawn"):
            self.assertFalse(early_leads([(status + " RFP for park lease", None)], now))
        self.assertFalse(early_leads([("Park lighting upgrade", "01-21-2027 04:00 PM")], now))
        self.assertTrue(early_leads([("Park lighting upgrade", "01-21-2027 04:01 PM")], now))
        self.assertTrue(opportunity_ended({"opportunityClosesAt":"2027-01-21T21:00:00Z"}, now))
        self.assertFalse(opportunity_ended({"status":"Planned"}, now))

    def test_index(self):
        from bba_procurement_watch import indexed_bids
        data = {"meta": {"sources":[]}, "bids":[dict(
            title="Miller Street Water Reclamation Facility Upgrades",
            county=county, status=status, due=due, bid_url="https://example.org/bid")
            for county in ("Clay", "Baker") for status in ("Open", "Cancelled")
            for due in ("2027-01-01", "2027-01-21", "", "2027-01-21T15:59-05:00")]}
        item, = indexed_bids("Clay", data, datetime(2027,1,21,21,tzinfo=timezone.utc))["notices"]
        self.assertEqual(item["categoryHints"], ["utilities"])
        self.assertFalse(item["publicationAllowed"])
