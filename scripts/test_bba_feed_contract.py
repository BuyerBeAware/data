import copy,json,unittest
from pathlib import Path
import bba_feed_contract as c
import bba_display_policy as policy
ROOT=Path(__file__).resolve().parents[1]
class ConsumerContract(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.feed=json.loads((ROOT/'feeds/beta-v2.json').read_text());cls.config=json.loads(c.CONFIG.read_text())
 def bad(self,edit):
  d=copy.deepcopy(self.feed);edit(d)
  with self.assertRaises((c.ContractError,ValueError)):c.validate(d,self.feed)
 def test_live_v2_accepts_fresh_install_and_cached_previous(self):
  self.assertEqual(c.validate(self.feed,self.feed)['status'],'consumer_contract_passed')
  self.assertFalse(c.validate(self.feed)['factualAccuracyVerified'])
 def test_both_feed_contracts_accept_with_reviewed_retirements(self):
  for name in ['beta.json','beta-v2.json']:
   d=json.loads((ROOT/'feeds'/name).read_text());d=policy.apply_output(d,previous=d)
   self.assertEqual(c.validate(d,d)['status'],'consumer_contract_passed')
 def test_reproduces_missing_ENCERT_retirement_failure(self):
  def edit(d):d['displayExclusions']=[x for x in d['displayExclusions'] if x['projectId']!='ENCERT2026000016']
  self.bad(edit)
 def test_prior_cache_only_identity_needs_explicit_retirement(self):
  prior=copy.deepcopy(self.feed);r=copy.deepcopy(prior['projects'][0]);r['projectId']='cache-only-example';prior['projects'].append(r)
  with self.assertRaises(c.ContractError):c.validate(self.feed,prior)
  fresh=copy.deepcopy(self.feed);fresh['displayExclusions'].append({'projectId':r['projectId'],'disposition':'withdrawn','sourceURL':'https://webapp.sjcfl.us/CSubmitalWeb/Record?ApplNum=example','checkedAt':fresh['generatedAt']})
  self.assertEqual(c.validate(fresh,prior)['status'],'consumer_contract_passed')
 def test_coordinate_shift_rejected_even_inside_county_bounds(self):self.bad(lambda d:d['projects'][0].update(latitude=d['projects'][0]['latitude']+.0001))
 def test_approved_host_and_exact_app_path_required(self):
  self.bad(lambda d:d['projects'][0].update(sourceURL='https://example.com/record'))
  self.bad(lambda d:d['projects'][0].update(sourceURL='https://webapp.sjcfl.us/untrusted'))
 def test_credentials_and_HTTP_rejected(self):
  for url in ['http://webapp.sjcfl.us/CSubmitalWeb/Record','https://u:p@webapp.sjcfl.us/CSubmitalWeb/Record']:
   self.bad(lambda d:d['projects'][0].update(sourceURL=url))
 def test_optional_boolean_cannot_be_a_string(self):self.bad(lambda d:d['projects'][0].update(reviewOnly='true'))
 def test_null_required_field_rejected(self):self.bad(lambda d:d['projects'][0].update(title=None))
 def test_nested_evidence_event_schema_matches_decodable(self):
  self.bad(lambda d:d['projects'][0].update(evidenceEvents=[{'date':2026,'kind':'Issued','summary':'Permit','sourceURL':'https://example.com','checkedAt':d['generatedAt']}]))
 def test_boolean_coordinate_and_nan_rejected(self):
  self.bad(lambda d:d['projects'][0].update(latitude=True))
  self.bad(lambda d:d['projects'][0].update(latitude=float('nan')))
 def test_duplicate_county_and_project_rejected(self):
  self.bad(lambda d:d['counties'].append(d['counties'][0]))
  self.bad(lambda d:d['projects'].append(copy.deepcopy(d['projects'][0])))
 def test_unknown_county_and_empty_county_rejected(self):
  for value in ['FL-12031','']:
   self.bad(lambda d:d['projects'][0].update(countyID=value))
 def test_only_raw_GIS_is_not_human_location_evidence(self):
  self.bad(lambda d:d['projects'][0].update(locationPrecision='estimated',locationEvidenceURLs=['https://maps.coj.net/coj/rest/services/X/MapServer/0/query']))
 def test_missing_estimate_date_and_basis_rejected(self):
  self.bad(lambda d:d['projects'][0].update(locationPrecision='estimated',locationReviewedAt='not-a-date'))
  self.bad(lambda d:d['projects'][0].update(locationPrecision='estimated',locationEstimateBasis=' '))
 def test_wrong_envelope_and_future_generation_rejected(self):
  self.bad(lambda d:d.update(audience='production'))
  self.bad(lambda d:d.update(generatedAt='2099-01-01T00:00:00Z'))
 def test_invalid_retirement_and_lost_cached_ledger_rejected(self):
  self.bad(lambda d:d['displayExclusions'][0].update(sourceURL='https://example.com'))
  self.bad(lambda d:d['displayExclusions'].pop())
 def test_false_object_retirement_list_not_treated_as_absent(self):
  for value in [{},False,'']:
   self.bad(lambda d:d.update(displayExclusions=value))
 def test_retired_id_cannot_be_reintroduced(self):
  def edit(d):
   r=copy.deepcopy(d['projects'][0]);r['projectId']=d['displayExclusions'][0]['projectId'];d['projects'].append(r)
  self.bad(edit)
 def test_two_fresh_publication_envelopes_preserve_app_acceptance(self):
  first=policy.apply_output({'projects':self.feed['projects'],'schemaVersion':1,'audience':'bba-beta','counties':self.feed['counties'],'generatedAt':self.feed['generatedAt']},previous=self.feed)
  second=policy.apply_output({k:v for k,v in first.items() if k!='displayExclusions'},previous=first)
  c.validate(first,self.feed);c.validate(second,first)
  self.assertEqual(first['projects'],second['projects']);self.assertEqual(first['displayExclusions'],second['displayExclusions'])
if __name__=='__main__':unittest.main()
