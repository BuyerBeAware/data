import unittest
from bba_clay_deep_dive import groups,sanitize_detail,normalize,candidate,CaseIdentityError
ID='6e20eea5-39ea-4549-a0ce-c4c90488c791'
def feature(number='DEV_PLN1224-00085'):
 return {'attributes':{'OBJECTID':1,'MODULENAME':'PlanManagement','CASEID':ID,'CASENUMBER':number,'WORKCLASS':'Commercial Development Plan','PROJECTNAME':'Hyland Trail Amenity Center','SpatialID':'009338-002-00'},'geometry':{'x':-81.7,'y':30}}
class ClayDeepTests(unittest.TestCase):
 def test_history_events_deduplicate_by_case_not_oid(self):
  c=groups([{'layer':37,'features':[feature(),feature()]},{'layer':41,'features':[feature()]}]);self.assertEqual(len(c),1);self.assertEqual(len(c[ID]['features']),3)
 def test_conflicting_case_number_rejected(self):
  with self.assertRaises(ValueError):groups([{'layer':37,'features':[feature(),feature('OTHER2026001')]}])
 def test_public_detail_identity_and_privacy(self):
  payload={'Success':True,'Result':{'PlanId':ID,'PlanNumber':'DEV_PLN1224-00085','PlanStatus':'Construction Plan Approved','CompleteDate':'2025-11-25','AssignedToEmail':'PRIVATE','UnPaidFees':123,'IsLoggedIn':False}}
  d=sanitize_detail(payload,ID,'DEV_PLN1224-00085',b'source');self.assertNotIn('PRIVATE',str(d));self.assertNotIn('UnPaidFees',d['result'])
  with self.assertRaises(CaseIdentityError):sanitize_detail(payload,'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','DEV_PLN1224-00085',b'source')
 def test_plan_completion_never_physical_completion(self):
  c=groups([{'layer':37,'features':[feature()]}])[ID];d={'result':{'PlanStatus':'Construction Plan Approved','CompleteDate':'2025-11-25','ProjectName':'Hyland Trail Amenity Center'}};r=normalize(c,d,None,[])
  self.assertFalse(r['physicalWorkDatesVerified']);self.assertNotIn('projectedCompletionDate',r);self.assertNotIn('constructionStatus',r);self.assertEqual(r['planEvents'][0]['kind'],'Plan review completed')
 def test_denied_withdrawn_expired_not_active_proposals(self):
  c=groups([{'layer':37,'features':[feature()]}])[ID]
  for status in ['Denied','Withdrawn','Review Expired','Void','Approval Expired','Admin Closed']:
   self.assertTrue(normalize(c,{'result':{'PlanStatus':status}},None,[])['excludeAsActiveProposal'])
 def test_point_requires_claimed_county(self):
  c=groups([{'layer':37,'features':[feature()]}])[ID];county=[[[-82,29],[-81,29],[-81,31],[-82,31],[-82,29]]]
  self.assertIsNotNone(candidate(c,None,county));c['features'][0]['geometry']['x']=-80;self.assertIsNone(candidate(c,None,county))
 def test_inspections_do_not_become_planning_cases(self):
  f=feature();f['attributes']['MODULENAME']='InspectionManagement'
  with self.assertRaises(ValueError):groups([{'layer':37,'features':[f]}])
if __name__=='__main__':unittest.main()
