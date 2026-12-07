"""Read-only pin audit. Link reachability is not evidence of factual accuracy.
Hard schema/identity/coordinate regressions fail; missing/stale/conflicting evidence
creates explicit review tasks. No automatic map moves, merges, removals or work dates.
"""
import bba_display_policy as display_policy
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import socket
from urllib.parse import urlsplit
import requests
from bba_county_discovery import inside, request_json, session
from bba_project_quality import gaps

ROOT=Path(__file__).resolve().parents[1]

def https(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and bool(p.hostname) and p.username is None and p.password is None and p.port in (None,443)
    except (ValueError,TypeError):return False

def check_link(url):
    if not https(url):return {'status':'blocked_url'}
    host=urlsplit(url).hostname
    try:
        addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):return {'status':'blocked_nonpublic_address'}
        # No redirect following, no credentials. A login page is not a verified source.
        with requests.get(url,timeout=(8,18),allow_redirects=False,stream=True,headers={'User-Agent':'BuyerBeAware/1.0 source quality audit'}) as r:
            data=bytearray()
            for chunk in r.iter_content(16384):
                data.extend(chunk)
                if len(data)>1_000_000:return {'status':'body_budget_exceeded','httpStatus':r.status_code}
            data=bytes(data)
            kind=r.headers.get('Content-Type','')
            text=data[:100000].decode('utf-8','ignore').lower()
            status='reachable' if r.status_code==200 else 'redirect_requires_review' if r.is_redirect else 'http_error'
            if status=='reachable' and any(t in text for t in ('sign in to continue','log in to continue','access denied','verify you are human')):status='access_or_login_page'
            return {'status':status,'httpStatus':r.status_code,'contentType':kind,'responseKind':'machine_data' if ('json' in kind or data.lstrip().startswith((b'{',b'['))) else 'document','sha256':hashlib.sha256(data).hexdigest(),
                'meaning':'Transport/link check only; project identity, passage and claims require independent evidence verification'}
    except Exception as e:return {'status':'fetch_failed','error':type(e).__name__}

def boundaries(counties):
    result={};errors=[];s=session()
    for c in counties:
        try:
            d=request_json(s,'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query',
                {'where':"GEOID='"+c['geoid']+"'",'outFields':'GEOID','returnGeometry':'true','outSR':4326,'f':'json'})
            fs=d.get('features',[])
            if len(fs)!=1 or fs[0]['attributes']['GEOID']!=c['geoid']:raise ValueError('Boundary identity mismatch')
            result[c['id']]=fs[0]['geometry']['rings']
        except Exception as e:errors.append({'countyID':c['id'],'error':str(e)[:200]})
    return result,errors

def audit(rows, counties, baseline=None, county_rings=None, now=None):
    now=now or datetime.now(timezone.utc);known={c['id'] for c in counties};seen=set();hard=[];tasks=[]
    current={};rings=county_rings or {}
    def fail(key,reason):hard.append({'recordID':key,'reason':reason})
    for row in rows:
        key=row.get('projectId');issues=[]
        if display_policy.reason(row):fail(key,'inactive_record_in_display_feed')
        if not isinstance(key,str) or not key.strip() or key in seen:fail(key,'missing_or_duplicate_identity')
        seen.add(key if isinstance(key,str) else None)
        if isinstance(key,str):current[key]=row
        county=row.get('countyID','FL-12109')
        if county not in known:fail(key,'unsupported_county')
        for field in ('title','type','status','plannedYear','details','schedule','sourceURL'):
            if not isinstance(row.get(field),str) or not row[field].strip():fail(key,'missing_app_field:'+field)
        if not https(row.get('sourceURL')):fail(key,'invalid_source_link')
        point=(row.get('longitude'),row.get('latitude'))
        valid=all(type(v) in (int,float) and math.isfinite(v) for v in point)
        if not valid or not (-180<=point[0]<=180 and -90<=point[1]<=90):fail(key,'invalid_coordinate')
        elif county in rings and not inside(point,rings[county]):fail(key,'point_outside_claimed_county')
        elif county not in rings:issues.append('county_boundary_not_checked_this_run')
        if row.get('locationPrecision')=='estimated':
            if not row.get('locationEstimateBasis') or not any(https(u) for u in row.get('locationEvidenceURLs',[])):fail(key,'estimated_location_missing_disclosure_or_evidence')
        issues.extend(gaps(row))
        stamp=row.get('locationReviewedAt')
        try:
            checked=datetime.fromisoformat(str(stamp).replace('Z','+00:00'))
            if checked.tzinfo is None:checked=checked.replace(tzinfo=timezone.utc)
            if checked>now+timedelta(days=1):issues.append('location_review_date_in_future')
            elif now-checked>timedelta(days=45):issues.append('location_evidence_stale')
        except (ValueError,TypeError):issues.append('location_review_date_missing_or_invalid')
        if row.get('plannedYear') not in (None,'','Not provided','Unknown','unknown') and not any(row.get(k) for k in ('timingEvidence','dateEvidence','constructionEvidence','scheduleEvidence')):
            issues.append('dated_filter_claim_needs_project_specific_timing_evidence_review')
        tasks.append({'recordID':key,'countyID':county,'sourceURL':row.get('sourceURL'),
            'issues':sorted(set(issues)),'factualAccuracy':'requires_evidence_review',
            'requiredChecks':['Exact legal identity and phase','Source geometry/parcel versus description and current point','Project-specific dated passage; separate approval/design/funding from construction'],
            'automaticPublication':False})
    if baseline is not None:
        for old in baseline:
            key=old['projectId'];new=current.get(key)
            if new is None:
                if not display_policy.reason(old):fail(key,'protected_pin_removed')
            elif any(old.get(k)!=new.get(k) for k in ('latitude','longitude','countyID')):fail(key,'protected_coordinate_or_county_changed')
    return {'schemaVersion':1,'generatedAt':now.isoformat(),'records':len(rows),'hardFailures':hard,
        'reviewCounts':dict(Counter(i for t in tasks for i in t['issues'])),'queue':tasks,
        'status':'failed' if hard else 'structural_checks_passed_evidence_review_pending',
        'limitations':['Does not establish field activity or surveyed footprints','Does not exercise native iOS search, clustering, tapping or share sheet','No unknown date is guessed; unresolved claims stay in the review queue']}

def run(feed,out,config,baseline=None,online=False,budget=50,state=None):
    counties=json.loads(config.read_text())['counties'];rows=json.loads(feed.read_text())['projects']
    rings,errors=boundaries(counties) if online else ({},[])
    prior=json.loads(baseline.read_text())['projects'] if baseline else None
    report=audit(rows,counties,prior,rings);report['boundaryErrors']=errors
    ledger=json.loads(state.read_text()) if state and state.exists() else {}
    urls=sorted({t['sourceURL'] for t in report['queue'] if https(t['sourceURL'])},key=lambda u:(ledger.get(u,{}).get('checkedAt',''),u))
    links=[]
    if online:
        for url in urls[:budget]:
            result=dict(url=url,checkedAt=datetime.now(timezone.utc).isoformat(),**check_link(url));ledger[url]=result;links.append(result)
    report['linkChecks']=links
    by_url={x['url']:x for x in links}
    for task in report['queue']:
        link=by_url.get(task['sourceURL'])
        task['liveLinkStatus']=link['status'] if link else 'not_checked_this_run'
        if link and (link['status']!='reachable' or link.get('responseKind')=='machine_data'):
            task['issues'].append('human_source_link_needs_review')
    report['deferredLinks']=len(urls)-len(links)
    report['linksPolicy']='Oldest checked first. Each result is reachability only; redirects/login/machine responses need review.'
    report['liveAuditComplete']=online and not errors and not report['hardFailures'] and report['deferredLinks']==0 and all(x['status']=='reachable' for x in links)
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,indent=2)+'\n')
    if state:
        state.parent.mkdir(parents=True,exist_ok=True);state.write_text(json.dumps(ledger,indent=2)+'\n')
    return report

def diagnostics(report):
    """Keep a failed gate failed, but make its exact reason visible in job output."""
    lines=[]
    for failure in report.get('hardFailures',[]):
        lines.append('PIN QC FAILED: '+str(failure.get('recordID'))+' - '+str(failure.get('reason')))
    for failure in report.get('boundaryErrors',[]):
        lines.append('COUNTY BOUNDARY NOT VERIFIED: '+str(failure.get('countyID'))+' - '+str(failure.get('error')))
    return lines

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--feed',type=Path,default=ROOT/'feeds/beta-v2.json');p.add_argument('--out',type=Path,default=ROOT/'research-output/pin-qc.json');p.add_argument('--config',type=Path,default=ROOT/'config/county-agents/nefl.json');p.add_argument('--baseline',type=Path);p.add_argument('--online',action='store_true');p.add_argument('--budget',type=int,default=50);p.add_argument('--state',type=Path,default=ROOT/'research-state/pin-qc-links.json');a=p.parse_args()
    if not 1<=a.budget<=100:p.error('budget must be1..100')
    r=run(a.feed,a.out,a.config,a.baseline,a.online,a.budget,a.state)
    print(json.dumps({k:r[k] for k in ('records','status','reviewCounts','deferredLinks','liveAuditComplete')}))
    for line in diagnostics(r):print(line)
    raise SystemExit(bool(r['hardFailures'] or r['boundaryErrors']))
