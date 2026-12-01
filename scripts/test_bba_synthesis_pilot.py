import unittest
from bba_synthesis_pilot import canonical,assess,independent

PROJECT={'applicationIDs':['case-a','case-b'],'identityAnchors':{'case-a':[['Water Lily','2024-05']],'case-b':[['Tocoi','2025-07']]},'primaryHosts':['county.gov']}
TEXT='Water Lily 2024-05. Proposal includes housing. More review is needed.'

def evidence(url,quote='Proposal includes housing.',origin=''):
    return dict(url=url,quote=quote,origin=origin)

def sources():
    return {'https://county.gov/a':dict(text=TEXT,sha256='a'*64),'https://news.org/b':dict(text=TEXT+' Independent interview.',sha256='b'*64)}

class SynthesisTests(unittest.TestCase):
    def test_no_direct_social_account_or_private_fetch(self):
        for url in ['http://county.gov/a','https://facebook.com/groups/a','https://nextdoor.com/p/a','https://www.facebook.com/a','https://county.gov/login','https://a:b@county.gov/a']:
            with self.assertRaises(ValueError):canonical(url)
    def test_tracking_removed_but_application_query_retained(self):
        self.assertEqual(canonical('https://county.gov/a?case=4&utm_source=openai#top'),'https://county.gov/a?case=4')
    def test_unsupported_quote_cannot_become_corroboration(self):
        c=dict(applicationID='case-a',evidence=[evidence('https://county.gov/a','Construction started in2027.')])
        self.assertEqual(assess(PROJECT,c,sources(),'2026-12-01')['sources'],[])
    def test_related_application_not_borrowed(self):
        c=dict(applicationID='case-b',evidence=[evidence('https://county.gov/a')])
        self.assertFalse(assess(PROJECT,c,sources(),'2026-12-01')['sources'])
    def test_repeated_coverage_same_quote_does_not_count_twice(self):
        c=dict(applicationID='case-a',evidence=[evidence('https://county.gov/a'),evidence('https://news.org/b')])
        result=assess(PROJECT,c,sources(),'2026-12-01');self.assertEqual(result['label'],'Unverified lead');self.assertEqual(result['independentSources'],1)
    def test_distinct_pieces_can_support_estimate_not_confirmed(self):
        d=sources();d['https://news.org/b']['text']='Water Lily 2024-05. Developer identifies a residential subdivision near the river.'
        c=dict(applicationID='case-a',evidence=[evidence('https://county.gov/a'),evidence('https://news.org/b','Developer identifies a residential subdivision near the river.')])
        result=assess(PROJECT,c,d,'2026-12-01');self.assertEqual(result['label'],'Corroborated estimate');self.assertEqual(result['independentSources'],2)
    def test_conflicts_remain_visible(self):
        c=dict(applicationID='case-a',conflict=True,evidence=[evidence('https://county.gov/a')])
        self.assertIn('Conflicting',assess(PROJECT,c,sources(),'2026-12-01')['label'])
    def test_no_invented_date_precision(self):
        c=dict(applicationID='case-a',date='2027-04-01',evidence=[evidence('https://county.gov/a')])
        self.assertEqual(assess(PROJECT,c,sources(),'2026-12-01')['sources'],[])
    def test_passage_elsewhere_on_large_page_not_accepted(self):
        d=sources();d['https://county.gov/a']['text']='Water Lily 2024-05. '+('unrelated material '*100)+'Proposal includes housing.'
        c=dict(applicationID='case-a',evidence=[evidence('https://county.gov/a')]);self.assertEqual(assess(PROJECT,c,d,'2026-12-01')['sources'],[])
