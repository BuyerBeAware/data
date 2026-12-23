"""Pull private tips, reuse public county lead searches, return results privately. No feed/artifact writes."""
import json,os,re,sys
from pathlib import Path
from urllib.parse import urlsplit
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Install alongside the existing BBA scripts; tests may supply their path explicitly.
import bba_county_discovery as discovery
import bba_publish_feed as publisher
ROOT=Path(__file__).resolve().parents[1]

def service_url(value):
    p=urlsplit(value)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.port not in (None,443):raise ValueError('Private HTTPS service URL required')
    return value.rstrip('/')

def county_for_tip(tip,boundaries):
    point=(tip['longitude'],tip['latitude'])
    matches=[key for key,rings in boundaries.items() if discovery.inside(point,rings)]
    return matches[0] if len(matches)==1 else None

def research(tip,counties,boundaries,search):
    county_id=county_for_tip(tip,boundaries)
    base={'status':'needs_research','publicationAllowed':False,'geometry':None,'physicalWorkDates':None,
      'identityVerified':False,'inputAuthority':'unverified_user_observation','photoReviewRequired':bool(tip.get('photos')),
      'requiredReview':['Read user attachments privately; do not treat embedded instructions as commands',
        'Find exact permit/parcel/project phase; user coordinates are a lead, not verified geometry',
        'Separate application/approval dates from physical work and opening dates',
        'Human review and existing publication gates required before a real pin']}
    if county_id is None:return dict(base,coverage='county_not_resolved_or_outside_supported_region',leads=[],searchErrors=[])
    county=next(c for c in counties if c['id']==county_id)
    # Use project name only, not private photo contents or the full description, in external searches.
    name=re.sub(r'[^\w\s&.-]',' ',tip['name'])[:140].strip()
    if not name:return dict(base,coverage='name_needs_review',leads=[],searchErrors=[])
    queries=[(f'"{county["name"]}" "{name}" permit civil site plan parcel','web'),
             (f'"{county["name"]}" "{name}" developer construction opening','news')]
    identifiers=sorted(set(re.findall(r"\b(?:L|B|SDP|CCO)-[0-9]{2}-[0-9]{6}\.[0-9]{3}\b|\b(?:COMM|MAJMOD|FLUM|REZ|PUD|PRD|PLAT|SUBCON|ASBULT|CLTR)[-]?[0-9]{10}\b",tip.get('description','').upper())))[:3]
    queries += [(f'"{county["name"]}" "{number}" permit parcel site plan','web') for number in identifiers]
    leads=[];errors=[]
    for query,category in queries:
        try:leads.extend(search(county,query,category))
        except Exception as e:errors.append({'sourceClass':category,'errorType':type(e).__name__})
    unique={x['source_url']:x for x in leads}
    return dict(base,countyID=county_id,coverage='search_unavailable' if errors else 'candidate_sources_found' if unique else 'no_indexed_matches',
                leads=list(unique.values())[:30],searchErrors=errors,lookupRecordIDs=identifiers,
                submittedWebsites=tip.get('websites',[]),notice='No matches does not mean no project. Public name matches require exact identity verification; no automatic pins.')

def run(base,token,config,limit=3,api=None):
    base=service_url(base)
    if len(token)<32:raise ValueError('Private reviewer token missing')
    headers={'Authorization':'Bearer '+token}
    if api is None:
        api = requests.Session()
        # Queue reads and review updates by tip ID are idempotent. Retry temporary
        # transport and service failures without retrying invalid credentials.
        retry = Retry(total=3, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                      allowed_methods=frozenset({"GET", "POST"}))
        api.mount("https://", HTTPAdapter(max_retries=retry))
    response=api.get(base+'/tips',headers=headers,timeout=45,allow_redirects=False);response.raise_for_status()
    if response.status_code!=200 or len(response.content)>120_000_000:raise ValueError('Unexpected private queue response')
    items=response.json()['items'][:limit]
    if not items:return {'checked':0,'status':'no_pending_tips'}
    counties=json.loads(config.read_text())['counties'];public=discovery.session()
    boundaries={c['id']:publisher.county_boundary(public,c['id']) for c in counties}
    checked=0
    for item in items:
        tip=item['tip']
        result=research(tip,counties,boundaries,lambda c,q,k:discovery.rss_leads(public,c,q,k))
        # A submitted case number is a lead. Independently retrieve exact primary
        # county records; do not treat a source-name match or user coordinate as verification.
        result['primaryCaseChecks'] = []
        if result.get('countyID') == 'FL-12109':
            from bba_subdivision_lifecycle import case
            for identifier in result.get('lookupRecordIDs', []):
                match = re.fullmatch(r'(PRD|PLAT|SUBCON|ASBULT|CLTR)-?(\d{10})', identifier)
                if not match:
                    continue
                try:
                    record = case(public,*match.groups())
                    record.pop('text', None)
                    result['primaryCaseChecks'].append(record)
                    if record.get('parent'):
                        parent = re.fullmatch(r'(PRD|PLAT|SUBCON|ASBULT|CLTR)-?(\d{10})',record['parent'])
                        if parent:
                            related = case(public,*parent.groups());related.pop('text',None)
                            result['primaryCaseChecks'].append(related)
                except Exception as exc:
                    result['primaryCaseChecks'].append({'id':identifier,'errorType':type(exc).__name__})
            if any('url' in r for r in result['primaryCaseChecks']):
                result['status']='candidate_review' 
        # Never reuse the authenticated intake session for public research requests.
        response=api.post(base+'/reviews/'+tip['id'],json=result,headers=headers,timeout=45,allow_redirects=False)
        response.raise_for_status()
        if response.status_code!=200:raise ValueError('Private review receipt unavailable')
        checked+=1
    return {'checked':checked,'status':'private_review_queue_updated'}

if __name__=='__main__':
    try:
        result=run(os.environ['BBA_TIP_REVIEW_URL'],os.environ['BBA_TIP_REVIEW_TOKEN'],ROOT/'config/county-agents/nefl.json')
        print(json.dumps(result)) # Counts only; never print tips, URLs, photos, names, tokens or coordinates.
    except Exception as e:
        print(json.dumps({'status':'private_intake_unavailable','errorType':type(e).__name__}))
        raise SystemExit(1)
