import unittest
from bba_nefl_expansion import day,permit_url,safe_geometry,permit_point,normalize_permits,normalize_work
class RegionalIntakeTests(unittest.TestCase):
 def test_dates_reject_nonfinite_and_bool(self):
  for x in [None,True,float('nan'),'2027',-999999999999999]:self.assertIsNone(day(x))
 def test_link_requires_exact_identity(self):
  a={'OFFCL_PRMT_ID':12,'SEQ_NO':3,'LINK':'https://permitting.sjrwmd.com/ep/#/prmtInfo?offclId=12&seqNo=3'}
  self.assertIsNotNone(permit_url(a));a['SEQ_NO']=4;self.assertIsNone(permit_url(a))
 def test_geometry_rejects_invalid_coordinates(self):
  for x in [float('nan'),None,'-81',True]:self.assertFalse(safe_geometry({'rings':[[[x,30],[-81,30]]]},'rings'))
 def test_polygon_hole_and_wrong_county(self):
  g={'rings':[[[-81.8,30],[-81.6,30],[-81.6,30.2],[-81.8,30.2],[-81.8,30]],[[-81.75,30.05],[-81.65,30.05],[-81.65,30.15],[-81.75,30.15],[-81.75,30.05]]]}
  p=permit_point(g,g['rings'][:1]);self.assertIsNotNone(p)
  self.assertFalse(-81.75<p['longitude']<-81.65 and 30.05<p['latitude']<30.15)
  self.assertIsNone(permit_point(g,[[[-82,29],[-81.9,29],[-81.9,29.1],[-82,29.1],[-82,29]]]))
 def test_fiscal_year_never_becomes_work_year(self):
  f={'attributes':{'COUNTY_NAME':'BAKER','WPITEM':'123456','WPITMSEG':'1','DESCRIPTION':'Existing road resurfacing','PROJECT_TYPE':'RESURFACING','LOC_ERROR':'NO ERROR','PHASE_NAME':'DESIGN','FISCAL_YEAR':2031},'geometry':{'paths':[[[-82.2,30.2],[-82.1,30.2]]]}}
  b={'12003':[[[-82.3,30],[-82,30],[-82,30.4],[-82.3,30.4],[-82.3,30]]]}
  rows,held=normalize_work({'features':[f],'checkedAt':'2026-12-02','sourceUpdatedAt':'2026-09-16'},b)
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['plannedYear'],'Not provided');self.assertNotIn('projectedStartDate',rows[0]);self.assertEqual(rows[0]['constructionStatus'],'planning')
  f['attributes']['PROJECT_TYPE']='NEW ROAD CONSTRUCTION';rows,held=normalize_work({'features':[f],'checkedAt':'2026-12-02','sourceUpdatedAt':'2026-09-16'},b);self.assertFalse(rows);self.assertTrue(held)
if __name__=='__main__':unittest.main()
