import copy,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import Mock,patch
import bba_county_datasets as d
class Datasets(unittest.TestCase):
 def zoning(self,status='PENDING'):
  return {'TrackingNumer':'Z-12','ApplicationNumber':'PUD-26-12','Address':'1 MAIN ST','Status':status,'Ordinances':['2026-12'],'HearingDate':['Council: 12/08/2026'],'DocumentsAttachments':[{'DocType':'STAFF REPORT.pdf','Description':'Staff report'},{'DocType':'OWNERSHIP AFFIDAVIT.pdf','Description':'Private contact'}],'ApplicantEmail':'DO NOT COPY'}
 def statuses(self):return [{'StatusType':k,'StatusName':v} for k,vs in d.ZONING_STATUS.items() for v in vs]
 def erp(self):return {'attributes':{'OBJECTID':1,'COUNTY':'Baker','OFFCL_PRMT_ID':123,'SEQ_NO':2,'LINK':'https://permitting.sjrwmd.com/ep/#/prmtInfo?offclId=123&seqNo=2','PRMT_STTS':'Issued','PRMT_STAGE':'Construction','PRMT_PROJ_NM':'Site','RECV_DT':1780000000000,'PRMT_DECISION_DT':1780000000000}}
 def normalize(self,f=None):return d.normalize_erp([f or self.erp()],'FL-12003','2026-12-10T12:00:00+00:00','2026-08-31',datetime(2026,12,10,tzinfo=timezone.utc))
 def test_zoning_exact_identity_and_no_work_date_or_location_inference(self):
  row=d.normalize_zoning([self.zoning()],self.statuses(),'now')[0][0]
  self.assertEqual(row['id'],'FL-12031:jax-zoning:Z-12');self.assertIsNone(row['coordinates']);self.assertIsNone(row['physicalWorkDates']);self.assertEqual(row['applicationEvents'][0]['physicalWorkDate'],False)
 def test_project_documents_only_no_contact_replication(self):
  row=d.normalize_zoning([self.zoning()],self.statuses(),'now')[0][0];self.assertEqual(len(row['documents']),1);self.assertNotIn('DO NOT COPY',json.dumps(row));self.assertNotIn('AFFIDAVIT',json.dumps(row))
 def test_active_endpoint_and_reviewed_status_both_required(self):
  rows,held=d.normalize_zoning([self.zoning('WITHDRAWN')],self.statuses()+[{'StatusType':'Z','StatusName':'WITHDRAWN'}],'now');self.assertEqual(rows,[]);self.assertEqual(len(held),1)
  self.assertEqual(d.normalize_zoning([self.zoning()], [{'StatusType':'L','StatusName':'FEE PAID'}],'now')[0],[])
 def test_duplicate_or_bad_identity_rejected(self):
  a=self.zoning()
  with self.assertRaises(ValueError):d.normalize_zoning([a,a],self.statuses(),'now')
  a['TrackingNumer']='Z-../bad'
  with self.assertRaises(ValueError):d.normalize_zoning([a],self.statuses(),'now')
 def test_hist_preservation_not_in_development_scope(self):
  a=self.zoning('PROCESSED');a['TrackingNumer']='H-1';self.assertEqual(d.normalize_zoning([a],self.statuses(),'now'),([],[]))
 def test_response_schema_change_not_empty_success(self):
  for x in ({'error':'blocked'},None,'login'):
   with self.assertRaises(ValueError):d.normalize_zoning(x,self.statuses(),'now')
  with self.assertRaises(ValueError):d.normalize_zoning([],[], 'now')
 def test_erp_issued_not_physical_work(self):
  r=self.normalize()[0][0];self.assertEqual(r['record_number'],'123/2');self.assertFalse(r['sourceStatusCurrent']);self.assertIsNone(r['physicalWorkDates']);self.assertFalse(r['activeListObserved']);self.assertEqual(r['applicationEvents'][0]['kind'],'application_received')
 def test_erp_link_must_be_agency_supplied_and_match_exact_sequence(self):
  for url in [None,'https://evil.example/ep/#/prmtInfo?offclId=123&seqNo=2','https://permitting.sjrwmd.com/ep/#/prmtInfo?offclId=123&seqNo=3']:
   f=self.erp();f['attributes']['LINK']=url;self.assertEqual(self.normalize(f)[0],[])
  self.assertEqual(self.normalize()[0][0]['source_urls'],[self.erp()['attributes']['LINK']])
 def test_erp_terminal_closed_and_expired_held(self):
  for status in ['Withdrawn','Denied','Closed','Completed']:
   f=self.erp();f['attributes']['PRMT_STTS']=status;self.assertEqual(self.normalize(f)[0],[])
  f=self.erp();f['attributes']['PRMT_EXPIR_DT']=1700000000000;self.assertEqual(self.normalize(f)[0],[])
 def test_multipart_permit_collapses_only_identical_facts(self):
  a=self.erp();b=copy.deepcopy(a);b['attributes']['OBJECTID']=2
  args=('FL-12003','now','2026-08-31',datetime(2026,12,10,tzinfo=timezone.utc))
  self.assertEqual(len(d.normalize_erp([a,b],*args)[0]),1)
  b['attributes']['PRMT_STTS']='Withdrawn';rows,held=d.normalize_erp([a,b],*args);self.assertEqual(rows,[]);self.assertIn('Conflicting',held[0]['reason'])
 def test_wrong_county_or_bad_permit_rejected(self):
  for key,val in [('COUNTY','Duval'),('OFFCL_PRMT_ID',True),('SEQ_NO',None)]:
   f=self.erp();f['attributes'][key]=val
   with self.assertRaises(ValueError):self.normalize(f)
 def test_missing_or_truncated_erp_page_fails(self):
  s=Mock();meta={'editingInfo':{'dataLastEditDate':1788209670289}}
  with patch.object(d.discovery,'request_json',side_effect=[meta,{'objectIds':[1]},{'features':[]}]):
   with self.assertRaisesRegex(ValueError,'Missing ERP'):d.collect_erp(s,'FL-12003','now',datetime(2026,12,10,tzinfo=timezone.utc))
 def test_stale_snapshot_preserved_as_stale(self):
  meta={'editingInfo':{'dataLastEditDate':1788209670289}}
  with patch.object(d.discovery,'request_json',side_effect=[meta,{'objectIds':[1]},{'features':[self.erp()]}]):
   rows,held,source=d.collect_erp(None,'FL-12003','now',datetime(2026,12,10,tzinfo=timezone.utc));self.assertEqual(source['status'],'stale_snapshot');self.assertFalse(source['coverageComplete']);self.assertGreater(source['sourceAgeDays'],30)
 def test_source_failure_is_visible_not_zero_coverage(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(d,'collect_erp',side_effect=ValueError('403 blocked')):
   r=d.supplement({'id':'FL-12003'},Path(tmp));self.assertEqual(r['sources'][0]['status'],'failed');self.assertEqual(r['records'],[])
 def test_dataset_county_isolation_archive_terminal_and_no_geometry(self):
  county={'id':'FL-12003','name':'Baker','coverage_gaps':['local permits missing']};r=self.normalize()[0][0];old=copy.deepcopy(r);old['id']='old';old['in_current_snapshot']=False;terminal=copy.deepcopy(r);terminal['id']='withdrawn';terminal['status']='Withdrawn'
  report={'county_id':county['id'],'records':[r,old,terminal],'coverage':[]};extra={'countyID':county['id'],'records':[],'withheld':[],'sources':[],'generatedAt':'now'}
  out=d.dataset(county,report,extra);self.assertEqual(len(out['records']),1);self.assertFalse(out['mapPublicationAllowed']);self.assertFalse(out['coverageComplete']);self.assertIsNone(out['records'][0]['coordinates'])
  report['records'][0]['county_id']='FL-12031'
  with self.assertRaises(ValueError):d.dataset(county,report,extra)
 def test_dataset_deterministic_and_inputs_unchanged(self):
  county={'id':'FL-12003','name':'Baker','coverage_gaps':[]};report={'county_id':county['id'],'records':[],'coverage':[]};extra={'countyID':county['id'],'records':self.normalize()[0],'withheld':[],'sources':[],'generatedAt':'now'};before=copy.deepcopy(extra);self.assertEqual(d.dataset(county,report,extra),d.dataset(county,report,extra));self.assertEqual(extra,before)
if __name__=='__main__':unittest.main()
