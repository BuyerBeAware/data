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

    def test_board_agenda_only_returns_review_cues(self):
        result = scan("https://county.example/events/123", """
            <p>Approval of award for engineering design services on County Road 1</p>
            <p>Firm A submitted a response</p>
        """, ["Firm A"])
        self.assertEqual(result["status"], "leads_found")
        self.assertEqual(result["board_items_for_review"][0]["document_type_cues"], ["award"])
        self.assertEqual(result["firm_mentions_for_review"], ["Firm A"])
        self.assertFalse(result["dated_award_rows"])
