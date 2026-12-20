import unittest
from bba_cdd_discovery import agenda_links, page_candidates


class CDDDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.district = {'name':'Test CDD','index':'https://example.org/meetings',
                         'county':'FL-12109','allowed_hosts':['example.org','storage.example.org'],
                         'watch_terms':['Ponce Island']}

    def test_public_links_deduplicate_and_limit_scope(self):
        html = '<a href="/2026-12-01-agenda.pdf">Agenda</a><a href="https://storage.example.org/2026-12-01-agenda.pdf">Copy</a><a href="https://other.example/2026-12-01-agenda.pdf">Other</a>'
        self.assertEqual(len(agenda_links(html,self.district,2026)),1)

    def test_permit_and_location_evidence_review_only(self):
        rows = page_candidates('Ponce Island construction permit number: 94964-15 parcel 073430-0032', self.district, 'https://example.org/agenda.pdf','2026-12-01',86)
        self.assertTrue(rows)
        self.assertEqual(rows[0]['permit_references'],['94964-15'])
        self.assertEqual(rows[0]['parcel_references'],['073430-0032'])
        self.assertFalse(rows[0]['publication_eligible'])
