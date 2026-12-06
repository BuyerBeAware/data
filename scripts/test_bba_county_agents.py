import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
import bba_county_agents as county
import bba_regional_transport as transport
import bba_pin_qc as qc

ROOT=Path(__file__).resolve().parents[1]
COUNTIES=json.loads((ROOT/'config/county-agents/nefl.json').read_text())['counties']

def pin():
    return dict(projectId='test',title='Test',type='Road',status='Unknown',plannedYear='Not provided',
        details='Test scope',schedule='Not provided',sourceURL='https://nflroads.com/ProjectDetails.aspx?p=1',
        latitude=30,longitude=-81.5,countyID='FL-12109',locationPrecision='estimated',
        locationEstimateBasis='Official representative area',locationEvidenceURLs=['https://nflroads.com/'],locationReviewedAt='2026-12-01')

class CountySets(unittest.TestCase):
    def test_all_counties_same_roles_different_state(self):
        self.assertEqual(len(COUNTIES),7);self.assertEqual(len({c['id'] for c in COUNTIES}),7)
        roles=COUNTIES[0]['agent_set']['roles']
        self.assertTrue(all(c['agent_set']['roles']==roles for c in COUNTIES))
        for c in COUNTIES:
            self.assertEqual(c['id'],'FL-'+c['geoid'])
            self.assertIn(c['name'],county.followups(c,{'records':[{'id':'x','record_number':'A1'}]})[0]['queries'][0])
    def test_missing_adapters_explicit(self):
        for c in COUNTIES:
            if c['id'] in {'FL-12003','FL-12089','FL-12107'}:self.assertFalse(c['agent_set']['structured_intake'])

class Transport(unittest.TestCase):
    def project(self):
        return dict(id='fdot-422938-7',title='St. Johns Loop is not a county field',county='Clay, St. Johns',
                    financial_project_ids=['422938-7'],source_url='https://nflroads.com/ProjectDetails.aspx?p=1')
    def test_scope_from_fields_not_title(self):
        p=self.project();p['county']='Duval'
        self.assertEqual(transport.reconcile([p],COUNTIES)[0]['countyIDs'],['FL-12031'])
    def test_scope_outside_region_retained(self):
        p=self.project();p['county']='Flagler, Volusia'
        r=transport.reconcile([p],COUNTIES)[0]
        self.assertTrue(r['crossCounty']);self.assertEqual(r['agencyCountyNames'],'Flagler, Volusia')
        self.assertEqual(r['countyIDs'],['FL-12035'])
    def test_full_segment_only_and_no_geometry(self):
        p=self.project();a=pin();a['financialProjectID']='422938-8'
        r=transport.reconcile([p],COUNTIES,[a])[0]
        self.assertTrue(r['crossCounty']);self.assertEqual(r['matchedPinIDs'],[]);self.assertIsNone(r['geometry'])
        a['financialProjectID']='422938-7';self.assertEqual(transport.reconcile([p],COUNTIES,[a])[0]['matchedPinIDs'],['test'])
    def test_conflicting_identity_not_joined(self):
        p=self.project();p['identity_conflict']=True;a=pin();a['financialProjectID']='422938-7'
        self.assertEqual(transport.reconcile([p],COUNTIES,[a])[0]['matchedPinIDs'],[])
    def test_corridor_no_segment_date_inheritance(self):
        r=transport.corridor('<p>will cross parts of Duval, \r\n Clay and St. Johns counties</p>','2026-12-01')
        self.assertEqual(len(r['countyIDs']),3);self.assertIsNone(r['schedule'])
        with self.assertRaises(ValueError):transport.corridor('Duval only','2026-12-01')

class PinQC(unittest.TestCase):
    def test_failure_diagnostic_identifies_pin_and_keeps_failure(self):
        report={'hardFailures':[{'recordID':'NZVAR2026000027','reason':'point_outside_claimed_county'}],'boundaryErrors':[]}
        old=copy.deepcopy(report);lines=qc.diagnostics(report)
        self.assertIn('NZVAR2026000027',lines[0]);self.assertIn('point_outside_claimed_county',lines[0]);self.assertEqual(report,old)
    def test_unavailable_boundary_diagnostic_not_reported_as_pass(self):
        lines=qc.diagnostics({'hardFailures':[],'boundaryErrors':[{'countyID':'FL-12031','error':'Source unavailable'}]})
        self.assertIn('NOT VERIFIED',lines[0]);self.assertIn('FL-12031',lines[0])

    def test_current_feed_structural_pass_not_accuracy_claim(self):
        r=qc.audit([pin()],COUNTIES)
        self.assertEqual(r['hardFailures'],[])
        self.assertIn('evidence_review_pending',r['status'])
    def test_removed_moved_county_regression(self):
        p=pin();m=copy.deepcopy(p);m['longitude']+=.01
        self.assertTrue(qc.audit([m],COUNTIES,[p])['hardFailures'])
        self.assertTrue(qc.audit([],COUNTIES,[p])['hardFailures'])
        m=copy.deepcopy(p);m['countyID']='FL-12031'
        self.assertTrue(qc.audit([m],COUNTIES,[p])['hardFailures'])
    def test_duplicate_invalid_infinite_coordinates(self):
        self.assertTrue(qc.audit([pin(),pin()],COUNTIES)['hardFailures'])
        for val in (float('nan'),float('inf'),True,None):
            p=pin();p['latitude']=val;self.assertTrue(qc.audit([p],COUNTIES)['hardFailures'])
    def test_polygon_and_estimate_evidence(self):
        rings={'FL-12109':[[[-82,29],[-81,29],[-81,31],[-82,31],[-82,29]]]}
        self.assertFalse(qc.audit([pin()],COUNTIES,county_rings=rings)['hardFailures'])
        p=pin();p['latitude']=32
        self.assertTrue(qc.audit([p],COUNTIES,county_rings=rings)['hardFailures'])
        p=pin();p['locationEvidenceURLs']=[]
        self.assertTrue(qc.audit([p],COUNTIES)['hardFailures'])
    def test_credentials_and_private_link_blocked(self):
        self.assertFalse(qc.https('https://user:pass@example.com/'))
        with patch('bba_pin_qc.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            self.assertEqual(qc.check_link('https://example.com')['status'],'blocked_nonpublic_address')
    def test_work_year_without_evidence_needs_review(self):
        p=pin();p['plannedYear']='2031'
        r=qc.audit([p],COUNTIES)
        self.assertTrue(any('timing_evidence' in x for x in r['queue'][0]['issues']))
    def test_input_unmodified(self):
        p=pin();old=copy.deepcopy(p);qc.audit([p],COUNTIES);self.assertEqual(p,old)

if __name__=='__main__':unittest.main()
