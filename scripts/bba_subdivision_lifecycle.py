"""Discover subdivision phases and cross-reference recorded plats, land and permits.
Only the explicitly reviewed configurations may be published. Other leads are reviewed.
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
import xml.etree.ElementTree as ET
from sjc_permits import Client as ExportClient, HiddenFields, REPORT, report_fields, address_key, pin_id
from bs4 import BeautifulSoup
from bba_county_discovery import session, register_year, inside
from bba_register_coverage import project_data_review
from bba_permit_crosscheck import work_observations, CLEARANCE, INSPECTION
from bba_feed_contract import validate
import bba_publish_feed as core
from bba_publish_v3 import publish as publish_v3

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://webapp.sjcfl.us/CSubmitalWeb/'
PARCEL = 'https://www.gis.sjcfl.us/portal_sjcgis/rest/services/Parcel/MapServer/0/query'
TYPES = ['PRD', 'SUBCON', 'PLAT', 'ASBULT', 'CLTR']


def record_url(kind, number):
    return BASE + 'Record?' + urlencode({'ApplNum': number, 'ApplType': kind})


def page(s, url):
    response = s.get(url, timeout=(10, 25))
    response.raise_for_status()
    if len(response.content) > 4_000_000:
        raise ValueError('oversized public response')
    return BeautifulSoup(response.content, 'html.parser')


def case(s, kind, number):
    url = record_url(kind, number)
    soup = page(s, url)
    text = ' '.join(soup.get_text(' ', strip=True).split())
    identity = kind + '-' + number
    if identity not in text:
        raise ValueError('case identity mismatch: ' + identity)
    name = re.search(r'Project Name:\s*(.*?)\s+Parent Project:', text)
    if not name:
        raise ValueError('case name missing: ' + identity)
    parent = re.search(r'Parent Project:\s*([A-Z /]+-\d{10})', text)
    description = re.search(r'Proj Desc:\s*(.*?)\s+Date Time Note', text)
    return {'id': identity.replace('-', ''), 'title': name[1], 'parent': parent[1].replace('-', '') if parent else None,
            'description': description[1][:5000] if description else '', 'text': text, 'url': url}


def parcel(s, pin, address, legal):
    response = s.get(PARCEL, params={'f':'json', 'where': "PIN='" + pin + "'", 'outFields':'PIN,PRP_ADDR,LEGAL_L1', 'returnGeometry':'true', 'outSR':4326}, timeout=(10,25))
    response.raise_for_status()
    data = response.json()
    rows = data.get('features', [])
    if data.get('error') or data.get('exceededTransferLimit') or len(rows) != 1:
        raise ValueError('ambiguous parcel ' + pin)
    row = rows[0]
    a = row['attributes']
    if a['PIN'] != pin or a['PRP_ADDR'] != address or legal not in a['LEGAL_L1'].upper():
        raise ValueError('parcel identity/address/plat mismatch ' + pin)
    rings = row['geometry']['rings']
    ring = rings[0]
    x = sum(p[0] for p in ring[:-1]) / (len(ring)-1)
    y = sum(p[1] for p in ring[:-1]) / (len(ring)-1)
    if not inside((x,y), rings):
        raise ValueError('representative point outside parcel')
    return {'pin':pin,'address':address,'longitude':x,'latitude':y,'legal':a['LEGAL_L1']}


def reviewed(s, cfg, stamp):
    plat = case(s, 'PLAT', cfg['plat'])
    plan = case(s, 'SUBCON', cfg['plan'])
    if plat['title'] != cfg['platName'] or plan['title'] != cfg['planName']:
        raise ValueError('reviewed case name changed')
    if not re.search(r'\b' + str(cfg['lots']) + r'\b', plat['description']) or not re.search(r'\b' + str(cfg['lots']) + r'\b', plan['description']):
        raise ValueError('reviewed lot count changed')
    if not re.search('PLAT RECORDED', plat['text'], re.I) or not re.search(r'\bAPPROVED\b', plan['text']):
        raise ValueError('recorded plat or approved plan evidence missing')
    anchor = parcel(s, cfg['parcel'], cfg['address'], cfg['legalName'])
    if not inside((anchor['longitude'],anchor['latitude']), core.county_boundary(s, 'FL-12109')):
        raise ValueError('anchor outside St Johns County')
    urls = [plat['url'], plan['url'], 'https://www.sjcpa.gov/mappingownership/']
    related = [plan['id']]
    status = 'Recorded subdivision plat; physical home construction not verified'
    details = str(cfg['lots'])+' single-family homes in the recorded subdivision. County construction plans approved; plat recorded. Estimated representative parcel at '+cfg['address']+'.'
    observations = []
    if cfg.get('asBuilt'):
        asbuilt = case(s, 'ASBULT', cfg['asBuilt'])
        if asbuilt['parent'] != plat['id'] or not re.search(r'\bAPPROVED\b', asbuilt['text']):
            raise ValueError('as-built exact parent or approval missing')
        status = 'Subdivision infrastructure as-built approved; individual home work unverified'
        details += ' County approved as-built infrastructure; this is a subdivision phase, not an individual completed home.'
        urls.append(asbuilt['url']);related.append(asbuilt['id'])
    if cfg.get('permit'):
        clearance_url = CLEARANCE + urlencode({'Clrsht': cfg['clearance']})
        soup = page(s, clearance_url)
        def value(field):
            node = soup.find(id='cphBody_'+field)
            return node.get_text(' ',strip=True) if node else ''
        if (value('HyperLinkClrsht') != cfg['clearance'] or value('HyperLinkPermit') != cfg['permit'] or
            not value('LabelDevelopment').startswith('PLAT-'+cfg['plat']+' ') or not value('LabelAddress').upper().startswith(cfg['permitAddress'])):
            raise ValueError('clearance/permit/plat address mismatch')
        parcel(s,cfg['permitParcel'],cfg['permitAddress'],cfg['legalName'])
        inspection_url = INSPECTION + urlencode({'PermitNo':cfg['permit'],'PopUp':0})
        observations = work_observations(str(page(s,inspection_url)),cfg['permit'])
        if not observations:
            raise ValueError('no approved physical inspection')
        status = 'Construction activity documented'
        details += ' County permit '+cfg['permit']+' at '+cfg['permitAddress']+' has approved structural work inspections. Most recent checked structural inspection: '+observations[-1]['date']+'.'
        urls += [clearance_url,inspection_url];related.append('SJC-BP-'+cfg['permit'])
    row = core.base_record(plat['id'], cfg['title'], details, plat['url'], anchor['latitude'],anchor['longitude'],'FL-12109',stamp,'Representative point inside official recorded subdivision parcel '+cfg['parcel']+'; estimated project area, not a building footprint.',urls)
    row.update(status=status,applicationType='PLAT',relatedApplicationIDs=related,locationSourceRef=cfg['parcel'],projectAliases=[cfg['platName'], cfg['planName']],projectHorizon='unknown')
    if observations:row['constructionStatus']='Construction activity documented'
    core.validate([row])
    return row, observations


def residential_scan(s, root, limit=15):
    """Obtain actual residential permit identities from the county report, then join the clearance's exact subdivision case."""
    client = ExportClient()
    form = HiddenFields()
    form.feed(client.read(REPORT).decode('utf-8-sig'))
    end = date.today()
    fields = report_fields(form.fields, end-timedelta(days=29), end)
    fields['ctl00$cphBody$DropDownListPUType'] = 'R'
    raw = client.read(REPORT, urlencode(fields).encode())
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('unexpected report declarations')
    dataset = ET.fromstring(raw)
    if dataset.tag != 'NewDataSet' or any(row.tag != 'MasterQuery' for row in dataset):
        raise ValueError('unexpected residential report schema')
    candidates = {}
    for row in dataset:
        if row.findtext('PU') not in {'101','102'}:
            continue
        permit = (row.findtext('PermitNo') or '').strip()
        clearance = (row.findtext('ClrSht') or '').strip()
        if re.fullmatch(r'\d{6,12}',permit) and re.fullmatch(r'[RM]\d{4}-\d{6}(?:\*\d{3})?',clearance):
            candidates[permit] = (clearance,(row.findtext('ProjAddrCombined') or '').strip(),(row.findtext('ParcelNo') or '').strip())
    state_path = root/'research-state/subdivision-residential.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    checks = []
    for permit in sorted(candidates, key=lambda p: (state.get(p,''), candidates[p][0].startswith('M'), p))[:limit]:
        clearance,address,pin = candidates[permit]
        try:
            url = CLEARANCE + urlencode({'Clrsht':clearance})
            soup = page(s,url)
            def field(name):
                node = soup.find(id='cphBody_'+name)
                return node.get_text(' ',strip=True) if node else ''
            if field('HyperLinkClrsht') != clearance or field('HyperLinkPermit') != permit or not address_key(address) or not address_key(field('LabelAddress')).startswith(address_key(address)):
                raise ValueError('residential permit/clearance/address mismatch')
            development = field('LabelDevelopment')
            match = re.match(r'(PLAT|SUBCON|PRD)-(\d{10})\b',development)
            if not match:
                checks.append({'permit':permit,'status':'no_exact_subdivision_case','publicationAllowed':False})
                state[permit]=datetime.now(timezone.utc).isoformat()
                continue
            linked = case(s,*match.groups());linked.pop('text')
            canonical_pin = pin_id(pin); formatted = canonical_pin[:6]+' '+canonical_pin[6:]
            response=s.get(PARCEL,params={'f':'json','where':"PIN='"+formatted+"'",'outFields':'PIN,PRP_ADDR,LEGAL_L1','returnGeometry':'false'},timeout=(10,25))
            response.raise_for_status(); payload=response.json(); features=payload.get('features',[])
            if payload.get('error') or payload.get('exceededTransferLimit') or len(features)!=1:
                raise ValueError('exact current permit parcel unavailable')
            attrs=features[0]['attributes']
            if attrs['PIN']!=formatted or address_key(attrs['PRP_ADDR'])!=address_key(address):
                raise ValueError('permit parcel address mismatch')
            inspection_url=INSPECTION+urlencode({'PermitNo':permit,'PopUp':0})
            inspections=[]
            inspection_error=None
            try:
                inspections=work_observations(str(page(s,inspection_url)),permit)
            except (ValueError, OSError) as exc:
                inspection_error=str(exc)[:180]
            status='construction activity documented' if inspections else ('inspection records unavailable' if inspection_error else 'no approved structural inspection observed')
            checks.append({'permit':permit,'clearance':clearance,'subdivisionCase':linked,'parcel':attrs,'sourceURLs':[url,inspection_url], 'approvedWorkInspections':inspections,'inspectionError':inspection_error,'status':status,'publicationAllowed':False})
            state[permit]=datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            checks.append({'permit':permit,'status':'review_required','error':str(exc)[:180],'publicationAllowed':False})
    core.write(state_path,state)
    return {'status':'checked','reportStart':str(end-timedelta(days=29)),'reportEnd':str(end),'residentialRows':len(dataset),'newDwellingPermitLeads':len(candidates),'checks':checks}


def discover(s, county, root, limit=20):
    year = datetime.now(timezone.utc).year
    listings, sources, details = [], [], []
    state_path = root/'research-state/subdivision-lifecycle.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    for kind in TYPES:
        for vintage in [year, year-1]:
            try:
                rows = register_year(s,county,kind,vintage)
                listings.extend(rows);sources.append({'type':kind,'year':vintage,'status':'complete_listing','count':len(rows)})
            except Exception as exc:
                sources.append({'type':kind,'year':vintage,'status':'unavailable','error':str(exc)[:180]})
    beta = json.loads((root/'feeds/beta-v2.json').read_text())
    map_ids={ident for row in beta['projects'] for ident in [row['projectId'],*row.get('relatedApplicationIDs',[])]}
    queue = sorted(listings,key=lambda x:(state.get(x['id'],{}).get('updated')==x['application_updated'],state.get(x['id'],{}).get('checked',''),TYPES.index(x['record_type']),x['id']))
    for row in queue[:limit]:
        try:
            item = case(s,row['record_type'],row['record_number']);item.pop('text')
            item['projectData']=project_data_review(s,row)
            item['mapCoverage']='present' if item['id'] in map_ids else ('parent_link_present_review_phase' if item['parent'] in map_ids else 'review_missing_exact_identity')
            item['publicationAllowed']=False
            item['followup']=['Check exact parent and sibling case references','Resolve current parcels and recorded plat aliases','Find residential clearance / permit and approved inspection']
            details.append(item)
            state[row['id']]={'checked':datetime.now(timezone.utc).isoformat(),'updated':row['application_updated']}
        except Exception as exc:
            details.append({'id':row['id'],'title':row['title'],'error':str(exc)[:180],'publicationAllowed':False})
    core.write(state_path,state)
    return {'sources':sources,'listingCount':len(listings),'unmappedExactIdentityCount':sum(r['record_type']+r['record_number'] not in map_ids for r in listings),'listings':[{'id':r['record_type']+r['record_number'],'title':r['title'],'updated':r['application_updated'],'sourceURL':r['source_urls'][0]} for r in listings],'detailChecks':details,'deferred':max(0,len(queue)-limit)}


def publish(root, rows):
    path=root/'feeds/beta-v2.json';old=json.loads(path.read_text())
    prior={r['projectId']:r for r in old['projects']}; retired={r['projectId'] for r in old.get('displayExclusions',[])}
    incoming=[r for r in rows if r['projectId'] not in prior and r['projectId'] not in retired]
    if not incoming:return {'added':0,'total':len(prior)}
    merged, changes=core.merge(old['projects'],incoming)
    out=core.display_policy.apply_output(dict(old,projects=merged,generatedAt=datetime.now(timezone.utc).isoformat()),root=root,previous=old)
    validate(out,previous=old)
    core.write(root/'feeds/history-v2'/(old['revision']+'.json'),old)
    core.write(root/'feeds/history-v2'/(out['revision']+'.json'),out)
    core.write(path,out)
    publish_v3(root)
    return {'added':changes['added'],'total':len(merged)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--publish',action='store_true');parser.add_argument('--limit',type=int,default=20);args=parser.parse_args()
    s=session();stamp=datetime.now(timezone.utc).isoformat()
    county=next(c for c in json.loads((ROOT/'config/county-agents/nefl.json').read_text())['counties'] if c['id']=='FL-12109')
    report=discover(s,county,ROOT,args.limit)
    try:
        report['residentialPermitCrosscheck']=residential_scan(s,ROOT)
    except Exception as exc:
        report['residentialPermitCrosscheck']={'status':'unavailable','error':str(exc)[:200]}
    rows=[];checks=[]
    for cfg in json.loads((ROOT/'config/subdivision-reviewed.json').read_text()):
        try:
            row,observations=reviewed(s,cfg,stamp);rows.append(row);checks.append({'id':row['projectId'],'status':'verified','pin':row,'approvedInspections':observations})
        except Exception as exc:checks.append({'id':'PLAT'+cfg['plat'],'status':'unavailable_or_changed','error':str(exc)[:200]})
    report.update(checkedAt=stamp,reviewed=checks,publication=publish(ROOT,rows) if args.publish else {'status':'review_only'})
    core.write(ROOT/'research-output/subdivision-lifecycle.review.json',report)
    print(json.dumps({k:report[k] for k in ['listingCount','unmappedExactIdentityCount','deferred','publication']}));print(json.dumps([{'id':r['id'],'status':r['status'],'error':r.get('error')} for r in checks]))


if __name__=='__main__':main()
