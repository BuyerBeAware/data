"""Key-free regional intake. Agency snapshots are not evidence of physical construction.
Writes a review artifact only; never edits production projects.json or legacy feeds.
"""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import requests
from bba_county_discovery import geometry_candidate, request_json, inside

ROOT = Path(__file__).resolve().parents[1]
COUNTIES = {'12003':'Baker','12019':'Clay','12031':'Duval','12035':'Flagler','12089':'Nassau','12107':'Putnam','12109':'St. Johns'}
NEW = {'12003','12089','12107'}
ERP = 'https://services.arcgis.com/s8wtJX9suxFen6TA/arcgis/rest/services/Environmental_Resource_Permit_ERP/FeatureServer/0'
WORK = 'https://services1.arcgis.com/O1JpcwDW8sjYuddV/arcgis/rest/services/WorkProgram_2027_2031_AD_G1/FeatureServer/0'
FIELDS_ERP = 'OBJECTID,CUR_PRMT_ID,OFFCL_PRMT_ID,SEQ_NO,SITE_NM,PRMT_STAGE,RULE_TYPE_DESC,PRMT_PROJ_NM,RECV_DT,PRMT_DECISION_DT,PRMT_STTS,COUNTY,LINK,EDIT_DATE,DTL_APP_NO'
FIELDS_WORK = 'OBJECTID,WPITEM,WPITMSEG,COUNTY_NAME,DESCRIPTION,PROJECT_TYPE,PHASE_NAME,FISCAL_YEAR,LOC_ERROR'


def day(ms):
    if not isinstance(ms, (int,float)) or isinstance(ms,bool) or not math.isfinite(ms): return None
    try:
        d = datetime.fromtimestamp(ms/1000,timezone.utc)
        return d.date().isoformat() if 1990 <= d.year <= 2100 else None
    except (ValueError,OverflowError,OSError): return None


def permit_url(a):
    raw = a.get('LINK') or ''
    p = urlsplit(raw)
    q = parse_qs(p.fragment.partition('?')[2])
    if p.scheme != 'https' or p.hostname != 'permitting.sjrwmd.com' or p.username or p.password or p.port not in (None,443): return None
    if q.get('offclId') != [str(a.get('OFFCL_PRMT_ID'))] or q.get('seqNo') != [str(a.get('SEQ_NO'))]: return None
    return raw


def safe_geometry(g, kind):
    parts = (g or {}).get(kind)
    if not isinstance(parts,list) or not parts or len(parts)>500: return False
    for path in parts:
        if not isinstance(path,list) or len(path)<2: return False
        for p in path:
            if not isinstance(p,list) or len(p)<2 or not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in p[:2]): return False
            if not (-87.8<=p[0]<=-79.7 and 24.2<=p[1]<=31.2): return False
    return True


def fetch(s, url, where, fields, now, max_age):
    meta = request_json(s,url,{'f':'json'})
    stamp = meta.get('editingInfo',{}).get('dataLastEditDate')
    if day(stamp) is None: raise ValueError('Source has no verifiable update date')
    age = (now.timestamp()*1000-stamp)/86400000
    if age < -1 or age > max_age: raise ValueError('Source snapshot outside freshness limit')
    data = request_json(s,url+'/query',{'f':'json','where':where,'returnIdsOnly':'true'})
    ids = data.get('objectIds')
    if ids is None or data.get('exceededTransferLimit') or len(ids)!=len(set(ids)): raise ValueError('Incomplete/duplicate object ID enumeration')
    rows = {}
    for start in range(0,len(ids),50):
        batch = ids[start:start+50]
        page = request_json(s,url+'/query',{'f':'json','objectIds':','.join(map(str,batch)),'outFields':fields,'returnGeometry':'true','outSR':4326})
        if page.get('exceededTransferLimit'): raise ValueError('Truncated GIS page')
        for f in page.get('features',[]):
            oid = f['attributes']['OBJECTID']
            if oid not in batch or oid in rows: raise ValueError('Unexpected/duplicate record')
            rows[oid] = f
    if set(rows)!=set(ids): raise ValueError('Missing GIS records')
    return {'url':url,'sourceUpdatedAt':day(stamp),'checkedAt':now.isoformat(),'features':list(rows.values())}


def boundary(s, code):
    data = request_json(s,'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query',{'f':'json','where':"GEOID='%s'"%code,'outFields':'GEOID','returnGeometry':'true','outSR':4326})
    f=data.get('features',[])
    if len(f)!=1 or f[0]['attributes']['GEOID']!=code: raise ValueError('County boundary identity mismatch')
    return f[0]['geometry']['rings']



def permit_point(g, county):
    # Test the widest source-polygon interiors first; county geometry stays exact.
    rings=g['rings']; ys=sorted({p[1] for r in rings for p in r}); options=[]
    scans=[(a+b)/2 for a,b in zip(ys,ys[1:])]
    for y in scans[::max(1,len(scans)//100)]:
        xs=[]
        for r in rings:
            for a,b in zip(r,r[1:]+r[:1]):
                if (a[1]>y)!=(b[1]>y): xs.append(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]))
        xs.sort()
        options.extend((b-a,((a+b)/2,y)) for a,b in zip(xs[::2],xs[1::2]))
    for width,p in sorted(options,reverse=True):
        if inside(p,rings) and inside(p,county):
            return {'latitude':p[1],'longitude':p[0],'method':'Interior point of official permit polygon; not a building footprint'}
    return None


def project(code, identity, title, point, url, checked):
    return dict(projectId='FL-'+code+':'+identity,countyID='FL-'+code,title=title,type='Infrastructure Project',status='Physical work timing not verified',plannedYear='Not provided',latitude=point['latitude'],longitude=point['longitude'],details='',schedule='Work dates not verified',sourceURL=url,reviewOnly=True,publicationAllowed=False,locationPrecision='estimated',locationEstimateBasis=point['method']+'. Checked inside the claimed county. Not a surveyed work footprint.',locationEvidenceURLs=[url],locationReviewedAt=checked,coordinateVerification='official_project_area_estimate',constructionStatus='unknown',projectHorizon='unknown')


def normalize_permits(snapshot, boundaries):
    rows=[]; held=[]; seen=set()
    byname={COUNTIES[c]:c for c in NEW}
    for f in snapshot['features']:
        a=f['attributes']; code=byname.get(a.get('COUNTY')); g=f.get('geometry')
        identity='sjrwmd:%s:%s'%(a.get('OFFCL_PRMT_ID'),a.get('SEQ_NO'))
        reason=None; url=permit_url(a)
        if not code or not url or not safe_geometry(g,'rings'): reason='county, exact permit link or geometry invalid'
        if reason is None:
            points=[p for ring in g['rings'] for p in ring]
            area=(max(p[0] for p in points)-min(p[0] for p in points))*96*(max(p[1] for p in points)-min(p[1] for p in points))*111
            if area>20: reason='parent permit area too broad for an unambiguous project pin'
        point=permit_point(g,boundaries[code]) if reason is None else None
        if reason is None and not point: reason='no permit interior point inside claimed county'
        key=(code,identity)
        if key in seen: reason='duplicate stable permit and sequence identity'
        seen.add(key)
        if reason:
            held.append({'identity':identity,'reason':reason}); continue
        p=project(code,identity,a.get('PRMT_PROJ_NM') or a.get('SITE_NM') or identity,point,url,snapshot['checkedAt'])
        p.update(type='Environmental Permit',status='Permit %s; %s. Physical work timing not verified'%(a.get('PRMT_STAGE'),a.get('PRMT_STTS')),applicationType=str(a.get('RULE_TYPE_DESC') or 'Environmental resource permit'),details='Agency application %s. Permit/sequence %s/%s. An issued or closed permit does not establish construction or completion.'%(a.get('DTL_APP_NO'),a.get('OFFCL_PRMT_ID'),a.get('SEQ_NO')),researchContext='Agency snapshot last updated %s; retrieved %s. Current permit disposition and physical work dates require confirmation. No application, editing or decision date is used as a construction date.'%(snapshot['sourceUpdatedAt'],snapshot['checkedAt'][:10]))
        if a.get('PRMT_STTS')=='Issued' and day(a.get('PRMT_DECISION_DT')): p['applicationIssuedDate']=day(a['PRMT_DECISION_DT'])
        rows.append(p)
    return rows,held


def normalize_work(snapshot,boundaries):
    groups={}; held=[]; rows=[]
    byname={v.upper():k for k,v in COUNTIES.items()}
    for f in snapshot['features']:
        a=f['attributes']; code=byname.get(a.get('COUNTY_NAME'))
        item=str(a.get('WPITEM') or '').strip(); seg=str(a.get('WPITMSEG') or '').strip()
        if code not in NEW: continue
        if not code or len(item)!=6 or not item.isdigit() or len(seg)!=1 or not seg.isdigit():
            held.append({'reason':'work-program county or exact financial identity invalid'}); continue
        groups.setdefault((code,item+'-'+seg),[]).append(f)
    for (code,fin), features in sorted(groups.items()):
        descriptions={str(f['attributes'].get('DESCRIPTION') or '').strip() for f in features}
        if len(descriptions)!=1 or not next(iter(descriptions)):
            held.append({'identity':fin,'reason':'conflicting/missing project description'});continue
        paths=[]
        for f in features:
            a=f['attributes']
            # Existing-road linear referencing cannot establish a new road's alignment.
            typ=str(a.get('PROJECT_TYPE') or '').upper()
            if a.get('LOC_ERROR')!='NO ERROR' or any(x in typ for x in ('NEW ROAD','NEW ALIGN','NEW BRIDGE')) or not safe_geometry(f.get('geometry'),'paths'): continue
            paths.extend(f['geometry']['paths'])
        point=geometry_candidate({'paths':paths},boundaries[code]) if paths else None
        if not point:
            held.append({'identity':fin,'reason':'no reliable existing-road geometry within county; new alignments require project-specific published plans'});continue
        url='https://www.arcgis.com/apps/mapviewer/index.html?layers=47107b2e81ec4ee4beda8b02a286524e&find='+fin.replace('-','')
        p=project(code,'fdot-plan:'+fin,next(iter(descriptions)),point,url,snapshot['checkedAt'])
        phases=sorted({str(f['attributes'].get('PHASE_NAME'))+' (fiscal '+str(f['attributes'].get('FISCAL_YEAR'))+')' for f in features})
        p.update(status='FDOT work-program planning/funding; physical work dates not verified',constructionStatus='planning',projectHorizon='future',details='Financial project '+fin+'. Adopted work-program entries: '+ '; '.join(phases)+'. Fiscal years describe programmed phases/funding, not an announced construction start or completion year.',researchContext='FDOT public work-program layer, updated '+snapshot['sourceUpdatedAt']+'. Geometry references an existing road and is an approximate project extent, not a new-road design or right-of-way boundary.')
        rows.append(p)
    return rows,held


def run(out,refresh=False):
    out.mkdir(parents=True,exist_ok=True); cache=out/'sources';cache.mkdir(exist_ok=True)
    s=requests.Session();now=datetime.now(timezone.utc)
    bp=cache/'boundaries.json'
    if refresh or not bp.exists(): bp.write_text(json.dumps({c:boundary(s,c) for c in COUNTIES}))
    boundaries=json.loads(bp.read_text())
    specs=[('erp',ERP,"COUNTY IN ('Baker','Nassau','Putnam') AND RECV_DT >= DATE '2025-01-01'",FIELDS_ERP,120),('work',WORK,'COUNTY_NAME IN ('+','.join("'%s'"%n.upper() for n in COUNTIES.values())+')',FIELDS_WORK,120)]
    snapshots={}
    for name,url,where,fields,age in specs:
        p=cache/(name+'.json')
        if refresh or not p.exists(): p.write_text(json.dumps(fetch(s,url,where,fields,now,age)))
        snapshots[name]=json.loads(p.read_text())
    permits,hp=normalize_permits(snapshots['erp'],boundaries);work,hw=normalize_work(snapshots['work'],boundaries)
    projects=permits+work
    if len({p['projectId'] for p in projects})!=len(projects): raise ValueError('Duplicate output identities')
    report={'schemaVersion':1,'audience':'bba-nefl-beta','generatedAt':now.isoformat(),'projects':projects,'sourceSnapshots':[{k:v for k,v in x.items() if k!='features'} for x in snapshots.values()],'coverage':{c:{'name':n,'records':sum(p['countyID']=='FL-'+c for p in projects),'scope':'Regional FDOT planning; recent SJRWMD permit snapshot in Baker, Nassau and Putnam. Local municipal/building permits and western Baker water-district coverage are incomplete.'} for c,n in COUNTIES.items()},'withheld':hp+hw,'publicationAllowed':False}
    (out/'nefl-review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'projects':len(projects),'permits':len(permits),'planning':len(work),'withheld':len(hp+hw),'coverage':report['coverage']},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT/'research-output/nefl');p.add_argument('--refresh',action='store_true');a=p.parse_args();run(a.out,a.refresh)
