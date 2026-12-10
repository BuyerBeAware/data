import unittest,tempfile,copy,json
from pathlib import Path
from unittest.mock import patch
import bba_daily_evidence as e
class DailyEvidenceTests(unittest.TestCase):
 def test_structured_identity_does_not_join_reused_object(self):
  from unittest.mock import Mock
  cfg={'id':'capital','url':'https://maps.coj.net/service','oid':'OBJECTID','identity':'OBJECTID','fields':['OBJECTID','PROJID'],'map_url':'https://maps.coj.net/capitalprojects/'}
  row={'id':'FL-12031:capital:981:981','record_type':'capital','record_number':'981','official_fields':{'PROJID':'011356'}}
  session=Mock();response=session.get.return_value;response.content=b'public';response.json.return_value={'features':[{'attributes':{'OBJECTID':981,'PROJID':'011356'}}]}
  self.assertEqual(e.structured_detail(session,row,{'gis':[cfg]})['status'],'official_record_rechecked')
  response.json.return_value['features'][0]['attributes']['PROJID']='OTHER'
  with self.assertRaises(ValueError):e.structured_detail(session,row,{'gis':[cfg]})
 def test_commercial_plans_and_community_leads_enabled(self):
  import bba_county_agents as agents
  configs=[json.loads((e.ROOT/f).read_text()) for f in ['config/counties.json','config/county-agents/nefl.json']]
  for cfg in configs:self.assertIn('COMM',next(c for c in cfg['counties'] if c['id']=='FL-12109')['register']['types'])
  c=next(c for c in configs[1]['counties'] if c['id']=='FL-12109');before=copy.deepcopy(c);expanded=agents.with_watchlist(c)
  self.assertEqual(len(expanded['queries'])-len(c['queries']),6);self.assertEqual(c,before);self.assertTrue(any('White Castle' in q for q in expanded['queries']));self.assertTrue(any('Hanania Auto Group' in q for q in expanded['queries']))
 def test_county_pipeline_runs_shared_review(self):
  import bba_county_agents as agents
  county={'id':'FL-12031','name':'Duval County','gis':[{}],'coverage_gaps':['Incomplete'],'agent_set':{'template':'shared','roles':['review']}}
  report={'county_id':'FL-12031','records':[],'leads':[],'status':'partial','known_gaps':['Incomplete'],'coverage':[]}
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'FL-12031.review.json').write_text(json.dumps(report))
   with patch.object(agents.datasets,'supplement',return_value={'countyID':'FL-12031','generatedAt':'now','records':[],'withheld':[],'sources':[]}),patch.object(agents.discovery,'run',return_value=0),patch.object(agents.evidence,'review',return_value={'reviewedThisRun':0,'sourceWatches':[]}) as review:
    self.assertEqual(agents.run(county,root,root),0);review.assert_called_once();self.assertFalse(json.loads((root/'FL-12031.county-feed-v1.json').read_text())['mapPublicationAllowed'])
 def test_exact_case_not_name_join(self):
  row={'record_number':'MAJMOD2026000009','title':'Durbin Park Development'}
  self.assertEqual(e.identity('MAJMOD2026000009 under review',row)[1],'exact_record_number')
  self.assertEqual(e.identity('Durbin Park Development preliminary proposal',row)[1],'name_only_review')
  self.assertEqual(e.identity('Other project MAJMOD2026000010',row),(None,None))
 def test_county_authority_gate(self):
  c={'id':'FL-12109','official_pages':['https://www.sjcfl.us/active-bids/']}
  self.assertTrue(e.allowed('https://www.sjcfl.us/new.pdf',c));self.assertFalse(e.allowed('https://www.jacksonville.gov/new.pdf',c));self.assertFalse(e.safe('https://u:p@www.sjcfl.us/'))
 def test_changed_new_records_before_cached(self):
  rows=[{'id':'a','title':'a'},{'id':'b','title':'b'}];state={'checks':{'a':{'checkedAt':'2026-12-03','fingerprint':e.fingerprint(rows[0])}}};self.assertEqual(e.select(rows,state,1)[0]['id'],'b');rows[0]['title']='changed';self.assertEqual(e.select(rows,state,1)[0]['id'],'a')
 def test_check_timestamp_does_not_starve_rotation(self):
  a={'id':'a','title':'A','checked_at':'yesterday'};b=dict(a,checked_at='today');self.assertEqual(e.fingerprint(a),e.fingerprint(b))
 def test_forecast_dates_never_work_dates(self):
  t={'OBJECTID':981,'PROJID':'011356','PROJNAME':'Art Museum Drive Sidewalk','PROJPHASE':'Planning','EXCLUDED':0,'PROJDESC':'Beach Boulevard to Atlantic Boulevard with Emerson Street work'}
  p=e.road_snapshot(t,'a'*64)['projects'][0];self.assertIsNone(p['start']);self.assertIsNone(p['completion']);self.assertNotIn('latitude',p);self.assertNotIn('LJA',str(p));self.assertNotIn('ANC',str(p))
 def test_wrong_scope_cannot_publish(self):
  with self.assertRaises(ValueError):e.road_snapshot({'PROJID':'010978','PROJNAME':'Art Museum Drive Bridge'},'a'*64)
 def test_access_failure_visible_and_state_not_falsely_checked(self):
  c={'id':'FL-12109','name':'St Johns County','official_pages':[],'coverage_gaps':['Permit coverage incomplete']};report={'records':[{'id':'case1','title':'Test case','record_number':'2026000001','source_urls':['https://www.sjcfl.us/case']}]}
  with tempfile.TemporaryDirectory() as tmp,patch.object(e,'read',side_effect=ValueError('Access denied')):
   result=e.review(c,report,Path(tmp),Path(tmp)/'state.json',1);self.assertEqual(result['evidenceChecks'][0]['status'],'unavailable');self.assertEqual(result['status'],'partial_coverage');self.assertFalse(result['publicationAllowed'])
 def test_successful_lookup_not_construction_claim(self):
  c={'id':'FL-12109','name':'St Johns County','official_pages':[],'coverage_gaps':[]};r={'id':'case1','title':'Test Case','record_number':'2026000001','source_urls':['https://www.sjcfl.us/case']};old=copy.deepcopy(r)
  with tempfile.TemporaryDirectory() as tmp,patch.object(e,'read',return_value=('2026000001 Plan review completed2026','a'*64,[])):
   result=e.review(c,{'records':[r]},Path(tmp),Path(tmp)/'state.json',1);self.assertEqual(result['evidenceChecks'][0]['status'],'identity_checked');self.assertNotIn('constructionStatus',str(result));self.assertEqual(r,old)
class CorridorWatchTests(unittest.TestCase):
 def test_exact_primary_project_watches_and_county_separation(self):
  import bba_county_agents as agents
  cfg=json.loads((e.ROOT/'config/county-agents/nefl.json').read_text())
  duval=next(c for c in cfg['counties'] if c['id']=='FL-12031')
  sjc=next(c for c in cfg['counties'] if c['id']=='FL-12109')
  self.assertTrue(any('7698983' in u for u in duval['project_watches']))
  self.assertTrue(all('legistar' not in u for u in sjc['project_watches']))
  self.assertTrue(e.allowed(duval['project_watches'][0],duval))
  self.assertFalse(e.allowed(duval['project_watches'][0],sjc))
  expanded=agents.with_watchlist(duval)
  self.assertTrue(any('Jacksonville Surf Park' in q for q in expanded['queries']))
  self.assertFalse(any('Water Lily' in q or "Ford's Garage" in q for q in expanded['queries']))
 def test_project_watch_is_review_only(self):
  c={'id':'test','name':'test','official_pages':[],'project_watches':['https://city.example/case/123'],'coverage_gaps':[]}
  with tempfile.TemporaryDirectory() as tmp,patch.object(e,'read',return_value=('Enacted 2025 planning agreement','a'*64,[])):
   result=e.review(c,{'records':[]},Path(tmp),Path(tmp)/'state.json',1)
   self.assertEqual(len(result['sourceWatches']),1)
   self.assertEqual(result['sourceWatches'][0]['status'],'checked')
   self.assertFalse(result['sourceWatches'][0]['publicationAllowed'])
   self.assertNotIn('projectedStartDate',str(result))

if __name__=='__main__':unittest.main()
