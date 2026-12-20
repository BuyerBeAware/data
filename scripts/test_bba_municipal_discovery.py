import unittest
from bba_municipal_discovery import agenda_links, cases


class MunicipalDiscoveryTests(unittest.TestCase):
    def test_recent_board_agenda_deduplicated(self):
        html = '<a aria-label="December 1, 2026, Planning and Zoning Board" href="/AgendaCenter/ViewFile/Agenda/_12012026-1">Agenda</a><a aria-label="December 1, 2026, Planning and Zoning Board" href="/AgendaCenter/ViewFile/Agenda/_12012026-1?html=true">HTML</a>'
        self.assertEqual(len(agenda_links(html, 'https://city.example/agendacenter', 2026)), 1)
        self.assertIn('html=true', agenda_links(html, 'https://city.example/agendacenter', 2026)[0][0])

    def test_separate_cases_review_only(self):
        text = 'PZB2026-0042 123 W King Street New building. PZB2026-0043 456 Main Road Variance.'
        rows = cases(text, 'https://city.example/agenda', {'name':'City', 'county_id':'FL-1'}, 'Meeting')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['addresses'], ['123 W King Street'])
        self.assertFalse(rows[0]['publication_eligible'])
