"""Shared daily primary-source checks and pre-permit watches. No inferred work dates or pins."""
import argparse,hashlib,io,json,re,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit,urljoin
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[1]
FORECAST='https://www.jacksonville.gov/getContentAsset/0d0a9ad3-c799-41aa-b7cb-033c78708c71/135b97c9-84fa-4e82-b956-0fbccec4aa1f/PWEN-2026-Professional-Services-Forecast.pdf?language=en'
WATCHES={'FL-12109':['https://www.sjcfl.us/active-bids/'],'FL-12031':['https://www.jacksonville.gov/departments/office-of-administrative-services/procurement/jacksonville-area-bidding-opportunities',FORECAST],'FL-12019':['https://www.claycountygov.com/government/purchasing/formal-bid-solicitations']}
from bba_planning_review import EARLY_TOPICS
TOPICS=[*EARLY_TOPICS,'construction bid solicitation award engineering design forecast','planning zoning staff report development agreement','developer builder site plan phase opening schedule']
def stamp():return datetime.now(timezone.utc).isoformat()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def write(path,value):
 path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2)+'\n')
def clean(text):return ' '.join(text.split())
def safe(url):
 p=urlsplit(url)
 return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
def allowed(url,county):
 if not safe(url):return False
 hosts={urlsplit(u).hostname for u in county.get('official_pages',[])+county.get('project_watches',[])+WATCHES.get(county['id'],[])}
 hosts.update(urlsplit(g['url']).hostname for g in county.get('gis',[]))
 if county.get('register'):hosts.add(urlsplit(county['register']['base']).hostname)
 return urlsplit(url).hostname in hosts
def read(s,url):
 r=s.get(url,timeout=(12,35),allow_redirects=False);r.raise_for_status()
 if r.is_redirect:raise ValueError('Redirect needs authority review')
 raw=r.content
 if len(raw)>12_000_000:raise ValueError('Source exceeds budget')
 if raw.startswith(b'%PDF'):text=clean(' '.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(raw)).pages));links=[]
 else:
  soup=BeautifulSoup(raw,'html.parser')
  if re.search(r'captcha|access denied|sign in to continue',soup.get_text(' ',strip=True),re.I):raise ValueError('Access page is not project evidence')
  links=[urljoin(url,a['href']) for a in soup.select('a[href]') if re.search(r'bid|solicit|forecast|capital|agenda|construction|\.pdf',a.get_text(' ',strip=True)+' '+a['href'],re.I)]
  for tag in soup(['script','style','nav','footer']):tag.decompose()
  text=clean(soup.get_text(' ',strip=True))
 if len(text)<30:raise ValueError('No readable source text')
 return text,hashlib.sha256(raw).hexdigest(),list(dict.fromkeys(links))
def identity(text,row):
 number=str(row.get('record_number') or '')
 if len(re.sub(r'\W','',number))>=6 and re.sub(r'\W','',number.lower()) in re.sub(r'\W','',text.lower()):return number,'exact_record_number'
 # Names are corroboration candidates, never a legal join or a date/location transfer.
 title=clean(str(row.get('title','')))
 words=re.findall(r'[a-z]+',title.lower())
 if len(words)>=3 and len(title)>=15 and title.lower() in text.lower():return title,'name_only_review'
 return None,None
def fingerprint(row):
 return digest({k:row.get(k) for k in ['id','title','description','status','record_number','record_type','application_updated','source_urls','official_fields']})
def select(rows,state,limit):
 def key(row):
  old=state.get('checks',{}).get(row['id'],{});current=fingerprint(row)
  return (old.get('checkedAt','') if old.get('fingerprint')==current else '',row['id'])
 return sorted(rows,key=key)[:limit]
def structured_detail(s,row,county):
 cfg=next((g for g in county.get('gis',[]) if g['id']==row.get('record_type')),None)
 if cfg is None:return None
 oid=str(row['id']).split(':')[-1]
 if not oid.isdigit():raise ValueError('Expected exact source object ID')
 r=s.get(cfg['url']+'/query',params={'f':'json','objectIds':oid,'outFields':','.join(cfg['fields']),'returnGeometry':'false'},timeout=(12,35));r.raise_for_status();d=r.json();rows=d.get('features',[])
 if d.get('error') or d.get('exceededTransferLimit') or len(rows)!=1:raise ValueError('Missing or ambiguous official record')
 a=rows[0]['attributes']
 if str(a.get(cfg['oid']))!=oid or str(a.get(cfg['identity']))!=str(row.get('record_number')):raise ValueError('Exact structured identity mismatch')
 if not any(row.get('official_fields',{}).get(k) for k in ['GlobalID','PROJID']) and a.get(cfg['name'])!=row.get('title'):raise ValueError('Unkeyed source identity needs review')
 # Older OIDs must not attach a different project if the service has been republished.
 for key in ['GlobalID','PROJID']:
  old=row.get('official_fields',{}).get(key)
  if old and str(a.get(key))!=str(old):raise ValueError('Source identity changed')
 return {'status':'official_record_rechecked','sourceURL':cfg['map_url'],'sourceSHA256':hashlib.sha256(r.content).hexdigest(),'officialFields':a,'identityMethod':'exact_service_object_and_project_reference','physicalWorkDatesVerified':False}
def review(county,report,out,state_path,limit=20):
 state=json.loads(state_path.read_text()) if state_path.exists() else {};checks=[];watch=[];now=stamp();started=time.monotonic();s=requests.Session();s.headers['User-Agent']='BuyerBeAwarePublicProjectResearch/1.0'
 for row in select(report.get('records',[]),state,limit):
  if time.monotonic()-started>120:break
  urls=[u for u in row.get('source_urls',[]) if allowed(u,county) and '/rest/services/' not in u]
  result={'recordID':row['id'],'checkedAt':now,'fingerprint':fingerprint(row),'status':'no_primary_detail_url','publicationAllowed':False}
  if any(g['id']==row.get('record_type') for g in county.get('gis',[])):
   try:result.update(structured_detail(s,row,county))
   except Exception as e:result.update(status='unavailable',error=type(e).__name__)
  elif urls:
   url=urls[0]
   try:
    text,sha,_=read(s,url);matched,method=identity(text,row);result.update(sourceURL=url,sourceSHA256=sha,status='identity_checked' if method=='exact_record_number' else 'identity_review_required',identityMethod=method)
    # A reachable page or a name match never becomes a physical-work claim.
   except Exception as e:result.update(sourceURL=url,status='unavailable',error=type(e).__name__)
  checks.append(result);state.setdefault('checks',{})[row['id']]=result
 roots=list(dict.fromkeys(WATCHES.get(county['id'],[])+county.get('official_pages',[])[:2]+county.get('project_watches',[])[:6]));seen=set();queue=[(u,0) for u in roots];previous=state.setdefault('watches',{})
 while queue and len(watch)<10 and time.monotonic()-started<240:
  url,depth=queue.pop(0)
  if url in seen or not allowed(url,county):continue
  seen.add(url);result={'sourceURL':url,'checkedAt':now,'status':'unavailable','publicationAllowed':False}
  try:
   text,sha,links=read(s,url);old=previous.get(url,{});result.update(status='checked',sourceSHA256=sha,newOrChanged=sha!=old.get('sourceSHA256'),firstSeenAt=old.get('firstSeenAt',now))
   if depth==0:queue.extend((u,1) for u in links if allowed(u,county))
  except Exception as e:result['error']=type(e).__name__
  watch.append(result)
  if result['status']=='checked':previous[url]=result
 tasks=[]
 for row in report.get('records',[]):
  label=row.get('record_number') or row['title'];tasks.append({'recordID':row['id'],'countyID':county['id'],'queries':[f'"{county["name"]}" "{label}" {topic}' for topic in TOPICS],'required':['Exact county, legal identity and phase','Current parcel or official geometry','Event-specific source passage: procurement/approval are not physical construction'],'automaticPublication':False})
 result={'schemaVersion':1,'countyID':county['id'],'generatedAt':now,'targetCadenceHours':24,'status':'partial_coverage' if any(w['status']!='checked' for w in watch) or county.get('coverage_gaps') else 'configured_sources_checked','reviewedThisRun':len(checks),'recordsInQueue':len(report.get('records',[])),'evidenceChecks':checks,'sourceWatches':watch,'followupTasks':tasks,'coverageGaps':county.get('coverage_gaps',[]),'publicationAllowed':False,'notice':'Daily checks target public availability, not guaranteed capture within24hours. Private proposals and authenticated sources are coverage gaps. No inferred work dates, geometry or automatic name-only joins.'}
 write(out/(county['id']+'.evidence.json'),result);write(state_path,state);print(json.dumps({'county':county['id'],'primaryChecks':len(checks),'sourceWatches':len(watch),'unavailable':sum(w['status']!='checked' for w in watch)}));return result

CAPITAL='https://maps.coj.net/coj/rest/services/CapitalProjects/CapitalProjects/MapServer/2/query'
def road_snapshot(fields,sha):
 if fields.get('PROJID')!='011356' or fields.get('PROJNAME')!='Art Museum Drive Sidewalk' or fields.get('OBJECTID')!=981:raise ValueError('Capital project identity changed')
 if fields.get('PROJPHASE')!='Planning' or fields.get('EXCLUDED')!=0:raise ValueError('Capital phase needs review')
 scope=fields.get('PROJDESC','')
 if not all(x in scope for x in ['Beach Boulevard','Atlantic Boulevard','Emerson Street']):raise ValueError('Project limits changed')
 return {'schemaVersion':1,'status':'completed','generatedAt':stamp(),'projects':[{'id':'FL-12031:coj-capital:011356:sidewalk-design','title':'Art Museum Drive Sidewalks — Beach to Atlantic','summary':'Jacksonville capital project011356 identifies missing sidewalks along Art Museum Drive between Beach Boulevard and Atlantic Boulevard, including bridge work and sidewalks beneath the Emerson Street overpass. The city currently labels the project Planning. Physical construction dates and the identity of any separate engineering proposal are not verified. The separate Art Museum Drive Bridge repair record is not merged into this project. A representative map pin is withheld because this capital record has no geometry.','status':'Planning','county':'Duval','sourceURL':'https://maps.coj.net/capitalprojects/','checkedAt':stamp(),'start':None,'completion':None,'aliases':['Art Museum Drive','011356'],'documents':[{'title':'City capital project dashboard — project011356','url':'https://maps.coj.net/capitalprojects/'}],'mapURL':None,'publicationAllowed':False}],'sourceSHA256':sha,'notice':'Procurement quarters, bid deadlines and capital funding years are not physical construction dates. No uncertain road pins or route geometry.'}
def publish_roads(root=ROOT):
 target=root/'feeds/planning-roads-v1.json'
 s=requests.Session()
 try:
  r=s.get(CAPITAL,params={'f':'json','where':"PROJID='011356'",'outFields':'OBJECTID,PROJID,PROJNAME,PROJDESC,PROJPHASE,EXCLUDED','returnGeometry':'false'},timeout=(12,35))
  r.raise_for_status()
 except requests.RequestException as exc:
  if not target.exists():raise
  old=json.loads(target.read_text())
  if not any(row['id']=='FL-12031:coj-capital:011356:sidewalk-design' for row in old['projects']):raise
  write(root/'research-output/prepermit-source-status.json',{'status':'source_unavailable_previous_catalogue_retained','checkedAt':stamp(),'sourceURL':CAPITAL,'error':str(exc)[:200]})
  print('::warning::City capital source unavailable; last verified catalogue retained without updating its timestamp')
  return old
 payload=r.json();rows=payload.get('features',[])
 if payload.get('error') or payload.get('exceededTransferLimit') or len(rows)!=1:raise ValueError('Missing or ambiguous capital identity')
 data=road_snapshot(rows[0]['attributes'],hashlib.sha256(r.content).hexdigest());target=root/'feeds/planning-roads-v1.json'
 if target.exists():
  old=json.loads(target.read_text());incoming={r['id']:r for r in data['projects']}
  data['projects']=[incoming.pop(r['id'],r) for r in old['projects']]+list(incoming.values())
 data['revision']=digest(data['projects']);write(target,data);write(root/'research-output/prepermit-source-status.json',{'status':'checked','sourceURL':CAPITAL,'checkedAt':stamp()});return data
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--publish-roads',action='store_true');p.add_argument('--county');p.add_argument('--limit',type=int,default=20);a=p.parse_args()
 if a.publish_roads:print(json.dumps({'roadProjects':len(publish_roads()['projects'])}))
 else:
  if not a.county or not 1<=a.limit<=100:p.error('--county and limit1..100 required')
  county=next(c for c in json.loads((ROOT/'config/county-agents/nefl.json').read_text())['counties'] if c['id']==a.county);out=ROOT/'research-output/county-agents';report=json.loads((out/(a.county+'.review.json')).read_text());review(county,report,out,ROOT/'research-state/county-agents'/(a.county+'.evidence-state.json'),a.limit)
