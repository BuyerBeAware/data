"""Exact-segment FDOT and regional rail cross-reference; never creates map coordinates.
County associations come from agency county fields, never names in descriptions.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import bba_road_sources as roads
import bba_rail_sources as rail

ROOT=Path(__file__).resolve().parents[1]
NOTICE='This project may extend beyond this county. Its starting and ending points, phases and schedules can differ by segment; review the full project limits and sources.'
HUB='https://nflroads.com/FirstCoastExpressway.aspx'

def county_ids(value, counties):
    keys=roads.county_keys(value or '')
    return sorted(c['id'] for c in counties if re.sub('[^a-z]','',c['name'].lower().removesuffix(' county')) in keys)

def reconcile(projects, counties, pins=()):
    out=[]
    for p in projects:
        affected=county_ids(p.get('county'),counties)
        # Match full FIN, including segment/phase. Multiple numbers are a review group.
        ids=p.get('financial_project_ids',[])
        ids=[i for i in ids if isinstance(i,str) and roads.FINANCIAL.fullmatch(i)]
        matches=[]
        if len(ids)==1 and not p.get('identity_conflict'):
            for pin in pins:
                explicit=pin.get('financialProjectID') or pin.get('fdotProjectID')
                if explicit==ids[0]:matches.append(pin['projectId'])
        out.append({'id':p['id'],'mode':'road','title':p['title'],
            'financialProjectIDs':ids,'countyIDs':affected,'countyEvidence':p.get('county'),
            'countyEvidenceKind':'agency_project_county_field','crossCounty':len(roads.county_keys(p.get('county') or ''))>1,
            'agencyCountyNames':p.get('county'),'scopeNote':'County index covers NEFL; the full agency county field above may include counties outside this region.',
            'projectLimits':{'description':p.get('description'),'start':None,'end':None,'verification':'Consult source; endpoints not automatically inferred'},
            'phase':p.get('phase'),'schedule':p.get('schedule'),'scheduleFieldLabels':p.get('schedule_source_fields'),
            'sourceURL':p['source_url'],'sourceCheckedAt':p.get('source_checked_at'),'sourceSHA256':p.get('source_sha256'),
            'matchedPinIDs':matches,'identityConflict':bool(p.get('identity_conflict')),
            'notice':NOTICE,'publicationAllowed':False,'geometry':None})
    return out

def corridor(html, checked):
    soup=BeautifulSoup(html,'html.parser');text=' '.join(soup.get_text(' ',strip=True).split())
    # Fail closed if the agency's explicit three-county scope is no longer present.
    if not re.search(r'cross parts of Duval, Clay and St\. Johns counties',text,re.I):
        raise ValueError('FCE explicit corridor county statement changed')
    links=sorted({urljoin(HUB,a['href']) for a in soup.select('a[href]') if '/ProjectDetails.aspx?' in urljoin(HUB,a['href']) and roads.approved(urljoin(HUB,a['href']))})
    return {'id':'fdot-first-coast-expressway-corridor','mode':'road','title':'First Coast Expressway corridor',
        'countyIDs':['FL-12019','FL-12031','FL-12109'],'crossCounty':True,
        'countyEvidence':'Agency corridor description names Duval, Clay and St. Johns counties',
        'childSourceURLs':links,'schedule':None,'sourceURL':HUB,'sourceCheckedAt':checked,
        'notice':NOTICE,'publicationAllowed':False,'geometry':None,
        'scopeNote':'Corridor relationship only. Do not transfer corridor dates/counties to an individual construction segment.'}

def run(root=ROOT,refresh=False):
    root=Path(root);dest=root/'research-output';dest.mkdir(exist_ok=True)
    counties=json.loads((root/'config/county-agents/nefl.json').read_text())['counties']
    scope={re.sub('[^a-z]','',c['name'].lower().removesuffix(' county')) for c in counties}
    errors=[];checked=datetime.now(timezone.utc).isoformat()
    roadfile=dest/'road_projects.review.json';railfile=dest/'rail_projects.review.json'
    if refresh:
        roads.run(root=root,county_scope=scope,max_details=500)
        try:rail.run(root=root)
        except Exception as e:errors.append({'source':'rail','error':str(e)[:250]})
    road=json.loads(roadfile.read_text()) if roadfile.exists() else {}
    pins=json.loads((root/'feeds/beta-v2.json').read_text())['projects']
    records=reconcile(road.get('projects',[]),counties,pins)
    try:
        snapshot=dest/'first-coast-expressway.html'
        if refresh:
            html=roads.Client().read(HUB);snapshot.write_text(html)
            records.append(corridor(html,checked))
        elif snapshot.exists():
            records.append(corridor(snapshot.read_text(),datetime.fromtimestamp(snapshot.stat().st_mtime,timezone.utc).isoformat()))
        else:errors.append({'source':HUB,'error':'No cached corridor snapshot; run --refresh'})
    except Exception as e:errors.append({'source':HUB,'error':str(e)[:250]})
    rr=json.loads(railfile.read_text()) if railfile.exists() else {}
    for p in rr.get('projects',[]):
        # Terminal geometry is not the proposed regional line's geometry.
        if p['id']!='jta-jrtc-regional-rail-planning':continue
        records.append({'id':p['id'],'mode':'rail','title':p['title'],'countyIDs':['FL-12031'],
            'relatedCorridorCountyIDs':['FL-12031','FL-12109'],'crossCounty':False,
            'scopeNote':'Jacksonville terminal project; related proposed Jacksonville–St. Augustine corridor. Corridor association does not locate terminal work in St. Johns.',
            'sourceURL':p['sourceURL'],'sourceCheckedAt':p['sourceCheckedAt'],'notice':NOTICE,
            'publicationAllowed':False,'geometry':None,'schedule':None})
    if road.get('status')!='completed':errors.append({'source':'road','error':'Missing or partial road snapshot; inspect source diagnostics'})
    if not rr:errors.append({'source':'rail','error':'Missing rail snapshot'})
    if rr.get('status') not in ('completed','complete',None):errors.append({'source':'rail','error':'Partial rail snapshot'})
    report={'schemaVersion':1,'generatedAt':checked,'status':'partial' if errors else 'checked_configured_sources',
        'publicationAllowed':False,'records':records,'errors':errors,'roadSources':road.get('sources',[]),
        'coverageGaps':['Not all FDOT districts, federal approvals, ports, airports, operators or historical projects are integrated','County fields establish agency scope, not surveyed alignment or nearby property impact','Endpoint and alignment verification remains a separate map publication gate'],
        'countyIndex':{c['id']:[r['id'] for r in records if c['id'] in r['countyIDs'] or c['id'] in r.get('relatedCorridorCountyIDs',[])] for c in counties}}
    (dest/'regional-transport.review.json').write_text(json.dumps(report,indent=2)+'\n')
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--refresh',action='store_true');a=p.parse_args()
    result=run(refresh=a.refresh);print(json.dumps({'status':result['status'],'records':len(result['records']),'errors':result['errors']}))
    raise SystemExit(bool(result['errors']))
