"""County-scoped public research datasets. Never publishes map pins or construction dates."""
import argparse,hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
import bba_county_discovery as discovery
from bba_display_policy import disposition
from bba_nefl_expansion import permit_url
import bba_nassau
from bba_source_health import collect_source
ROOT=Path(__file__).resolve().parents[1]
ERP='https://services.arcgis.com/s8wtJX9suxFen6TA/arcgis/rest/services/Environmental_Resource_Permit_ERP/FeatureServer/0'
ZONING='https://jaxzoningapplication.coj.net/'
NAMES={'FL-12003':'Baker','FL-12019':'Clay','FL-12031':'Duval','FL-12035':'Flagler','FL-12089':'Nassau','FL-12107':'Putnam','FL-12109':'St. Johns'}
ERP_FIELDS='OBJECTID,OFFCL_PRMT_ID,SEQ_NO,SITE_NM,PRMT_PROJ_NM,PRMT_STAGE,PRMT_STTS,RECV_DT,PRMT_DECISION_DT,PRMT_EXPIR_DT,COUNTY,DTL_APP_NO,LINK'
# Reviewed against the public active-status endpoint. New statuses fail closed for review.
ZONING_STATUS={'Z':{'FILED COMPLETE','PENDING','GIS SUFFICIENT','SUFFICIENT','PAID'},'L':{'FEE PAID','COUNCIL APPROVED (TRANS)','COUNCIL APPROVED (ADOPT)','CIM PENDING','STATE REVIEW PENDING','CHALLENGE PENDING','LEGISLATION PENDING'}}
def stamp():return datetime.now(timezone.utc).isoformat()
def write(path,data):
 path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')
def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def iso(ms):
 if type(ms) not in (int,float):return None
 try:return datetime.fromtimestamp(ms/1000,timezone.utc).date().isoformat()
 except (ValueError,OverflowError,OSError):return None
def base(ident,county,title,status,url,checked):
 return {'id':ident,'county_id':county,'state':'FL','title':title,'status':status,'source_urls':[url],'checked_at':checked,'coordinates':None,'horizon':'unknown','physicalWorkStatus':'unknown','physicalWorkDates':None,'publication_eligible':False,'description':'Application milestones do not establish physical construction or completion.'}
def normalize_zoning(data,statuses,checked):
 if not isinstance(data,list) or len(data)>25000:raise ValueError('Unexpected zoning list shape or size')
 if not isinstance(statuses,list) or not statuses:raise ValueError('Missing active status definitions')
 live={(s['StatusType'],s['StatusName']) for s in statuses};records=[];held=[];seen=set()
 for a in data:
  tracking=a.get('TrackingNumer','');kind=tracking.partition('-')[0]
  if kind not in {'Z','L'}:continue # Historical preservation has a separate scope/adapter.
  if not re.fullmatch('[ZL]-[0-9]+',tracking):raise ValueError('Invalid zoning tracking identity')
  if tracking in seen:raise ValueError('Duplicate zoning tracking identity')
  seen.add(tracking);status=a.get('Status');ident='FL-12031:jax-zoning:'+tracking
  if (kind,status) not in live or status not in ZONING_STATUS[kind] or disposition(status):
   held.append({'id':ident,'reason':'Inactive, terminal or unreviewed application status','status':status});continue
  app=a.get('ApplicationNumber') or '';address=a.get('Address') or ''
  if not isinstance(app,str) or not isinstance(address,str):raise ValueError('Invalid zoning application fields')
  title=('Land use amendment' if kind=='L' else 'Zoning application')+' '+(app or tracking)
  row=base(ident,'FL-12031',title,status,ZONING+tracking,checked)
  row.update(record_number=tracking,record_type='jacksonville-active-zoning',applicationNumber=app,address=address.strip(),description='Official active-list entry at '+address.strip()+'. Application status is not a construction status.',authority='City of Jacksonville Planning Department',activeListObserved=True,ordinances=[x for x in a.get('Ordinances',[]) if re.fullmatch(r'\d{4}-\d{1,4}',str(x))],applicationEvents=[],documents=[])
  hearings=a.get('HearingDate') or []
  if not isinstance(hearings,list):raise ValueError('Invalid hearing array')
  for event in hearings:
   if isinstance(event,str) and re.search(r'\d{1,2}/\d{1,2}/\d{4}',event):row['applicationEvents'].append({'kind':'hearing_as_published','text':event[:500],'sourceURL':ZONING+tracking,'physicalWorkDate':False})
  # Public project documents only. Do not replicate contact, ownership or alert-subscription fields.
  for doc in a.get('DocumentsAttachments') or []:
   name=doc.get('DocType','');desc=doc.get('Description','')
   if re.search(r'STAFF REPORT|SITE PLAN|LOCATION MAP|DEVELOPMENT PLAN|ZONING MAP',name+' '+desc,re.I) and not re.search(r'OWNER|AFFIDAVIT|AUTHORIZ|INVOICE|RECEIPT',name+' '+desc,re.I):
    params={'ApplicationNumber':app,'DocName':name,'DocDesc':desc,'TrackingNumer':tracking}
    row['documents'].append({'title':desc[:200] or name[:200],'url':ZONING+'Home/GetApplicationAttechmentDoc?'+urlencode(params)})
  records.append(row)
 return records,held

def collect_zoning(s,checked):
 r=s.get(ZONING,timeout=(12,35));r.raise_for_status()
 r=s.post(ZONING+'Home/GetAllRecord',json={'ID':''},timeout=(12,60));r.raise_for_status()
 if len(r.content)>30_000_000:raise ValueError('Zoning response exceeds limit')
 data=r.json();r=s.post(ZONING+'Home/GetAllAppStatus',json={'active':True},timeout=(12,35));r.raise_for_status()
 rows,held=normalize_zoning(data,r.json(),checked)
 return rows,held,{'source':'jacksonville-active-zoning','status':'configured_active_list_checked','checkedAt':checked,'records':len(rows),'withheld':len(held),'scope':'Public zoning and land-use active list only; excludes historic preservation and building/site-work permits','sourceURL':ZONING,'sourceSHA256':digest(data),'coverageComplete':False}

def normalize_erp(features,county,checked,source_updated,now):
 rows=[];held=[];seen=set();expected=NAMES[county]
 groups={}
 for f in features:
  a=f['attributes']
  if a.get('COUNTY')!=expected:raise ValueError('ERP county mismatch')
  if type(a.get('OFFCL_PRMT_ID'))!=int or a['OFFCL_PRMT_ID']<=0 or type(a.get('SEQ_NO'))!=int or a['SEQ_NO']<0:raise ValueError('Invalid exact permit/sequence identity')
  key=(a['OFFCL_PRMT_ID'],a['SEQ_NO'])
  groups.setdefault(key,[]).append(f)
 unique=[]
 for key,items in groups.items():
  # One exact permit/sequence can occupy several GIS features. Collapse only identical public facts.
  fingerprints={digest({k:v for k,v in item['attributes'].items() if k!='OBJECTID'}) for item in items}
  if len(fingerprints)>1:
   held.append({'id':county+':sjrwmd:'+str(key[0])+':'+str(key[1]),'reason':'Conflicting GIS facts for exact permit/sequence; manual review required'});continue
  unique.append(items[0])
 for f in unique:
  a=f['attributes'];permit=a.get('OFFCL_PRMT_ID');seq=a.get('SEQ_NO')
  if a.get('COUNTY')!=expected:raise ValueError('ERP county mismatch')
  if type(permit)!=int or permit<=0 or type(seq)!=int or seq<0:raise ValueError('Invalid exact permit/sequence identity')
  ident=county+':sjrwmd:'+str(permit)+':'+str(seq)
  if ident in seen:raise ValueError('Duplicate ERP permit/sequence identity')
  seen.add(ident);status=str(a.get('PRMT_STTS') or 'Not provided');stage=str(a.get('PRMT_STAGE') or '')
  expiry=iso(a.get('PRMT_EXPIR_DT'))
  if disposition(status) or disposition(stage) or (expiry and expiry<now.date().isoformat()):
   held.append({'id':ident,'reason':'Terminal or expired permit snapshot; not a current-project assertion'});continue
  # Closed is administrative, not necessarily construction completion; hold for exact-record review.
  if status.lower() in {'closed','complete','completed','never issued'} or stage.lower() in {'closed','complete','completed'}:
   held.append({'id':ident,'reason':'Administrative closure requires current project-status review'});continue
  url=permit_url(a)
  if not url:
   held.append({'id':ident,'reason':'Missing or mismatched agency-provided exact permit URL'});continue
  row=base(ident,county,str(a.get('PRMT_PROJ_NM') or a.get('SITE_NM') or ident),status,url,checked)
  row.update(record_number=str(permit)+'/'+str(seq),record_type='sjrwmd-erp',authority='St. Johns River Water Management District',applicationNumber=str(a.get('DTL_APP_NO') or ''),permitStage=stage,sourceUpdatedAt=source_updated,activeListObserved=False,sourceStatusCurrent=False,applicationEvents=[])
  for field,kind in [('RECV_DT','application_received'),('PRMT_DECISION_DT','permit_decision')]:
   date=iso(a.get(field))
   if date:row['applicationEvents'].append({'kind':kind,'date':date,'sourceURL':url,'physicalWorkDate':False})
  rows.append(row)
 return rows,held

def collect_erp(s,county,checked,now):
 meta=discovery.request_json(s,ERP,{'f':'json'});ms=meta.get('editingInfo',{}).get('dataLastEditDate');updated=iso(ms)
 if not updated:raise ValueError('Missing ERP source update date')
 age=(now.timestamp()*1000-ms)/86400000
 if age < -1:raise ValueError('ERP source date is in the future')
 # Query recently received AND recently edited records; older untouched records remain a coverage gap.
 year=now.year-1
 where="COUNTY='%s' AND (RECV_DT >= DATE '%s-01-01' OR EDIT_DATE >= DATE '%s-01-01')"%(NAMES[county],year,year)
 ids=discovery.request_json(s,ERP+'/query',{'f':'json','where':where,'returnIdsOnly':'true'})
 objects=ids.get('objectIds')
 if not isinstance(objects,list) or ids.get('exceededTransferLimit') or len(objects)>10000 or len(objects)!=len(set(objects)):raise ValueError('Incomplete ERP object enumeration')
 found={}
 for start in range(0,len(objects),100):
  batch=objects[start:start+100];page=discovery.request_json(s,ERP+'/query',{'f':'json','objectIds':','.join(map(str,batch)),'outFields':ERP_FIELDS,'returnGeometry':'false'})
  if page.get('exceededTransferLimit'):raise ValueError('ERP batch truncated')
  for f in page.get('features',[]):
   oid=f['attributes']['OBJECTID']
   if oid not in batch or oid in found:raise ValueError('Unexpected/duplicate ERP object')
   found[oid]=f
 if set(found)!=set(objects):raise ValueError('Missing ERP objects')
 rows,held=normalize_erp(list(found.values()),county,checked,updated,now)
 return rows,held,{'source':'sjrwmd-erp','status':'stale_snapshot' if age>30 else 'snapshot_checked','sourceURL':ERP,'checkedAt':checked,'sourceUpdatedAt':updated,'sourceAgeDays':round(age,1),'sourceSHA256':digest(list(found.values())),'records':len(rows),'withheld':len(held),'where':where,'coverageComplete':False,'scope':'Recent received/edited environmental permits in SJRWMD source only; not building permits, physical work or complete western Baker coverage'}

def supplement(county,out,state_dir=None):
 checked=stamp();s=discovery.session();rows=[];held=[];sources=[]
 for name,collector in [('sjrwmd-erp',lambda:collect_erp(s,county['id'],checked,datetime.now(timezone.utc)))]+([('jacksonville-active-zoning',lambda:collect_zoning(s,checked))] if county['id']=='FL-12031' else [])+([('nassau-planning',lambda:bba_nassau.collect(s,checked,datetime.now(timezone.utc)))] if county['id']=='FL-12089' else []):
  try:
   records,excluded,source=collect_source(name,collector,checked,state_dir);rows.extend(records);held.extend(excluded);sources.append(source)
  except Exception as e:sources.append({'source':name,'status':'failed','checkedAt':checked,'error':str(e)[:400],'coverageComplete':False})
 result={'schemaVersion':1,'countyID':county['id'],'generatedAt':checked,'records':rows,'withheld':held,'sources':sources,'publicationAllowed':False,'coverageComplete':False}
 write(out/(county['id']+'.supplement.json'),result);return result

def dataset(county,report,extra):
 if report['county_id']!=county['id'] or extra['countyID']!=county['id']:raise ValueError('Dataset county mismatch')
 rows=[];withheld=list(extra['withheld']);seen=set()
 for row in report['records']+extra['records']:
  if row['county_id']!=county['id']:raise ValueError('Record crosses dataset county')
  if not row.get('in_current_snapshot',True) and row.get('retainedFromOutage') is not True:continue
  if disposition(row.get('status')) or any(disposition(row.get(k)) for k in ['applicationStatus','applicationDisposition']):
   withheld.append({'id':row['id'],'reason':'Terminal application'});continue
  if row['id'] in seen:raise ValueError('Duplicate dataset identity')
  seen.add(row['id'])
  # No raw agency contact tables, applicant identity, geometry, or guessed map locations.
  keys=['id','county_id','state','title','description','status','source_urls','checked_at','record_number','record_type','authority','applicationNumber','address','applicationEvents','documents','ordinances','sourceUpdatedAt','sourceStatusCurrent','activeListObserved','retainedFromOutage','permitStage']
  clean={k:row[k] for k in keys if k in row};clean.update(coordinates=None,physicalWorkStatus='unknown',physicalWorkDates=None,publication_eligible=False);rows.append(clean)
 sources=[{k:c[k] for k in ['source','status','records','error','reason','checkedAt','lastSuccessfulCheck','outageSince','attempts','retainedRecords','escalate'] if k in c} for c in report['coverage']]+extra['sources']
 result={'schemaVersion':1,'audience':'bba-county-research-v1','countyID':county['id'],'countyName':county['name'],'generatedAt':extra['generatedAt'],'coverageComplete':False,'mapPublicationAllowed':False,'records':sorted(rows,key=lambda r:r['id']),'sources':sources,'knownGaps':county['coverage_gaps'],'withheld':withheld,'notice':'Research inputs only. No new verified pins, construction dates or complete county coverage asserted. Stale snapshots require current source confirmation.'}
 result['revision']=digest(result);return result

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--county',required=True,choices=list(NAMES));p.add_argument('--out',type=Path,default=ROOT/'research-output/county-agents');a=p.parse_args();county=next(c for c in json.loads((ROOT/'config/county-agents/nefl.json').read_text())['counties'] if c['id']==a.county);r=supplement(county,a.out);print(json.dumps({'county':a.county,'records':len(r['records']),'sources':r['sources']}));raise SystemExit(1 if any(s['status']=='failed' for s in r['sources']) else 0)
