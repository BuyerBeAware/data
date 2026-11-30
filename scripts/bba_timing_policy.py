"""Timing evidence gates and non-destructive enrichment of existing pin identities.
AI confidence is never proof. Every work date needs source/identity/phase evidence.
"""
from datetime import datetime, timezone, timedelta, date
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

KINDS={'actual_start','planned_start','actual_completion','planned_completion','hearing','approval','permit_issue','filing','funding','plan_horizon'}
WORK={'actual_start','planned_start','actual_completion','planned_completion'}
LABELS={'actual_start':'Construction started','planned_start':'Planned construction start','actual_completion':'Construction completed','planned_completion':'Planned construction completion','hearing':'Hearing','approval':'Application decision','permit_issue':'Permit issued','filing':'Application filed','funding':'Funding event','plan_horizon':'Planning horizon'}
OWNED_FIELDS=('projectedStartDate','projectedCompletionDate','plannedYear','schedule','dateSourceURL','dateCheckedAt','dateCheckStatus','constructionStatus')
ROOT=Path(__file__).resolve().parents[1]


def now():return datetime.now(timezone.utc)


def norm(value):return re.sub(r'[^a-z0-9]','',str(value).lower())


def fingerprint(row):
    value=[row['projectId'],row.get('countyID','FL-12109'),row['latitude'],row['longitude'],row['sourceURL']]
    return hashlib.sha256(json.dumps(value,separators=(',',':')).encode()).hexdigest()


def identities(row):
    key=row['projectId'];result=[key]
    match=re.fullmatch(r'([A-Z]+)(20\d{2})(\d{6})',key)
    if match:
        kind,year,serial=match.groups();number=int(serial)
        result.extend([f'{kind} {year}-{number}',f'{kind} {year}-{number:02}',f'{kind} {year}-{number:03}'])
    if key.startswith('SJC-BP-'):result.append(key.removeprefix('SJC-BP-'))
    if key.startswith('FL-'):
        result.extend(key.split(':')[2:-1])
    result.extend(row.get('fdotFinancialProjectIDs') or [])
    # Related application IDs are deliberately excluded: their dates belong to them.
    return list(dict.fromkeys(x for x in result if len(norm(x))>=5))


def authorities(config):
    result={};gis=set()
    for county in config['counties']:
        urls=county.get('official_pages',[])+county.get('timing_authorities',[])
        urls += [county.get('register',{}).get('base','')]
        for layer in county.get('gis',[]):
            urls += [layer.get('url',''),layer.get('trust_url','')]
            gis.add(layer['url'].rstrip('/')+'/query')
        result[county['id']]={urlsplit(u).hostname for u in urls if urlsplit(u).scheme=='https'}
        result[county['id']].update({'www.fdot.gov','fdot.gov','nflroads.com','www.nflroads.com'})
    result.setdefault('FL-12109',set()).update({'webapp.sjcfl.us','www.sjcfl.us','sjcfl.us','stjohnsclerk.com'})
    return result,gis


def official(url,county,config):
    try:
        p=urlsplit(url);hosts,_=authorities(config)
        valid=p.scheme=='https' and p.hostname in hosts.get(county,set()) and p.username is None and p.password is None and p.port in (None,443)
        if valid and (p.hostname or '').endswith('.arcgis.com'):
            cfg=next((c for c in config['counties'] if c['id']==county),{})
            valid=any((p.scheme+'://'+p.netloc+p.path).startswith(g['url'].rstrip('/')+'/') or p.scheme+'://'+p.netloc+p.path==g['url'].rstrip('/') for g in cfg.get('gis',[]))
        return valid
    except (ValueError,TypeError):return False


def date_value(value):
    if not isinstance(value,str) or not re.fullmatch(r'20\d{2}(?:-\d{2}(?:-\d{2})?)?',value):raise ValueError('Unsupported date/precision')
    parts=[int(x) for x in value.split('-')]
    date(parts[0],parts[1] if len(parts)>1 else 1,parts[2] if len(parts)>2 else 1)
    return parts


def identity_pattern(value):
    return r'(?<![A-Za-z0-9])'+r'[\s:._-]*'.join(re.escape(x) for x in re.split(r'[^A-Za-z0-9]+',value) if x)+r'(?![A-Za-z0-9])'


def date_in_quote(value,quote,row):
    parts=date_value(value);text=quote
    # A case number's embedded year is not a published event date.
    for identity in sorted(identities(row),key=len,reverse=True):text=re.sub(identity_pattern(identity),'',text,flags=re.I)
    if len(parts)==1:return bool(re.search(r'(?<![\w-])'+value+r'(?![\w-])',text))
    if re.search(r'(?<!\w)'+re.escape(value)+r'(?!\w)',text):return True
    month=datetime(parts[0],parts[1],1).strftime('%B')
    if len(parts)==2:return bool(re.search(r'\b'+month+r'\s+'+str(parts[0])+r'\b',text,re.I))
    day=str(parts[2]);year=str(parts[0]);m=str(parts[1])
    return bool(re.search(r'\b'+month+r'\s+0?'+day+r'(?:st|nd|rd|th)?[,]?\s+'+year+r'\b',text,re.I) or re.search(r'\b0?'+m+r'/0?'+day+'/'+year+r'\b',text))


def check_claim(row,claim,config,at=None):
    at=at or now();county=row.get('countyID','FL-12109')
    if claim.get('kind') not in KINDS:raise ValueError('Unknown event kind')
    if claim.get('applicationID')!=row['projectId']:raise ValueError('Different legal record')
    if not official(claim.get('sourceURL'),county,config):raise ValueError('Not an approved primary authority')
    parts=date_value(claim.get('date'))
    checked=datetime.fromisoformat(claim['checkedAt'].replace('Z','+00:00'))
    if checked.tzinfo is None or checked>at+timedelta(minutes=10) or at-checked>timedelta(days=45):raise ValueError('Stale/future evidence check')
    if not re.fullmatch('[a-f0-9]{64}',claim.get('sourceSHA256','')):raise ValueError('Source digest missing')
    if claim.get('kind','').startswith('actual_') and parts[0]>at.year:raise ValueError('Future actual year')
    if claim['kind'].startswith('actual_') and date(parts[0],parts[1] if len(parts)>1 else 1,parts[2] if len(parts)>2 else 1)>at.date():raise ValueError('Future actual date')
    if claim.get('method')=='official_structured_phase_dates':
        fields=claim.get('fields',{});_,gis=authorities(config);p=urlsplit(claim['sourceURL'])
        if p.scheme+'://'+p.netloc+p.path not in gis:raise ValueError('Unconfigured GIS service')
        identity=str(fields.get('GlobalID','')).strip('{}').lower()
        if not identity or identity not in row['projectId'].lower():raise ValueError('GIS identity mismatch')
        if claim['kind']!='actual_completion' or fields.get('projphase')!='Complete' or fields.get('phasestatus')!='Complete':raise ValueError('Not a dedicated completed work phase')
        from bba_capital_timing import date as gis_date
        end=gis_date(fields.get('actend'));start=gis_date(fields.get('actstart'))
        if end is None or end.isoformat()!=claim['date'] or end>at.date() or start and start>end:raise ValueError('Conflicting work window')
        return
    quote=claim.get('quote','')
    if not isinstance(quote,str) or not 5<=len(quote)<=1200 or len(quote.split())>25:raise ValueError('Quote missing/too long')
    if not any(re.search(identity_pattern(i),quote,re.I) for i in identities(row)):raise ValueError('Exact record identity missing from passage')
    mentioned=re.findall(r'\b(?:COMPAMD|MAJMOD|MODCP|PUD|PRD|REZ|ZON|CPA|CGCP|MDP|PREAPP|SUPMAJ|ZVAR)\s*(?:20\d{2}|\d{2})\s*-\s*\d{1,6}\b',quote,re.I)
    if any(not any(re.fullmatch(identity_pattern(i),other,re.I) for i in identities(row)) for other in mentioned):raise ValueError('Mixed application identities in passage')
    if not date_in_quote(claim['date'],quote,row):raise ValueError('Date/precision not in source passage')
    if claim['kind'] in WORK:
        if claim.get('phase')!='construction':raise ValueError('Wrong phase')
        if claim['kind'].startswith('planned_') and re.search(r'denied|withdrawn|cancelled|canceled|superseded',row.get('status',''),re.I):raise ValueError('Negative application disposition needs resolution')
        context=row.get('researchContext','').lower();year=str(parts[0])
        if claim['kind'].startswith('planned_') and 'historical' in context and 'not a current' in context and year in context:raise ValueError('Historical target is not a current schedule')
        if re.search(r'\b(?:phase|segment)\s+[0-9ivx]+\b',quote,re.I) and not any(norm(x.group()) in norm(row['title']) for x in re.finditer(r'\b(?:phase|segment)\s+[0-9ivx]+\b',quote,re.I)):
            raise ValueError('Subphase not matched to pin')
        text=quote.lower();planned=bool(re.search(r'\b(?:planned|scheduled|expected|anticipated|target|tentative|will|would|proposed)\b',text))
        if re.search(r'\b(?:existing|previous|original|historic|historical)\b',text):raise ValueError('Existing/previous project phase needs scope review')
        host=urlsplit(claim['sourceURL']).hostname
        if host in ('fdot.gov','www.fdot.gov','nflroads.com','www.nflroads.com') and not row.get('fdotFinancialProjectIDs'):
            county_name=next((c.get('name','') for c in config['counties'] if c['id']==county),'')
            if not county_name or norm(county_name) not in norm(quote):raise ValueError('Statewide source lacks county identity')
        if not re.search(r'\b(?:construction|groundbreaking)\b',text):raise ValueError('Construction phase not explicit')
        if re.search(r'\bfy\s*\d|\bfiscal\b|\b(?:design|drawings|survey|engineering)\b',text):raise ValueError('Funding/design phase needs separate construction evidence')
        if claim['kind'].startswith('actual_') and planned:raise ValueError('Tentative statement labeled actual')
        if claim['kind'].startswith('planned_') and not planned:raise ValueError('No explicit planned qualifier')
        if claim['kind'].endswith('start') and not re.search(r'\b(?:start|started|starts|begin|began|begins|commence|commenced|groundbreaking)\b',text):raise ValueError('Not a start statement')
        if claim['kind'].endswith('completion') and not re.search(r'\b(?:completion|complete|completed|finish|finished)\b',text):raise ValueError('Not a completion statement')
        if claim['kind']=='actual_completion' and not re.search(r'\bconstruction\s+(?:work\s+)?(?:(?:was|has been)\s+)?(?:completed|finished)\b',text):raise ValueError('Actual construction completion is not explicit')
        if len(parts)==1 and len(set(re.findall(r'(?<![\w-])20\d{2}(?![\w-])',quote)))>1:raise ValueError('Multiple work years in one passage need review')
        if len(parts)>1:
            # Never attach a completion date to "start" simply because both appear
            # in one paragraph. A single event/date sentence is the safest evidence.
            precise_dates=re.findall(r'\b20\d{2}-\d{2}(?:-\d{2})?\b|\b\d{1,2}/\d{1,2}/20\d{2}\b|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}\b',quote,re.I)
            if len(set(precise_dates))>1:raise ValueError('Multiple precise dates in passage need separate evidence')


def enrich(rows,ledger,config,at=None):
    at=at or now();out=[]
    for row in rows:
        r=dict(row)
        if r.get('timingVerificationProducer')=='dedicated_timing_verifier_v1':
            baseline=r.pop('timingVerificationBaseline',{})
            for field in OWNED_FIELDS:
                r.pop(field,None)
                if field in baseline:r[field]=baseline[field]
            r.pop('timingVerificationProducer',None)
        entry=ledger.get('records',{}).get(r['projectId'])
        if not entry or entry.get('fingerprint')!=fingerprint(r):out.append(r);continue
        accepted=[]
        for claim in entry.get('accepted',[]):
            try:check_claim(r,claim,config,at);accepted.append(claim)
            except (ValueError,KeyError,TypeError,OverflowError):continue
        work=[c for c in accepted if c['kind'] in WORK];conflicts=[]
        if work and any(c['kind']=='approval' and re.search(r'denied|withdrawn|cancelled|superseded',c.get('quote',''),re.I) for c in accepted):conflicts.append('Negative decision evidence requires disposition review')
        for kind in WORK:
            if len({c['date'] for c in work if c['kind']==kind})>1:conflicts.append('Sources disagree on '+kind)
        start=next((c for c in work if c['kind']=='actual_start'),None) or next((c for c in work if c['kind']=='planned_start'),None)
        end=next((c for c in work if c['kind']=='actual_completion'),None) or next((c for c in work if c['kind']=='planned_completion'),None)
        if start and end and start['date']>end['date']:conflicts.append('Completion precedes start')
        if start and start['kind']=='actual_start' and int(start['date'][:4])<at.year and not end:conflicts.append('Historic start alone does not establish present activity or completion')
        for field,claim in [('projectedStartDate',start),('projectedCompletionDate',end)]:
            if claim and r.get(field) and r[field]!=claim['date']:conflicts.append('Existing '+field+' differs')
        if any(c['kind'].startswith('planned_') and int(c['date'][:4])<at.year for c in work):conflicts.append('Expired planned window needs current verification')
        if work and not conflicts:
            r['timingVerificationBaseline']={key:r[key] for key in OWNED_FIELDS if key in r}
            if start:r['projectedStartDate']=start['date']
            if end:r['projectedCompletionDate']=end['date']
            years=sorted({int(c['date'][:4]) for c in [start,end] if c})
            r['plannedYear']=str(years[0]) if len(years)==1 else str(years[0])+'–'+str(years[-1])
            r['schedule']='; '.join(LABELS[c['kind']]+': '+c['date']+(' (tentative)' if c['kind'].startswith('planned_') else ' (agency-reported)') for c in [start,end] if c)
            r['dateSourceURL']=(end or start)['sourceURL'];r['dateCheckedAt']=min(c['checkedAt'] for c in work)
            r['dateCheckStatus']='Source-verified physical work dates; planned dates are tentative'
            if end and end['kind']=='actual_completion':r['constructionStatus']='Completed'
            r['timingVerificationProducer']='dedicated_timing_verifier_v1'
        events=list(r.get('evidenceEvents') or [])
        for c in accepted:
            public_url=r['sourceURL'] if '/rest/services/' in c['sourceURL'].lower() else c['sourceURL']
            event=dict(date=c['date'],kind=LABELS[c['kind']],summary=LABELS[c['kind']]+': '+c['date']+'. '+('Tentative published target.' if c['kind'].startswith('planned_') else 'Source-reported event; not independent field inspection.'),sourceURL=public_url,checkedAt=c['checkedAt'],applicationID=r['projectId'])
            matches=[i for i,e in enumerate(events) if all(e.get(k)==event[k] for k in ['date','kind','sourceURL','applicationID'])]
            if matches:events[matches[0]]=event
            else:events.append(event)
        if events:r['evidenceEvents']=events
        state='conflicting_work_dates' if conflicts else 'evidence_expired_or_invalid' if entry.get('accepted') and not accepted else entry.get('state','not_reviewed')
        labels={'verified_work_dates':'Source-supported construction dates recorded','verified_planning_events_only':'Planning events verified; construction schedule not established','candidate_needs_review':'Possible dates require further verification','ai_unavailable':'Construction timing still needs verification','awaiting_ai_research':'Construction timing still needs verification','source_unavailable':'Source unavailable; timing remains unverified','no_work_schedule_found_in_checked_sources':'No construction schedule found in the sources checked','source_recheck_unavailable_previous_evidence_retained':'Latest source check unavailable; earlier evidence retained','conflicting_work_dates':'Published dates conflict; schedule requires review','evidence_expired_or_invalid':'Earlier evidence needs a fresh check'}
        note='Timing verification: '+str(entry.get('checkedAt',''))[:10]+' — '+labels.get(state,'Construction timing still needs verification')+'. '+('No work dates changed: '+'; '.join(conflicts) if conflicts else 'Planning events are separate from construction schedules.')
        r['researchContext']=(r.get('researchContext','').split('Timing verification:')[0].rstrip()+'\n'+note).strip()
        r['timingVerificationSummary']=dict(state=state,checkedAt=entry.get('checkedAt'),acceptedWorkClaims=len(work) if not conflicts else 0,conflicts=conflicts)
        out.append(r)
    return out


def apply_file(rows,root):
    path=Path(root)/'feeds/timing-verification.json'
    if not path.exists():return rows
    ledger=json.loads(path.read_text());config=json.loads((Path(root)/'config/counties.json').read_text())
    return enrich(rows,ledger,config)


def followup_tasks(root,limit=2):
    """Feed unresolved exact identities back to the broader source-discovery agent."""
    path=Path(root)/'feeds/timing-verification.json'
    if not path.exists():return []
    ledger=json.loads(path.read_text());records=ledger.get('records',{})
    unresolved=[(key,value) for key,value in records.items() if value.get('state') not in ('verified_work_dates',)]
    unresolved.sort(key=lambda item:(item[1].get('checkedAt',''),item[0]))
    return [dict(recordID=key,query='"'+value['title']+'" "'+key+'" construction schedule opening completion') for key,value in unresolved[:limit]]
