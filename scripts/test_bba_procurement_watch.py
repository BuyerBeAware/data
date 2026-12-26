import unittest

from bba_procurement_watch import scan


class ProcurementWatchTests(unittest.TestCase):
    def test_rankings_are_review_leads_and_mentions_have_no_role(self):
        result = scan("https://county.example/bids", """
            <table><tr><td class="number">27-03</td><td class="title">Bardin Road</td></tr></table>
            <a href="/recommendation.pdf">Intent to Award</a>
            <a href="/signin.pdf">Pre-bid Sign In Sheet</a>
            <a href="/minutes.pdf">JPAC Minutes</a>
            <a href="/notice.pdf">RFQ 27-03</a>
            <p>LJA Engineering</p>
        """, ["LJA Engineering"])
        self.assertEqual(result["solicitation_rows"][0]["reference"], "27-03")
        self.assertEqual(result["evidence_links"][0]["document_types"], ["recommended_selection"])
        self.assertEqual(result["evidence_links"][1]["document_types"], ["meeting_attendance"])
        self.assertEqual(result["evidence_links"][2]["document_types"], ["committee_record"])
        self.assertEqual(result["evidence_links"][3]["document_types"], ["solicitation"])
        self.assertEqual(result["firm_mentions_for_review"], ["LJA Engineering"])
        self.assertFalse(result["dated_award_rows"])

    def test_empty_portal_is_not_a_clean_zero(self):
        self.assertEqual(scan("https://county.example", "<div id='app'></div>", [])["status"],
                         "no_extractable_leads")
