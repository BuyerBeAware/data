from contextlib import redirect_stdout
from datetime import datetime,timezone,timedelta
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import bba_timing_policy as p
import bba_timing_verifier as v

AT=datetime(2026,11,29,tzinfo=timezone.utc)
CONFIG={'counties':[{'id':'FL-12109','official_pages':['https://www.sjcfl.us/projects/'],'gis':[]}]}


def row(key='COMPAMD2026000001',county='FL-12109'):
    return dict(projectId=key,countyID=county,title='Example development',type='Development Application',
                status='Application listed; work timing not verified',plannedYear='Not provided',details='Example scope',schedule='Not provided',
                latitude=30.0,longitude=-81.5,sourceURL='https://webapp.sjcfl.us/CSubmitalWeb/Record?ApplType=COMPAMD&ApplNum=2026000001',reviewOnly=True,publicationAllowed=False)


def claim(kind='planned_start',value='2027',quote=None):
    return dict(applicationID='COMPAMD2026000001',kind=kind,date=value,phase='construction',
                quote=quote or 'COMPAMD 2026-01 construction is scheduled to start in 2027.',
                sourceURL='https://www.sjcfl.us/projects/example/',checkedAt=AT.isoformat(),sourceSHA256='a'*64,method='ai_discovered_independently_source_checked')


def ledger(r,claims):return dict(schemaVersion=1,records={r['projectId']:dict(fingerprint=p.fingerprint(r),accepted=claims,state='verified_work_dates',checkedAt=AT.isoformat())})


class PolicyTests(unittest.TestCase):
    def test_supported_work_date_enriches_same_pin(self):
        r=row();result=p.enrich([r],ledger(r,[claim()]),CONFIG,AT)[0]
        self.assertEqual(result['projectedStartDate'],'2027');self.assertEqual(result['plannedYear'],'2027')
        self.assertEqual((result['projectId'],result['latitude'],result['longitude']),(r['projectId'],r['latitude'],r['longitude']))
        self.assertNotIn('projectedStartDate',r)

    def test_approval_and_funding_events_never_become_work_years(self):
        for kind in ['approval','hearing','permit_issue','filing','funding','plan_horizon']:
            r=row();c=claim(kind,'2027','COMPAMD 2026-01 '+kind+' event in 2027.')
            result=p.enrich([r],ledger(r,[c]),CONFIG,AT)[0]
            self.assertNotIn('projectedStartDate',result);self.assertEqual(result['plannedYear'],'Not provided')
            self.assertEqual(len(result['evidenceEvents']),1)

    def test_exact_record_identity_and_primary_source_required(self):
        for c in [dict(claim(),applicationID='MAJMOD2026000001'),dict(claim(),quote='MAJMOD 2026-01 construction scheduled to start in 2027.'),dict(claim(),sourceURL='https://news.example/story')]:
            with self.assertRaises(ValueError):p.check_claim(row(),c,CONFIG,AT)

    def test_model_confidence_does_not_override_missing_phase(self):
        with self.assertRaises(ValueError):p.check_claim(row(),dict(claim(),phase='design',confidence='high'),CONFIG,AT)

    def test_actual_date_cannot_be_future_or_tentative(self):
        cases=[claim('actual_start','2027','COMPAMD 2026-01 construction started in 2027.'),claim('actual_start','2026-12','COMPAMD 2026-01 construction started December 2026.'),claim('actual_start','2026','COMPAMD 2026-01 construction is expected to start in 2026.')]
        for c in cases:
            with self.assertRaises(ValueError):p.check_claim(row(),c,CONFIG,AT)

    def test_year_only_source_cannot_create_exact_day(self):
        with self.assertRaises(ValueError):p.check_claim(row(),dict(claim(),date='2027-01-01'),CONFIG,AT)

    def test_case_number_year_is_not_a_date(self):
        with self.assertRaises(ValueError):p.check_claim(row(),claim('planned_start','2026','COMPAMD 2026-01 construction is scheduled to start; date TBD.'),CONFIG,AT)
        with self.assertRaises(ValueError):p.check_claim(row(),claim('planned_start','2026','COMPAMD 2026 - 01 construction is scheduled to start; date TBD.'),CONFIG,AT)

    def test_identity_prefix_and_mixed_cases_are_not_exact_matches(self):
        for quote in ['COMPAMD20260000010 construction scheduled to start in 2027.','COMPAMD 2026-01 and MAJMOD 2026-02 construction scheduled to start in 2027.']:
            with self.assertRaises(ValueError):p.check_claim(row(),claim(quote=quote),CONFIG,AT)

    def test_shared_gis_host_is_not_authority_for_other_tenants(self):
        cfg={'counties':[{'id':'FL-12109','official_pages':[],'gis':[{'url':'https://services1.arcgis.com/county/FeatureServer/0'}]}]}
        self.assertFalse(p.official('https://services1.arcgis.com/other/FeatureServer/0/query','FL-12109',cfg))
        self.assertTrue(p.official('https://services1.arcgis.com/county/FeatureServer/0/query','FL-12109',cfg))

    def test_denied_historical_and_existing_project_targets_need_review(self):
        for r,c in [(dict(row(),status='Application denied'),claim()),(dict(row(),researchContext='The2038 target is historical, not a current approved construction schedule.'),claim(value='2038',quote='COMPAMD 2026-01 construction scheduled to start in 2038.')),(row(),claim('actual_completion','2026','COMPAMD 2026-01 original construction was completed in 2026.'))]:
            with self.assertRaises(ValueError):p.check_claim(r,c,CONFIG,AT)

    def test_other_identifier_fiscal_and_design_dates_are_not_work_dates(self):
        cases=[claim('planned_start','2027','COMPAMD 2026-01 construction scheduled to start; permit 1262027.'),claim('planned_start','2027','COMPAMD 2026-01 construction scheduled to start in fiscal 2027.'),claim('actual_completion','2026','COMPAMD 2026-01 construction drawings were completed in 2026.')]
        for c in cases:
            with self.assertRaises(ValueError):p.check_claim(row(),c,CONFIG,AT)

    def test_subphase_and_multiple_precise_dates_need_review(self):
        cases=[claim('planned_start','2027','COMPAMD 2026-01 phase 2 construction scheduled to start in 2027.'),claim('planned_start','2027-01-01','COMPAMD 2026-01 construction scheduled to start 2027-01-01 and complete 2028-01-01.')]
        for c in cases:
            with self.assertRaises(ValueError):p.check_claim(row(),c,CONFIG,AT)

    def test_conflicting_claims_do_not_change_work_fields(self):
        r=row();later=claim(value='2028',quote='COMPAMD 2026-01 construction scheduled to start in 2028.')
        result=p.enrich([r],ledger(r,[claim(),later]),CONFIG,AT)[0]
        self.assertNotIn('projectedStartDate',result);self.assertTrue(result['timingVerificationSummary']['conflicts'])

    def test_existing_agency_date_is_not_silently_overridden(self):
        r=dict(row(),projectedStartDate='2028');result=p.enrich([r],ledger(r,[claim()]),CONFIG,AT)[0]
        self.assertEqual(result['projectedStartDate'],'2028')

    def test_historic_start_alone_does_not_imply_completed_or_present(self):
        r=row();c=claim('actual_start','2025','COMPAMD 2026-01 construction started in 2025.')
        result=p.enrich([r],ledger(r,[c]),CONFIG,AT)[0]
        self.assertNotIn('projectedStartDate',result);self.assertNotIn('constructionStatus',result)

    def test_stale_agent_owned_work_fields_restore_original_baseline(self):
        r=row();book=ledger(r,[claim()]);first=p.enrich([r],book,CONFIG,AT)[0]
        expired=p.enrich([first],book,CONFIG,AT+timedelta(days=46))[0]
        self.assertNotIn('projectedStartDate',expired);self.assertEqual(expired['plannedYear'],'Not provided')
        self.assertEqual(expired['timingVerificationSummary']['state'],'evidence_expired_or_invalid')

    def test_changed_fingerprint_does_not_apply_old_claims(self):
        r=row();changed=dict(r,sourceURL='https://www.sjcfl.us/new-record')
        self.assertEqual(p.enrich([changed],ledger(r,[claim()]),CONFIG,AT),[changed])

    def test_repeat_enrichment_is_idempotent(self):
        r=row();book=ledger(r,[claim()]);one=p.enrich([r],book,CONFIG,AT)
        self.assertEqual(p.enrich(one,book,CONFIG,AT),one)

    def test_missing_start_does_not_prevent_verified_actual_completion(self):
        r=row('FL-12035:palm-coast-capital:abcde-12345:147','FL-12035')
        cfg={'counties':[{'id':'FL-12035','official_pages':[],'gis':[{'url':'https://services1.arcgis.com/test/FeatureServer/0'}]}]}
        c=dict(claim('actual_completion','2023-10-19'),applicationID=r['projectId'],sourceURL='https://services1.arcgis.com/test/FeatureServer/0/query?f=json',method='official_structured_phase_dates',fields=dict(GlobalID='abcde-12345',projphase='Complete',phasestatus='Complete',actstart=None,actend=datetime(2023,10,19,tzinfo=timezone.utc).timestamp()*1000))
        result=p.enrich([r],ledger(r,[c]),cfg,AT)[0]
        self.assertEqual(result['constructionStatus'],'Completed');self.assertNotIn('projectedStartDate',result)
        self.assertEqual(result['projectedCompletionDate'],'2023-10-19')
        c['fields']['projphase']='Design'
        with self.assertRaises(ValueError):p.check_claim(r,c,cfg,AT)


class WorkerTests(unittest.TestCase):
    def fixture(self,tmp):
        root=Path(tmp);(root/'config').mkdir();(root/'feeds').mkdir()
        (root/'config/counties.json').write_text(json.dumps(CONFIG));(root/'projects.json').write_text('PROTECTED')
        rows=[row('COMPAMD202600000'+str(i)) for i in range(1,6)]
        feed=dict(schemaVersion=1,audience='bba-beta',counties=['FL-12109'],projects=rows,researchProjects=[],revision='a'*64,generatedAt=AT.isoformat())
        for name in ['beta.json','beta-v2.json']:(root/'feeds'/name).write_text(json.dumps(feed))
        return root,rows

    def test_selection_balances_counties_and_does_not_repeat_checked_batch(self):
        rows=[row('CASE'+str(i),'FL-'+str(i%3)) for i in range(30)];book={'records':{}}
        first=v.selection(rows,book,9,AT)
        self.assertEqual(len({r['countyID'] for r in first}),3)
        for r in first:book['records'][r['projectId']]=dict(fingerprint=p.fingerprint(r),checkedAt=AT.isoformat(),nextCheckAt=(AT+timedelta(days=30)).isoformat())
        second=v.selection(rows,book,9,AT)
        self.assertFalse({r['projectId'] for r in first}&{r['projectId'] for r in second})

    def test_auth_failure_stops_further_ai_calls_and_does_not_expose_secret(self):
        class AuthenticationError(Exception):pass
        with tempfile.TemporaryDirectory() as tmp:
            root,rows=self.fixture(tmp);log=io.StringIO()
            with patch.object(v,'structured_claims',return_value=({},[])),patch.object(v,'ai_claims',side_effect=AuthenticationError('DO_NOT_LOG_KEY')) as ai,redirect_stdout(log):
                result=v.run(root,5,True,object(),AT)
            self.assertEqual(ai.call_count,1);self.assertEqual(result['lastRun']['aiStatus'],'authentication_failed')
            self.assertNotIn('DO_NOT_LOG_KEY',log.getvalue());self.assertEqual((root/'projects.json').read_text(),'PROTECTED')

    def test_independent_source_check_rejects_fabricated_quote(self):
        with tempfile.TemporaryDirectory() as tmp:
            root,rows=self.fixture(tmp)
            with patch.object(v,'structured_claims',return_value=({},[])),patch.object(v,'ai_claims',return_value=([claim()],{claim()['sourceURL']})),patch.object(v,'source_text',return_value=('Different source passage','a'*64)),redirect_stdout(io.StringIO()):
                result=v.run(root,1,True,object(),AT)
            self.assertFalse(result['records'][rows[0]['projectId']]['accepted'])
            self.assertTrue(result['records'][rows[0]['projectId']]['review'])

    def test_verified_claim_publishes_existing_pin_and_survives_county_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root,rows=self.fixture(tmp);c=claim()
            with patch.object(v,'structured_claims',return_value=({},[])),patch.object(v,'ai_claims',return_value=([c],{c['sourceURL']})),patch.object(v,'source_text',return_value=(c['quote'],'a'*64)),redirect_stdout(io.StringIO()):
                result=v.run(root,1,True,object(),AT)
            feed=json.loads((root/'feeds/beta-v2.json').read_text());self.assertEqual(len(feed['projects']),len(rows))
            self.assertEqual(feed['projects'][0]['projectedStartDate'],'2027')
            # The other publisher reapplies the same evidence to a fresh county row.
            fresh=p.enrich(rows,result,CONFIG,AT);self.assertEqual(fresh[0]['projectedStartDate'],'2027')
            self.assertEqual([(r['projectId'],r['latitude'],r['longitude']) for r in feed['projects']],[(r['projectId'],r['latitude'],r['longitude']) for r in rows])

    def test_batch_limit_fails_closed(self):
        for limit in [0,26]:
            with self.assertRaises(ValueError):v.run(Path('/not-read'),limit)

    def test_unresolved_cases_feed_back_to_other_research_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root,rows=self.fixture(tmp)
            (root/'feeds/timing-verification.json').write_text(json.dumps(dict(records={rows[0]['projectId']:dict(title=rows[0]['title'],state='candidate_needs_review',checkedAt=AT.isoformat()),rows[1]['projectId']:dict(title='Resolved case',state='verified_work_dates',checkedAt=AT.isoformat())})))
            tasks=p.followup_tasks(root)
            self.assertEqual(len(tasks),1);self.assertIn(rows[0]['projectId'],tasks[0]['query'])
            self.assertEqual(tasks[0]['recordID'],rows[0]['projectId'])
