import unittest
from types import SimpleNamespace

import bba_nassau


DETAIL = ('https://aca-prod.accela.com/NASSAU/Cap/CapDetail.aspx'
          '?Module=Planning&agencyCode=NASSAU&capID1=REC26&capID2=00000&capID3=003MS')


class NassauSingleResultTests(unittest.TestCase):
    def response(self, url=DETAIL, status='In Planning Review'):
        return SimpleNamespace(
            url=url,
            history=[SimpleNamespace(status_code=302, url=bba_nassau.URL,
                                     request=SimpleNamespace(method='POST'))],
            text=('<span id="ctl00_PlaceHolderMain_lblPermitNumber">PD-REZ-26-0007</span>'
                  f'<div id="ctl00_PlaceHolderMain_divRecordStatus">Record Status: {status}</div>'),
        )

    def test_single_detail_is_review_only_without_fabricated_dates(self):
        records, held = bba_nassau.parse_single_redirect(self.response(), '2026-12-26')
        self.assertEqual(held, [])
        self.assertEqual(records[0]['record_number'], 'PD-REZ-26-0007')
        self.assertFalse(records[0]['publication_eligible'])
        self.assertEqual(records[0]['applicationEvents'], [])

    def test_unexpected_redirect_fails(self):
        with self.assertRaisesRegex(ValueError, 'Unrecognized redirect'):
            bba_nassau.parse_single_redirect(self.response(DETAIL.replace('Module=Planning', 'Module=Building')), '')

    def test_terminal_detail_is_withheld(self):
        records, held = bba_nassau.parse_single_redirect(self.response(status='Closed'), '')
        self.assertEqual(records, [])
        self.assertEqual(held[0]['status'], 'Closed')
