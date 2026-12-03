import unittest,json,tempfile,copy
from pathlib import Path
from bba_publish_clay_curated import publish,ID,ROOT
class CuratedClayTests(unittest.TestCase):
 def setup_root(self,folder,include=False):
  root=Path(folder);(root/'feeds').mkdir();row=json.loads((ROOT/'config/clay-curated/laurelton.json').read_text())['projects'][0];old=dict(row);old.update(projectId='existing-clay-pin',title='Existing Clay project',latitude=30.05,longitude=-81.8)
  data={'schemaVersion':1,'audience':'bba-beta','counties':['FL-12109','FL-12035','FL-12019'],'generatedAt':'2026-12-01T00:00:00Z','revision':'a'*64,'coverage':{'scope':'existing metadata'},'researchProjects':[{'id':'keep-me'}],'projects':[old]+([copy.deepcopy(row)] if include else [])};(root/'feeds/beta-v2.json').write_text(json.dumps(data));return root,row,data
 def test_addition_preserves_every_old_pin_and_metadata(self):
  with tempfile.TemporaryDirectory() as folder:
   root,row,old=self.setup_root(folder);out,changes=publish(root,row);self.assertEqual(changes['added'],1);self.assertEqual(out['projects'][0],old['projects'][0]);self.assertEqual(out['coverage'],old['coverage']);self.assertEqual(out['researchProjects'],old['researchProjects']);self.assertTrue((root/'feeds/history-v2'/('a'*64+'.json')).exists())
 def test_existing_point_move_is_withheld(self):
  with tempfile.TemporaryDirectory() as folder:
   root,row,old=self.setup_root(folder,True);row['longitude']+=.001;out,changes=publish(root,row);self.assertEqual(len(changes['withheld']),1);self.assertEqual(out['projects'][1],old['projects'][1])
 def test_unreviewed_identity_rejected(self):
  with tempfile.TemporaryDirectory() as folder:
   root,row,old=self.setup_root(folder);row['projectId']='different'
   with self.assertRaises(ValueError):publish(root,row)
 def test_no_exact_year_or_physical_date_assigned(self):
  row=json.loads((ROOT/'config/clay-curated/laurelton.json').read_text())['projects'][0];self.assertEqual(row['plannedYear'],'Not provided')
  for key in ['projectedStartDate','projectedCompletionDate','applicationCompletedDate']:self.assertNotIn(key,row)
if __name__=='__main__':unittest.main()
