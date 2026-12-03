"""Clay exact-case GIS -> anonymous public portal status -> review queue.
Plan approval/completion is never physical construction. No production feed writes.
"""
import argparse,hashlib,json,re,time
from datetime import datetime,timezone,timedelta
from pathlib import Path
import requests
from bba_county_discovery import inside
from bba_nefl_expansion import permit_point
ROOT=Path(__file__).resolve().parents[1]
GIS='https://maps.claycountygov.com/server/rest/services/EnerGov_CSS_Dev_Map/MapServer/'
API='https://claycountyfl-energovpub.tylerhost.net/apps/selfservice/api'
PORTAL='https://claycountyfl-energovpub.tylerhost.net/apps/SelfService#/plan/'
WORK=['Subdivision Development Plan','Commercial Development Plan','Final Plat','Replat','Development Agreement','Development Agreement Amendment','Development Agreement (Type III)','PUD/PCD/PID/PS-5/BSC','CDD','Expedited State Review','State Coordinated Review','Small Scale Development']
FIELDS='OBJECTID,MODULENAME,CASEID,CASENUMBER,WORKCLASS,APPLICATIONDATE,PROJECTID,PROJECTNAME,SPATIALTYPE,SpatialID,CaseType'
SAFE=['PlanId','PlanNumber','PlanType','PlanStatus','ApplyDate','ExpireDate','CompleteDate','ApprovalExpireDate','WorkClassName','Description','MainAddress','MainParcelNumber','ProjectName','ProjectId','Approved']
CLOSED={'Void','Withdrawn','Review Expired','Denied','Approval Expired','Admin Closed'}
class CaseIdentityError(ValueError):pass
UUID=re.compile(r'^[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}$')
def norm(x):return re.sub('[^A-Z0-9]','',str(x).upper())
def fetch_json(s,url,params=None):
 r=s.get(url,params=params,timeout=(12,60));r.raise_for_status()
 if len(r.content)>8_000_000:raise ValueError('Source exceeded byte limit')
 d=r.json()
 if d.get('error'):raise ValueError('Agency GIS error')
 return d

def snapshot(s,layer):
 url=GIS+str(layer)+'/query';where="MODULENAME='PlanManagement' AND WORKCLASS IN ("+','.join("'%s'"%v for v in WORK)+')'
 d=fetch_json(s,url,{'f':'json','where':where,'returnIdsOnly':'true'});ids=d.get('objectIds')
 if ids is None or d.get('exceededTransferLimit') or len(ids)!=len(set(ids)) or len(ids)>20000:raise ValueError('Incomplete or excessive GIS identity enumeration')
 found={}
 for i in range(0,len(ids),100):
  batch=ids[i:i+100];d=fetch_json(s,url,{'f':'json','objectIds':','.join(map(str,batch)),'outFields':FIELDS,'returnGeometry':'true','outSR':4326})
  if d.get('exceededTransferLimit'):raise ValueError('GIS page truncated')
  for f in d.get('features',[]):
   oid=f['attributes']['OBJECTID']
   if oid not in batch or oid in found:raise ValueError('Unexpected/duplicate GIS row')
   found[oid]=f
 if set(found)!=set(ids):raise ValueError('Missing GIS rows')
 return {'layer':layer,'where':where,'features':list(found.values())}

def groups(snapshots):
 result={}
 for snap in snapshots:
  for f in snap['features']:
   a=f['attributes'];id=str(a.get('CASEID','')).lower()
   if not UUID.fullmatch(id) or not a.get('CASENUMBER') or a.get('MODULENAME')!='PlanManagement' or a.get('WORKCLASS') not in WORK:raise ValueError('Invalid planning-case identity')
   row=result.setdefault(id,{'caseID':id,'caseNumber':a['CASENUMBER'],'workClass':a['WORKCLASS'],'features':[]})
   if norm(row['caseNumber'])!=norm(a['CASENUMBER']) or row['workClass']!=a['WORKCLASS']:raise ValueError('Conflicting legal case identity')
   row['features'].append({'layer':snap['layer'],**f})
 return result

def sanitize_detail(payload,id,number,raw):
 v=payload.get('Result')
 if payload.get('Success') is not True or not isinstance(v,dict) or str(v.get('PlanId','')).lower()!=id or norm(v.get('PlanNumber',''))!=norm(number):raise CaseIdentityError('Public detail identity mismatch')
 if v.get('IsLoggedIn') is not False:raise ValueError('Expected anonymous public result')
 return {'checkedAt':datetime.now(timezone.utc).isoformat(),'sourceURL':API+'/energov/plans/'+id,'sourceSHA256':hashlib.sha256(raw).hexdigest(),'isAnonymous':True,'result':{k:v.get(k) for k in SAFE if isinstance(v.get(k),(str,int,float,bool)) or v.get(k)is None}}

class PublicPlans:
 def __init__(self):
  self.s=requests.Session();d=fetch_json(self.s,API+'/Home/GetTenants');rows=d.get('Result')
  if not isinstance(rows,list) or len(rows)!=1 or 'clay' not in (rows[0].get('FriendlyTenantName','')+rows[0].get('TenantName','')).lower():raise ValueError('Not the single public Clay tenant')
  t=rows[0];self.s.headers.update({'tenantId':str(t['TenantID']),'tenantName':t['TenantName'],'Tyler-TenantUrl':t['TenantUrl'],'Tyler-Tenant-Culture':'en-US','Accept':'application/json'})
 def get(self,id,number):
  if not UUID.fullmatch(id):raise ValueError('Invalid case GUID')
  time.sleep(.35);r=self.s.get(API+'/energov/plans/'+id,timeout=(12,45));r.raise_for_status()
  if len(r.content)>2_000_000:raise ValueError('Public detail too large')
  return sanitize_detail(r.json(),id,number,r.content)

def candidate(case,detail,boundary):
 parcel=(detail or {}).get('result',{}).get('MainParcelNumber');features=case['features']
 polygons=[f for f in features if (f.get('geometry') or {}).get('rings')]
 exact=[f for f in polygons if f['attributes'].get('SpatialID')==parcel]
 for f in exact+polygons:
  point=permit_point(f['geometry'],boundary)
  if point:
   return {**point,'sourceLayer':f['layer'],'sourceObjectID':f['attributes']['OBJECTID'],'spatialID':f['attributes'].get('SpatialID'),'basis':'Interior of sourced case-history parcel geometry; not proof of current parcel boundaries or a full development footprint','requiresCurrentParcelReview':True}
 for f in features:
  g=f.get('geometry') or {}
  if isinstance(g.get('x'),(int,float)) and isinstance(g.get('y'),(int,float)) and inside((g['x'],g['y']),boundary):
   return {'latitude':g['y'],'longitude':g['x'],'sourceLayer':f['layer'],'sourceObjectID':f['attributes']['OBJECTID'],'basis':'Official case-history representative point; current parcel/scope review required','requiresCurrentParcelReview':True}
 return None

def normalize(case,detail,point,old):
 v=(detail or {}).get('result',{});status=v.get('PlanStatus');name=v.get('ProjectName') or next((f['attributes'].get('PROJECTNAME') for f in case['features'] if (f['attributes'].get('PROJECTNAME')or'').strip()),None) or case['caseNumber']
 # No physical-work fields or construction years derived from these plan-review events.
 events=[{'kind':kind,'date':v[field]} for field,kind in [('ApplyDate','Plan application filed'),('CompleteDate','Plan review completed'),('ExpireDate','Plan expiration'),('ApprovalExpireDate','Plan approval expiration')] if v.get(field)]
 ids=[p['projectId'] for p in old if p.get('countyID')=='FL-12019' and norm(case['caseNumber']) in {norm(x) for x in p['projectId'].split(':')[2:-1]}]
 return {'id':'FL-12019:clay-development-case:'+case['caseID'],'countyID':'FL-12019','caseID':case['caseID'],'caseNumber':case['caseNumber'],'name':name,'workClass':case['workClass'],'sourceURL':PORTAL+case['caseID'],'currentPlanStatus':status or 'Not checked','detailCheckedAt':(detail or {}).get('checkedAt'),'officialFields':v,'planEvents':events,'locationCandidate':point,'existingProjectIDs':ids,'excludeAsActiveProposal':status in CLOSED,'physicalWorkDatesVerified':False,'publicationAllowed':False,'requiredNextChecks':['Exact current parcel or surveyed project boundary','Marketing/legal-name aliases need primary-source corroboration and matching geometry','Phase-specific physical-work evidence; plan approval/completion are not construction dates']}

def run(out,state,limit=200,offline=None):
 out.mkdir(parents=True,exist_ok=True);state.mkdir(parents=True,exist_ok=True);cache=state/'case-details';cache.mkdir(exist_ok=True);s=requests.Session();now=datetime.now(timezone.utc)
 if offline:
  snapshots=[json.loads((offline/f'cases-{i}.json').read_text()) for i in [37,41]]
  boundaries=json.loads((offline/'boundary.json').read_text())
 else:
  snapshots=[snapshot(s,i) for i in [37,41]]
  d=fetch_json(s,'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query',{'f':'json','where':"GEOID='12019'",'outFields':'GEOID','returnGeometry':'true','outSR':4326});features=d.get('features',[])
  if len(features)!=1 or features[0]['attributes']['GEOID']!='12019':raise ValueError('Wrong county boundary')
  boundaries=features[0]['geometry']['rings']
 cases=groups(snapshots);details={};errors=[];pending=[];quarantined=[]
 for id,c in cases.items():
  path=(offline/'case-details'/f'{id}.json') if offline else cache/(id+'.json')
  if path.exists():
   d=json.loads(path.read_text());stamp=datetime.fromisoformat(d['checkedAt'].replace('Z','+00:00'))
   if d.get('isAnonymous') is not True or not re.fullmatch('[a-f0-9]{64}',d.get('sourceSHA256','')) or d['result'].get('PlanId','').lower()!=id or norm(d['result'].get('PlanNumber',''))!=norm(c['caseNumber']):raise ValueError('Cached detail identity mismatch')
   if now-timedelta(days=7)<=stamp<=now+timedelta(minutes=10):details[id]=d;continue
  pending.append(id)
 if pending and not offline:
  client=PublicPlans()
  # Cached cases drop out of this queue, so every case gets a turn before revisits.
  for id in sorted(pending)[:limit]:
   try:
    d=client.get(id,cases[id]['caseNumber']);(cache/(id+'.json')).write_text(json.dumps(d,indent=2)+'\n');details[id]=d
   except CaseIdentityError:
    quarantined.append({'caseID':id,'reason':'Portal result does not match exact GIS case identity; excluded from current-status enrichment'})
   except Exception as e:
    errors.append({'caseID':id,'error':type(e).__name__})
    if isinstance(e,requests.HTTPError) and e.response.status_code in [401,403,429]:break
 old=json.loads((ROOT/'feeds/beta-v2.json').read_text()).get('projects',[]);records=[]
 for id,c in sorted(cases.items()):records.append(normalize(c,details.get(id),candidate(c,details.get(id),boundaries),old))
 report={'schemaVersion':1,'countyID':'FL-12019','checkedAt':now.isoformat(),'status':'partial' if errors else 'completed','gisComplete':True,'rawGISRows':sum(len(x['features']) for x in snapshots),'uniqueCases':len(cases),'currentDetailsChecked':len(details),'detailsPending':len(cases)-len(details),'detailCoverageComplete':len(details)==len(cases),'errors':errors,'quarantined':quarantined,'records':records,'publicationAllowed':False,'scope':'Development/subdivision plans, plats, PUDs and agreements; exact legal identities. Historical geometry and plan-review dates are not proof of physical construction.'}
 (out/'clay-deep-dive.review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['status','rawGISRows','uniqueCases','currentDetailsChecked','detailsPending','errors']}));return report
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT/'research-output/clay-deep-dive');p.add_argument('--state',type=Path,default=ROOT/'research-state/clay-deep-dive');p.add_argument('--detail-limit',type=int,default=200);p.add_argument('--offline',type=Path);a=p.parse_args()
 if not 1<=a.detail_limit<=700:p.error('detail-limit must be1..700')
 raise SystemExit(0 if run(a.out,a.state,a.detail_limit,a.offline)['status']=='completed' else 1)
