import unittest,json
from pathlib import Path
import bba_display_policy as p
import bba_publish_feed as publish
class ActiveDisplayTests(unittest.TestCase):
 def row(self,**values):return dict(projectId='example',title='New development',type='Development Application',status='Application listed',details='A neighbor withdrew an unrelated case. Failed inspection is not final denial.',sourceURL='https://webapp.sjcfl.us/CSubmitalWeb/Record?ApplNum=example',**values)
 def test_terminal_current_statuses(self):
  for status in ['Withdrawn','Application withdrawn on November 19','Denied','Permit denied','Rejected','Cancelled','Canceled','Abandoned','Void','Revoked','Expired','Superseded','Terminated','Application failed','County permit: Withdrawn']:
   r=self.row();r['status']=status;self.assertIsNotNone(p.reason(r,[]),status)
 def test_not_terminal(self):
  for status in ['Approved','Approved with conditions','Not denied','Denial recommended','Withdrawal requested','Failed inspection','Review completed','Administratively closed','Complete','On hold','Paused','Active construction']:
   r=self.row();r['status']=status;self.assertIsNone(p.reason(r,[]),status)
 def test_exact_scope_and_physical_completion(self):
  r=self.row();r['applicationDisposition']='withdrawn';self.assertEqual(p.reason(r,[]),'withdrawn')
  r=self.row();r['constructionStatus']='Completed';self.assertEqual(p.reason(r,[]),'completed')
  r=self.row();r['title']='Shopping center (WITHDRAWN)';self.assertEqual(p.reason(r,[]),'withdrawn')
  r=self.row();r['details']='Agency record status (not confirmation of physical completion): Denied';self.assertEqual(p.reason(r,[]),'denied')
 def test_retirement_registry_blocks_stale_reintroduction(self):
  r=self.row();r['projectId']='NZVAR2026000027';active,retired=p.partition([r]);self.assertEqual(active,[]);self.assertEqual(retired[0]['disposition'],'withdrawn')
 def test_no_historical_list_in_display_output(self):
  a=self.row();b=self.row();b['projectId']='withdrawn';b['status']='Withdrawn'
  out=p.apply_output({'projects':[a,b],'researchProjects':[b]})
  self.assertEqual(out['projects'],[a]);self.assertEqual(out['researchProjects'],[]);self.assertIn('withdrawn',{x['projectId'] for x in out['displayExclusions']})
  self.assertEqual(p.apply_output(out),out)
 def test_qc_only_allows_sourced_inactive_baseline_removal(self):
  import bba_pin_qc as qc
  old=self.row();old['status']='Withdrawn'
  counties=[{'id':'FL-12109'}]
  self.assertEqual(qc.audit([],counties,baseline=[old])['hardFailures'],[])
  old['status']='Application listed'
  self.assertEqual(qc.audit([],counties,baseline=[old])['hardFailures'],[{'recordID':'example','reason':'protected_pin_removed'}])
if __name__=='__main__':unittest.main()
