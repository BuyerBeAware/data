"""Publish isolated county research snapshots and honest delivery health; never app feeds."""
import argparse,hashlib,json,os,re,subprocess,zipfile,io
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlsplit
import requests
from bba_county_datasets import NAMES,digest,write
from bba_display_policy import disposition
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'feeds/county-research/v1'
REPO='BuyerBeAware/data'
API='https://api.github.com/repos/'+REPO

def date(value):
 d=datetime.fromisoformat(value.replace('Z','+00:00'))
 if d.tzinfo is None:raise ValueError('Missing timezone')
 return d

def validate(d,county,now):
 if d.get('schemaVersion')!=1 or d.get('audience')!='bba-county-research-v1' or d.get('countyID')!=county:raise ValueError('County research contract mismatch')
 if d.get('coverageComplete') is not False or d.get('mapPublicationAllowed') is not False:raise ValueError('Unexpected map/coverage claim')
 stamp=date(d['generatedAt'])
 if not timedelta(0)<=now-stamp<=timedelta(hours=48):raise ValueError('Dataset generation outside publication window')
 if digest({k:v for k,v in d.items() if k!='revision'})!=d.get('revision'):raise ValueError('Revision mismatch')
 rows=d.get('records');seen=set()
 if not isinstance(rows,list) or len(rows)>15000:raise ValueError('Unbounded records')
 for r in rows:
  ident=r.get('id')
  if not isinstance(ident,str) or not ident.startswith(county+':') or ident in seen or r.get('county_id')!=county:raise ValueError('Duplicate/mismatched record identity')
  seen.add(ident)
  if r.get('publication_eligible') is not False or r.get('coordinates') is not None or r.get('physicalWorkDates') is not None or r.get('physicalWorkStatus')!='unknown':raise ValueError('Research dataset cannot assert map pins/work dates')
  if disposition(r.get('status')):raise ValueError('Terminal application in current dataset')
  allowed={'id','county_id','state','title','description','status','source_urls','checked_at','record_number','record_type','authority','applicationNumber','address','applicationEvents','documents','ordinances','sourceUpdatedAt','sourceStatusCurrent','activeListObserved','permitStage','coordinates','physicalWorkStatus','physicalWorkDates','publication_eligible'}
  if set(r)-allowed:raise ValueError('Unapproved raw/contact fields')
  urls=r.get('source_urls')
  if not isinstance(urls,list) or not urls:raise ValueError('Missing provenance')
  for value in urls:
   u=urlsplit(value)
   if u.scheme!='https' or not u.hostname or u.username or u.password:raise ValueError('Unsafe source URL')
 if not isinstance(d.get('sources'),list) or not d['sources']:raise ValueError('Missing source health')
 return d

def publish(inputs,jobs,run,output,now):
 if run.get('head_branch')!='main' or run.get('event') not in {'schedule','workflow_dispatch'} or run.get('status')!='completed' or run.get('repository',{}).get('full_name')!=REPO:raise ValueError('Untrusted source workflow run')
 for name in ['tests','pin-qc']:
  matches=[j for j in jobs if j['name']==name]
  if len(matches)!=1 or matches[0].get('conclusion')!='success':raise ValueError('Required source gate failed: '+name)
 previous_index=json.loads((output/'index.json').read_text()) if (output/'index.json').exists() else {}
 if previous_index.get('sourceRunID',0)>run['id']:raise ValueError('Older source run cannot replace newer delivery')
 previous_runs={r['countyID']:r.get('sourceRunID') for r in previous_index.get('countyDatasets',[])}
 status=[];updates={}
 for county,name in NAMES.items():
  job=[j for j in jobs if j['name']=='county ('+county+')']
  previous=output/(county+'.json');current=inputs.get(county)
  problem=None
  if len(job)!=1 or job[0].get('conclusion')!='success':problem='county_job_not_successful'
  elif current is None:problem='county_artifact_missing'
  else:
   try:
    validate(current,county,now)
    cfg=next(c for c in json.loads((ROOT/'config/county-agents/nefl.json').read_text())['counties'] if c['id']==county)
    context=set(cfg.get('official_pages',[]))|{'news','public-community','official-or-developer-lead'}
    if any(s.get('status') in {'failed','deferred'} and s.get('source') not in context for s in current['sources']):raise ValueError('Unresolved primary intake failure or deferred record check')
    updates[previous]=current
   except (ValueError,KeyError,TypeError) as e:problem=str(e)[:200]
  prior=json.loads(previous.read_text()) if previous.exists() else None
  chosen=current if problem is None else prior
  status.append({'countyID':county,'name':name,'deliveryStatus':'updated_partial_research' if problem is None else ('retained_previous_dataset' if prior else 'unavailable'),'failure':problem,'records':len(chosen['records']) if chosen else 0,'datasetGeneratedAt':chosen.get('generatedAt') if chosen else None,'revision':chosen.get('revision') if chosen else None,'sourceRunID':run['id'] if problem is None else previous_runs.get(county),'latestAttemptRunID':run['id'],'latestAttemptIssues':[{'source':s.get('source'),'status':s.get('status')} for s in (current or {}).get('sources',[]) if s.get('status') in {'failed','deferred'}],'coverageComplete':False,'mapPublicationAllowed':False,'sourceWarnings':[{'source':s.get('source'),'status':s.get('status'),'sourceUpdatedAt':s.get('sourceUpdatedAt')} for s in (chosen or {}).get('sources',[]) if s.get('status') in {'failed','deferred','stale_snapshot'}]})
 # Validate everything before writing; a failed county retains exact previous bytes and timestamp.
 for path,data in updates.items():write(path,data)
 index={'schemaVersion':1,'audience':'bba-county-research-index-v1','checkedAt':now.isoformat(),'sourceRunID':run['id'],'countyDatasets':status,'coverageComplete':False,'mapPublicationAllowed':False,'notice':'Research delivery only. Read each source timestamp and coverage gaps. Not the iOS project feed and not complete county coverage.'}
 write(output/'index.json',index);return index

def download(run_id,s):
 def get(url):
  r=s.get(url,timeout=(12,45));r.raise_for_status();return r.json()
 run=get(API+'/actions/runs/'+str(run_id))
 if run.get('path')!='.github/workflows/bba-county-agents.yml':raise ValueError('Unexpected source workflow')
 jobs=get(API+'/actions/runs/'+str(run_id)+'/jobs?per_page=100')
 if jobs.get('total_count')!=len(jobs.get('jobs',[])):raise ValueError('Incomplete job enumeration')
 artifacts=get(API+'/actions/runs/'+str(run_id)+'/artifacts?per_page=100')
 if artifacts.get('total_count')!=len(artifacts.get('artifacts',[])):raise ValueError('Incomplete artifact enumeration')
 inputs={}
 for county in NAMES:
  matches=[a for a in artifacts['artifacts'] if a['name']=='county-agent-set-'+county and not a.get('expired')]
  if len(matches)>1:raise ValueError('Ambiguous county artifacts')
  if not matches:continue
  a=matches[0]
  if a['size_in_bytes']>25_000_000:raise ValueError('Artifact too large')
  url=API+'/actions/artifacts/'+str(a['id'])+'/zip';r=s.get(url,timeout=(12,60));r.raise_for_status()
  if len(r.content)>25_000_000:raise ValueError('Artifact download too large')
  with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
   names=[n for n in archive.namelist() if n==county+'.county-feed-v1.json']
   if len(names)!=1 or archive.getinfo(names[0]).file_size>30_000_000:raise ValueError('County dataset missing/unbounded')
   inputs[county]=json.loads(archive.read(names[0]))
 return inputs,jobs['jobs'],run

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run-id',required=True,type=int);p.add_argument('--out',type=Path,default=DATA);a=p.parse_args()
 if a.run_id<=0:raise ValueError('Invalid run ID')
 s=requests.Session();s.headers['Accept']='application/vnd.github+json'
 if os.environ.get('GITHUB_TOKEN'):s.headers['Authorization']='Bearer '+os.environ['GITHUB_TOKEN']
 inputs,jobs,run=download(a.run_id,s);index=publish(inputs,jobs,run,a.out,datetime.now(timezone.utc));print(json.dumps({'run':a.run_id,'counties':[(r['countyID'],r['deliveryStatus'],r['records']) for r in index['countyDatasets']]}))
