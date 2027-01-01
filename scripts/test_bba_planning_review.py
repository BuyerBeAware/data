import unittest
from bba_planning_review import review, categories, TOPICS
from bba_county_discovery import search_queries
import json
from pathlib import Path

class PlanningTests(unittest.TestCase):
    def test_all_counties(self):
        counties=json.loads((Path(__file__).resolve().parents[1]/'config/county-agents/nefl.json').read_text())['counties']
        self.assertEqual(len(counties),7)
        for county in counties:
            queries=[q for q,kind in search_queries(county)]
            self.assertTrue(all(any(topic in q for q in queries) for topic in TOPICS))
    def test_rehearings_minor_work_and_inactive(self):
        rows=[dict(case_number='VAR2026-0001',excerpt=t) for t in ('tree removal','withdrawn')]
        rows.append(dict(case_number='VAR2026-0002',excerpt='dock setback'))
        result=review(rows,[dict(projectId='city:VAR2026-0001')],'city')
        self.assertFalse(result['publicationAllowed'])
        self.assertEqual(len(result['cases']),2)
        first=result['cases'][0]
        self.assertTrue(first['possibleLiveMatch'])
        self.assertEqual(len(first['observations']),2)
        self.assertTrue(first['observations'][1]['inactiveReview'])
        self.assertEqual(first['observations'][0]['categoryHints'],['property'])
    def test_overlapping_categories(self):
        self.assertEqual(set(categories('apartment rezoning with turn lane')),{'homes','plans','roads'})

    def test_inactive_applications(self):
        from bba_publish_production import ready
        from bba_display_policy import disposition
        for value in ('Withdrawn','Denied','Cancelled','Canceled','Expired'):
            self.assertTrue(disposition(value))
            self.assertFalse(ready(dict(projectId='a',reviewOnly=True, publicationAllowed=False,
                 title='Filing',type='Application',status='Listed',sourceURL='https://webapp.sjcfl.us/',
                 applicationDisposition=value,latitude=29.9,longitude=-81.3,locationPrecision='verified',
                 locationReviewedAt='2027-01-01T00:00:00Z',locationEvidenceURLs=['https://webapp.sjcfl.us/'])))
        self.assertIsNone(disposition('Pending'))

    def test_closed_case_cannot_enter_and_related_cases_match(self):
        grouped = review([{'case_number':'PZB2026-0001','minutes_url':'https://example.org/vote'}],
                         [{'projectId':'city:PZB2026-0002','relatedApplicationIDs':['PZB2026-0001']}], 'city')
        self.assertTrue(grouped['cases'][0]['possibleLiveMatch'])
        self.assertEqual(grouped['cases'][0]['observations'][0]['minutesURL'], 'https://example.org/vote')
        self.assertFalse(grouped['cases'][0]['publicationAllowed'])

    def test_no_24_meeting_cutoff_and_previous_year(self):
        from unittest.mock import Mock, patch
        import bba_municipal_discovery as municipal
        city=dict(id='city', county_id='FL-12109', name='City', permit_access='public',
                  permit_url='https://city.example', agenda_url='https://city.example',
                  lead_terms=[], civicclerk={'api':'https://city.example'})
        client=Mock()
        client.get.return_value.content=b'PZB2026-0010 10 King St Tree removal'
        client.get.return_value.text=''
        links=[('https://city.example/'+str(i),'Meeting') for i in range(26)]
        with patch.object(municipal,'civicclerk_links',side_effect=[[],links]) as finder:
            result=municipal.run(city,client,[],2027)
        self.assertEqual([c.args[2] for c in finder.call_args_list],[2027,2026])
        self.assertEqual(len(result['cases']),26)
