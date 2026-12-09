import unittest,tempfile,json
from pathlib import Path
import bba_display_policy as p
class Continuity(unittest.TestCase):
 def ledger(self):return {'projectId':'retired-case','disposition':'withdrawn','sourceURL':'https://example.com/case','checkedAt':'2026-12-07T12:00:00Z'}
 def row(self,key):return {'projectId':key,'title':'Project','type':'Development Application','status':'Application listed','details':'Source record','sourceURL':'https://example.com/case'}
 def test_new_envelope_carries_prior_retirements_without_source_repeat(self):
  with tempfile.TemporaryDirectory() as d:
   prior={'projects':[self.row('active')],'displayExclusions':[self.ledger()]}
   fresh={'projects':[self.row('active')]}
   a=p.apply_output(fresh,root=Path(d),previous=prior)
   self.assertIn(self.ledger(),a['displayExclusions']);self.assertEqual(a['projects'],fresh['projects'])
   b=p.apply_output({'projects':a['projects']},root=Path(d),previous=a)
   self.assertEqual(a,b)
 def test_retired_case_not_resurrected_from_stale_source_or_research(self):
  with tempfile.TemporaryDirectory() as d:
   r=self.row('retired-case');out=p.apply_output({'projects':[r,self.row('active')],'researchProjects':[r]},root=Path(d),previous={'displayExclusions':[self.ledger()]})
   self.assertEqual([x['projectId'] for x in out['projects']],['active']);self.assertEqual(out['researchProjects'],[])
 def test_previously_reviewed_legacy_ids_have_compatibility_metadata(self):
  required={'ENCERT2026000016','ENCERT2026000014','ENCERT2026000015','ENCERT2026000012','NZVAR2022000008','TOWER2024000004','NZVAR2026000027'}
  self.assertTrue(required.issubset({r['projectId'] for r in p.exclusions()}))
if __name__=='__main__':unittest.main()
