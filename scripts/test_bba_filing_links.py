import unittest,tempfile,json
from pathlib import Path
from bba_filing_links import normalize,followup_task,feedback,validate_seed

class Filings(unittest.TestCase):
    def setUp(self):
        self.seed={'number':'L-26-430051.000','url':'https://jaxepics.coj.net/Permit/View/43785C','phase':'sitework'}
        self.overview='L-26-430051.000\nYou are viewing this permit as a guest. Please log in to interact.\nAddress\n11525 ETOWN PKWY\nStatus\nActive\nIssue Date\n8/21/26, 11:32 AM'
        self.fields={'Project Name':'JAX Surf Park','Brief Description of Work':'Site clearing; new surf park under separate building permit.'}
    def record(self,overview=None):return normalize(self.seed,overview or self.overview,'Civil (Approved)\nSDP-25-119871.000\nCCO-25-119871.001',self.fields,'2026-12-08')
    def test_issued_sitework_not_physical_start_or_opening(self):
        r=self.record();self.assertEqual(r['applicationStatus'],'Active');self.assertIsNone(r['physicalWorkStart']);self.assertIsNone(r['openingDate']);self.assertIsNone(r['geometry']);self.assertFalse(r['publicationAllowed'])
    def test_explicit_links_only(self):self.assertEqual(self.record()['relatedRecordNumbers'],['CCO-25-119871.001','SDP-25-119871.000'])
    def test_denied_phase_does_not_change_active_phase(self):
        inactive=self.record(self.overview.replace('\nActive\n','\nDenied\n'));self.assertTrue(inactive['inactiveApplication']);self.assertFalse(self.record()['inactiveApplication'])
    def test_pending_payment_not_issued(self):
        r=self.record(self.overview.replace('Active','Pending Payment').replace('Issue Date\n8/21/26, 11:32 AM',''))
        self.assertIsNone(r['permitIssueDateAsPublished']);self.assertEqual(r['applicationStatus'],'Pending Payment')
    def test_wrong_identity_and_blocked_pages_fail(self):
        for text in [self.overview.replace('L-26-430051.000','L-26-430052.000'),self.overview+' CAPTCHA',self.overview.replace('You are viewing this permit as a guest','Welcome')]:
            with self.assertRaises(ValueError):self.record(text)
    def test_missing_scope_fails(self):
        self.fields.clear()
        with self.assertRaises(ValueError):self.record()
    def test_external_credentials_and_nonpublic_paths_fail(self):
        for url in ['https://evil.test/Permit/View/43785C','https://user:pass@jaxepics.coj.net/Permit/View/43785C','https://jaxepics.coj.net/Account/Login','http://jaxepics.coj.net/Permit/View/43785C']:
            with self.assertRaises(ValueError):validate_seed(dict(self.seed,url=url))
    def test_all_county_followups_include_alias_and_parcel(self):
        t=followup_task({'id':'FL-12109','name':'St Johns'},{'id':'x','title':'Park','addressAliases':['11525 eTown Parkway'],'official_fields':{'PARCEL':'123456'}})
        self.assertTrue(any('11525 eTown Parkway' in q for q in t['queries']));self.assertTrue(any('123456' in q for q in t['queries']));self.assertFalse(t['automaticPublication'])
    def test_feedback_rejects_cross_county(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'f.json';p.write_text(json.dumps({'countyID':'FL-12031'}))
            with self.assertRaises(ValueError):feedback(p,'FL-12109')
    def test_unrun_not_pass(self):
        self.assertEqual(feedback(Path('/does-not-exist'), 'FL-12031')['status'],'not_run')

if __name__=='__main__':unittest.main()
