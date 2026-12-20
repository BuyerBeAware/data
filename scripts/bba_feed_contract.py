"""Frozen app wire/merge contract gate. Public feed compatibility, not a factual accuracy audit."""
import argparse,json,math,re,subprocess
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/'config/app-consumer-contract.json'
SJC='FL-12109';FLAGLER='FL-12035';CLAY='FL-12019'
BOUNDS={SJC:(29.3,30.4,-81.8,-81),FLAGLER:(29.15,29.8,-81.65,-80.95),CLAY:(29.5,30.35,-82.2,-81.45)}
RETIREMENT_HOSTS={'webapp.sjcfl.us','www.sjcfl.us','www.jacksonville.gov','jaxcityc.legistar.com','www.claycountygov.com','www.palmcoast.gov','www.flaglercounty.gov','sjcfl.maps.arcgis.com','experience.arcgis.com','flaglercountyfl-fcmaps.opendata.arcgis.com','maps.coj.net'}
class ContractError(ValueError):pass

def require(value,reason):
 if not value:raise ContractError(reason)
def date(value):
 require(isinstance(value,str),'date_not_string')
 try:
  d=datetime.fromisoformat(value.replace('Z','+00:00'));require(d.tzinfo is not None,'date_timezone_missing');return d
 except ValueError:raise ContractError('invalid_date')
def https(value):
 try:
  if not isinstance(value,str):return None
  p=urlsplit(value)
  return p if p.scheme=='https' and p.hostname and p.username is None and p.password is None and p.port in (None,443) else None
 except ValueError:return None

def typed(value,kind,models,path):
 if kind=='String':require(isinstance(value,str),path+':string_required')
 elif kind=='Double':require(type(value) in (int,float) and math.isfinite(value),path+':finite_number_required')
 elif kind=='Bool':require(type(value) is bool,path+':boolean_required')
 elif kind.startswith('['):
  require(isinstance(value,list),path+':array_required')
  for item in value:typed(item,kind[1:-1],models,path+'[]')
 elif kind in models:model(value,models[kind],models,path)
 else:raise ContractError('unknown_contract_type:'+kind)
def model(value,schema,models,path):
 require(isinstance(value,dict),path+':object_required')
 for key,kind in schema['required'].items():
  require(key in value,path+':missing_'+key);typed(value[key],kind,models,path+'.'+key)
 for key,kind in schema['optional'].items():
  if key in value and value[key] is not None:typed(value[key],kind,models,path+'.'+key)

def county_id(row):return row.get('countyID') if row.get('countyID') is not None else SJC

def source(row):
 p=https(row.get('sourceURL'))
 if not p:return False
 county=county_id(row);q=parse_qs(p.query)
 if county==SJC:
  return (p.hostname=='webapp.sjcfl.us' and p.path in ['/CSubmitalWeb/Record','/CSubmitalWeb/Record.aspx','/WATSWebX/Permit/BLPermit.aspx']) or (p.hostname=='sjcfl.maps.arcgis.com' and p.path=='/apps/instant/basic/index.html' and '3fb1ca4c55be457bb294678067b8c9e6' in q.get('appid',[]))
 if county==CLAY:
  return (p.hostname=='maps.claycountygov.com' and p.path=='/portal/apps/mapviewer/index.html' and '196f11c3d78341e2bb18c3db36c4c552' in q.get('webmap',[])) or (p.hostname=='experience.arcgis.com' and p.path.strip('/')=='experience/95646f1556894445ac181d042999fa41')
 return county==FLAGLER and ((p.hostname=='www.palmcoast.gov' and p.path=='/geographic-information-system') or (p.hostname=='experience.arcgis.com' and p.path.strip('/')=='experience/b5cb5239bec440d3a0791b90205eb7dc') or (p.hostname=='flaglercountyfl-fcmaps.opendata.arcgis.com' and not p.path.strip('/')))

def validate(feed,previous=None,contract=None,now=None,source_checker=source,retirement_source_checker=None):
 contract=contract or json.loads(CONFIG.read_text());models=contract['models'];now=now or datetime.now(timezone.utc)
 require(isinstance(feed,dict),'envelope_required');require(type(feed.get('schemaVersion')) is int and feed['schemaVersion']==1,'schema_version');require(feed.get('audience')=='bba-beta','audience')
 require(len(json.dumps(feed,ensure_ascii=False,allow_nan=False).encode())<=8_000_000,'feed_too_large')
 counties=feed.get('counties');require(isinstance(counties,list) and all(isinstance(c,str) for c in counties),'county_array')
 require(len(counties)==len(set(counties)) and set(counties) in [{SJC,FLAGLER},{SJC,FLAGLER,CLAY}],'county_contract_changed')
 require(isinstance(feed.get('revision'),str) and re.fullmatch('[a-f0-9]{64}',feed['revision']),'revision')
 require(date(feed.get('generatedAt'))<now+timedelta(days=1),'future_feed_date')
 rows=feed.get('projects');require(isinstance(rows,list) and 0<len(rows)<=5000,'project_count')
 incoming={}
 for row in rows:
  model(row,models['FutureProject'],models,'project');ident=row['projectId'];require(ident and ident not in incoming,'duplicate_or_empty_project_id');incoming[ident]=row
  require(row.get('reviewOnly') is True and row.get('publicationAllowed') is False,'review_flags:'+ident)
  require(bool(row['title']) and source_checker(row),'untrusted_source:'+ident)
  county=county_id(row);require(county in counties,'project_county_not_in_envelope:'+ident)
  a,b,c,d=BOUNDS[county];require(a<=row['latitude']<=b and c<=row['longitude']<=d,'coordinate_out_of_scope:'+ident)
  precision=row.get('locationPrecision')
  require(precision in (None,'verified','estimated'),'location_precision:'+ident)
  if county!=SJC:require(precision=='estimated','county_requires_estimate:'+ident)
  if precision=='estimated':
   require(bool(row.get('locationEstimateBasis','').strip()),'estimate_basis:'+ident)
   links=[https(x) for x in row.get('locationEvidenceURLs') or []]
   require(any(p and '/rest/services/' not in p.path.lower() and not p.path.lower().endswith('/query') for p in links),'human_location_evidence:'+ident)
   date(row.get('locationReviewedAt'))
 ledger=feed.get('displayExclusions');ledger=[] if ledger is None else ledger;require(isinstance(ledger,list) and len(ledger)<=5000,'retirement_count')
 retired={}
 import bba_display_policy as policy
 for item in ledger:
  model(item,models['ProjectDisplayExclusion'],models,'retirement');ident=item['projectId'];require(ident and ident not in retired,'duplicate_or_empty_retirement')
  require(policy.disposition(item['disposition']) or item['disposition']=='completed','invalid_retirement_disposition:'+ident)
  p=https(item['sourceURL']);require(p and (p.hostname in RETIREMENT_HOSTS or (retirement_source_checker and retirement_source_checker(item))),'untrusted_retirement_source:'+ident)
  require(date(item['checkedAt'])<now+timedelta(days=1),'future_retirement_date:'+ident);retired[ident]=item
 require(not(set(incoming)&set(retired)),'retired_project_reintroduced')
 baseline=contract['freshInstallBaseline']
 for row in baseline+(previous or {}).get('projects',[]):
  ident=row['projectId']
  if ident in retired:continue
  require(ident in incoming,'required_project_missing_without_retirement:'+ident)
  require(all(row[k]==incoming[ident][k] for k in ('latitude','longitude')),'protected_coordinate_changed:'+ident)
 for row in (previous or {}).get('displayExclusions',[]):require(row['projectId'] in retired,'retirement_history_lost:'+row['projectId'])
 return {'status':'consumer_contract_passed','projects':len(rows),'retirements':len(ledger),'freshInstallBaseline':len(baseline),'priorCacheChecked':previous is not None,'factualAccuracyVerified':False,'notice':'Wire/merge acceptance only. Source freshness, coverage and project facts are separate gates.'}

def read_previous(ref,feed):
 expected={'HEAD:'+feed,'origin/main:'+feed}
 require(ref in expected,'unsupported_previous_ref')
 result=subprocess.run(['git','show',ref],cwd=ROOT,capture_output=True,check=True)
 return json.loads(result.stdout)
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--feed',required=True,choices=['feeds/beta.json','feeds/beta-v2.json']);p.add_argument('--previous-ref');p.add_argument('--out',type=Path,default=ROOT/'research-output/consumer-contract.json');a=p.parse_args()
 try:
  raw=(ROOT/a.feed).read_bytes();require(len(raw)<=8_000_000,'feed_bytes_too_large');feed=json.loads(raw)
  result=validate(feed,read_previous(a.previous_ref,a.feed) if a.previous_ref else None)
 except (ValueError,KeyError,TypeError,subprocess.CalledProcessError) as e:
  result={'status':'consumer_contract_failed','reason':str(e),'factualAccuracyVerified':False}
 a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));raise SystemExit(0 if result['status']=='consumer_contract_passed' else 1)
