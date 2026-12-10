import json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
import bba_county_delivery as p
import bba_county_datasets as d
import bba_nassau as n
NOW=datetime(2026,12,10,15,tzinfo=timezone.utc)
class Delivery(unittest.TestCase):
 def feed(self,county='FL-12031'):
  x={'schemaVersion':1,'audience':'bba-county-research-v1','countyID':county,'generatedAt':NOW.isoformat(),'coverageComplete':False,'mapPublicationAllowed':False,'records':[],'sources':[{'source':'primary','status':'checked'}]};x['revision']=d.digest(x);return x
 def source_run(self):return {'id':123,'head_branch':'main','event':'schedule','status':'completed','repository':{'full_name':'BuyerBeAware/data'}}
 def jobs(self):return [{'name':'tests','conclusion':'success'},{'name':'pin-qc','conclusion':'success'}]+[{'name':'county ('+c+')','conclusion':'success'} for c in d.NAMES]
 def test_failed_county_retains_exact_bytes_date_and_provenance(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);f=self.feed();p.publish({'FL-12031':f},self.jobs(),self.source_run(),root,NOW);before=(root/'FL-12031.json').read_bytes();jobs=self.jobs();next(x for x in jobs if x['name']=='county (FL-12031)')['conclusion']='failure';run=self.source_run();run['id']=124;r=p.publish({},jobs,run,root,NOW+timedelta(hours=1));row=next(x for x in r['countyDatasets'] if x['countyID']=='FL-12031');self.assertEqual((root/'FL-12031.json').read_bytes(),before);self.assertEqual(row['deliveryStatus'],'retained_previous_dataset');self.assertEqual(row['sourceRunID'],123);self.assertEqual(row['latestAttemptRunID'],124)
 def test_unknown_first_county_is_unavailable_not_empty_success(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=p.publish({},self.jobs(),self.source_run(),Path(tmp),NOW);self.assertTrue(all(x['deliveryStatus']=='unavailable' for x in r['countyDatasets']));self.assertEqual(list(Path(tmp).glob('FL-*.json')),[])
 def test_qc_failure_and_untrusted_run_block_all_writes(self):
  for key,value in [('head_branch','feature'),('event','pull_request'),('status','in_progress')]:
   run=self.source_run();run[key]=value
   with tempfile.TemporaryDirectory() as tmp,self.assertRaises(ValueError):p.publish({},self.jobs(),run,Path(tmp),NOW)
  jobs=self.jobs();jobs[1]['conclusion']='failure'
  with tempfile.TemporaryDirectory() as tmp,self.assertRaises(ValueError):p.publish({},jobs,self.source_run(),Path(tmp),NOW)
 def test_corrupt_or_wrong_county_snapshot_not_published(self):
  for mutate in [lambda f:f.update(countyID='FL-12003'),lambda f:f.update(revision='bad'),lambda f:f.update(mapPublicationAllowed=True),lambda f:f.update(generatedAt='2020-01-01T00:00:00+00:00')]:
   f=self.feed();mutate(f)
   with tempfile.TemporaryDirectory() as tmp:
    r=p.publish({'FL-12031':f},self.jobs(),self.source_run(),Path(tmp),NOW);self.assertFalse((Path(tmp)/'FL-12031.json').exists());self.assertIsNotNone(next(x for x in r['countyDatasets'] if x['countyID']=='FL-12031')['failure'])
 def test_context_failure_does_not_discard_independent_primary_intake(self):
  f=self.feed();f['sources'].append({'source':'news','status':'failed'});f['revision']=d.digest({k:v for k,v in f.items() if k!='revision'})
  with tempfile.TemporaryDirectory() as tmp:
   r=p.publish({'FL-12031':f},self.jobs(),self.source_run(),Path(tmp),NOW);row=next(x for x in r['countyDatasets'] if x['countyID']=='FL-12031');self.assertEqual(row['deliveryStatus'],'updated_partial_research');self.assertEqual(row['latestAttemptIssues'],[{'source':'news','status':'failed'}]);self.assertEqual(row['sourceWarnings'][0]['status'],'failed')
 def test_older_source_run_cannot_rewrite_newer_delivery(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p.publish({'FL-12031':self.feed()},self.jobs(),self.source_run(),root,NOW);run=self.source_run();run['id']=122
   with self.assertRaises(ValueError):p.publish({},self.jobs(),run,root,NOW)
 def test_source_failure_not_published_and_stale_snapshot_explicit(self):
  f=self.feed();f['sources'][0]['status']='failed';f['revision']=d.digest({k:v for k,v in f.items() if k!='revision'})
  with tempfile.TemporaryDirectory() as tmp:
   p.publish({'FL-12031':f},self.jobs(),self.source_run(),Path(tmp),NOW);self.assertFalse((Path(tmp)/'FL-12031.json').exists())
  f=self.feed();f['sources'][0].update(status='stale_snapshot',sourceUpdatedAt='2026-08-31');f['revision']=d.digest({k:v for k,v in f.items() if k!='revision'})
  with tempfile.TemporaryDirectory() as tmp:
   r=p.publish({'FL-12031':f},self.jobs(),self.source_run(),Path(tmp),NOW);row=next(x for x in r['countyDatasets'] if x['countyID']=='FL-12031');self.assertEqual(row['sourceWarnings'][0]['status'],'stale_snapshot');self.assertFalse(row['coverageComplete'])
class Nassau(unittest.TestCase):
 def html(self,status='In Planning Review',total=1,url=None):
  url=url or '/NASSAU/Cap/CapDetail.aspx?Module=Planning&capID1=REC26&capID2=00000&capID3=123&agencyCode=NASSAU'
  return '<p>'+str(total)+' Record results matching your search results</p><table id="gdvPermitList"><tr><td><a id="x_hlPermitNumber" href="'+url+'"><span id="x_lblPermitNumber1">PD-26-1</span></a><span id="x_lblStatus">'+status+'</span><span id="x_lblUpdatedTime">12/10/2026</span><span id="x_lblProjectName">Development</span><span id="x_lblType">PUD</span></td></tr></table>'
 def parse(self,html):return n.parse(html,NOW.isoformat(),NOW.date()-timedelta(days=14),NOW.date())
 def test_exact_record_and_event_not_work_date(self):
  r=self.parse(self.html())[0][0];self.assertEqual(r['county_id'],'FL-12089');self.assertIsNone(r['coordinates']);self.assertIsNone(r['physicalWorkDates']);self.assertFalse(r['applicationEvents'][0]['physicalWorkDate'])
 def test_terminal_application_held(self):self.assertEqual(self.parse(self.html(status='Withdrawn'))[0],[])
 def test_missing_count_truncation_or_wrong_record_link_rejected(self):
  for html in ['maintenance','<p>Access Denied</p>',self.html(total=2),self.html(url='https://evil.example/CapDetail.aspx')]:
   with self.assertRaises(ValueError):self.parse(html)
 def test_empty_notice_requires_confirmed_search_window(self):
  notice='Your search returned no results. Please modify your search criteria and try again.'
  html='<input id="x_txtGSStartDate" value="11/26/2026"><input id="x_txtGSEndDate" value="12/10/2026">'+notice
  self.assertEqual(self.parse(html),([],[]))
  with self.assertRaises(ValueError):self.parse(notice)
  with self.assertRaises(ValueError):self.parse(html.replace('11/26/2026','11/25/2026'))
 def test_explicit_zero_vs_missing_form(self):
  self.assertEqual(self.parse('<p>0 Record results matching your search results</p>'),([],[]))
  with self.assertRaises(ValueError):n.form('<p>Login required</p>')
if __name__=='__main__':unittest.main()
