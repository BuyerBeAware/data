"""Submit the county's public permit form; review-only identity feedback, never feed writes."""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib,json,re,time
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit,urljoin,parse_qs,urlencode
import requests
from bs4 import BeautifulSoup
from sjc_permits import USES
ROOT=Path(__file__).resolve().parents[1]
BASE='https://webapp.sjcfl.us/WATSWebX/Permit/'
SEARCH=BASE+'SearchPermit.aspx'
FIELDS={'address':'txtAddr','project_name':'txtProjNm','permit':'txtPermitNo','parcel':'txtParcel','clearance':'txtClrsht'}
DETAILS={'0':'BLPermit.aspx','1':'BLPermit.aspx','2':'APermitEL.aspx','3':'APermitPL.aspx','4':'APermitME.aspx','6':'APermitFR.aspx','7':'MHPermit.aspx','8':'APermitIG.aspx'}
class SearchError(ValueError):pass

def allowed(url):
 try:
  p=urlsplit(url)
  return p.scheme=='https' and p.hostname=='webapp.sjcfl.us' and not p.username and not p.password and p.port in (None,443) and p.path in ['/WATSWebX/Permit/'+x for x in ['SearchPermit.aspx','SearchResults.aspx','Inspection.aspx']+list(DETAILS.values())]+['/WATSWebX/Clrsht/ClrshtStatus.aspx']
 except ValueError:return False

def source_url(number):
 if not re.fullmatch(r'\d{6,12}',number) or number[0] not in DETAILS:raise SearchError('Unsupported permit identity')
 return BASE+DETAILS[number[0]]+'?'+urlencode({'PermitNo':number,'PopUp':'1'})

def form_fields(html,criteria,start=None,end=None):
 if not criteria and start is None:raise SearchError('Unbounded searches are not allowed')
 if any(k not in set(FIELDS)|{'permit_type','use_code'} or not isinstance(v,str) or not v.strip() or len(v)>100 or any(ord(c)<32 for c in v) for k,v in criteria.items()):raise SearchError('Invalid search criteria')
 if (start is None)!=(end is None) or (start is not None and not 0<=(end-start).days<=31):raise SearchError('Date windows must be0..31days')
 s=BeautifulSoup(html,'html.parser');fields={e['name']:e.get('value','') for e in s.select('input[type=hidden][name]')}
 if not fields.get('__VIEWSTATE') or not fields.get('__EVENTVALIDATION') or not s.select_one('[name="ctl00$cphBody$btnSearch"]'):raise SearchError('County form changed')
 fields.update({'ctl00$cphBody$ddPermitType':'-1','ctl00$cphBody$ddPU':'','ctl00$cphBody$btnSearch':'Search'})
 for k,v in criteria.items():
  if k=='permit_type':
   if v not in {'1','2','3','4','6','7','8'}:raise SearchError('Unknown permit type')
   fields['ctl00$cphBody$ddPermitType']=v
  elif k=='use_code':
   if v not in USES:raise SearchError('Unknown development use code')
   fields['ctl00$cphBody$ddPU']=v
  else:fields['ctl00$cphBody$'+FIELDS[k]]=v
 if start is not None:
  # Overlap endpoints so either exclusive/inclusive county date interpretation is covered.
  fields['ctl00$cphBody$TextBoxFromDt']=(start-timedelta(days=1)).strftime('%m/%d/%Y')
  fields['ctl00$cphBody$TextBoxToDt']=(end+timedelta(days=1)).strftime('%m/%d/%Y')
 return fields

def parsed_date(raw):
 raw=raw.strip()
 if not raw:return None
 for fmt in ['%m/%d/%Y %I:%M:%S %p','%m/%d/%Y']:
  try:return datetime.strptime(raw,fmt).date().isoformat()
  except ValueError:pass
 raise SearchError('Unknown county date format')

def detail(html,number):
 s=BeautifulSoup(html,'html.parser')
 heading=' '.join(s.stripped_strings)
 if not re.search(r'Permit\s*#\s*'+re.escape(number)+r'\b',heading):raise SearchError('Detail identity mismatch')
 def value(id):
  x=s.find(id='cphBody_'+id)
  return (x.get('value','') if x and x.name=='input' else x.get_text(' ',strip=True) if x else '').strip()
 return dict(permitNumber=number,sourceURL=source_url(number),title=value('txtName'),address=value('txtPrjAddr'),proposedUse=value('txtPropUse'),permitIssuedDate=parsed_date(value('txtIssueDt')),clearanceSheet=value('HyperLinkClrsht'))

def results(html,url):
 if not allowed(url):raise SearchError('Unexpected county result URL')
 p=urlsplit(url);args=parse_qs(p.query)
 if p.path.split('/')[-1] in DETAILS.values():
  numbers=args.get('PermitNo',[])
  if len(numbers)!=1:raise SearchError('Missing detail permit identity')
  return [detail(html,numbers[0])],False
 s=BeautifulSoup(html,'html.parser');text=s.get_text(' ',strip=True);grid=s.select_one('#cphBody_gvSearch')
 capped='maximum record retrieved' in text.lower() or 'list is incomplete' in text.lower()
 if grid is None:
  if re.search(r'no (?:records?|results?)(?: were)? found',text,re.I):return [],False
  ids=s.select_one('input#cphBody_hidClientIDs')
  if p.path.endswith('/SearchResults.aspx') and ids is not None and ids.get('value','').strip()=='' and all(s.find(id='cphBody_Label'+n) for n in ['1','2','3','4','5']) and s.select_one('input[name=__VIEWSTATE]'):
   return [],False
  raise SearchError('No recognizable results table; not treating page as empty')
 rows=[];seen=set()
 for tr in grid.select('tr'):
  links=tr.select('a[href]');a=next((a for a in links if re.fullmatch(r"javascript:PopPermit\('\d{6,12}'\);?",a.get('href',''))),None)
  if a is None:
   if tr.select('td') and not tr.select('th'):raise SearchError('Unrecognized result row/pagination')
   continue
  number=re.search(r"'(\d+)'",a['href'])[1];cells=tr.find_all('td',recursive=False)
  if len(cells)!=5 or number in seen:raise SearchError('Duplicate identity or changed county columns')
  seen.add(number);rows.append(dict(permitNumber=number,address=cells[1].get_text(' ',strip=True),useCode=cells[2].get_text(' ',strip=True),permitIssuedDate=parsed_date(cells[3].get_text(' ',strip=True)),sourceURL=source_url(number)))
 return rows,capped or len(rows)>=500

class Client:
 def __init__(self):self.s=requests.Session();self.requests=0
 def read(self,url,data=None):
  for _ in range(5):
   if not allowed(url):raise SearchError('Unapproved destination')
   self.requests+=1
   if self.requests>180:raise SearchError('County request budget exceeded')
   time.sleep(.5)
   r=self.s.request('POST' if data is not None else 'GET',url,data=data,timeout=(12,60),allow_redirects=False,stream=True)
   if r.status_code in [301,302,303,307,308]:
    new=urljoin(url,r.headers.get('Location',''));status=r.status_code;r.close()
    if not allowed(new):raise SearchError('Unapproved redirect')
    url=new
    if status in [301,302,303]:data=None
    continue
   r.raise_for_status();body=bytearray()
   for part in r.iter_content(65536):
    body.extend(part)
    if len(body)>8_000_000:r.close();raise SearchError('Response too large')
   r.close();return bytes(body).decode('utf-8-sig'),url
  raise SearchError('Too many redirects')
 def search(self,criteria,start=None,end=None):
  page,_=self.read(SEARCH);fields=form_fields(page,criteria,start,end)
  html,url=self.read(SEARCH,fields);rows,capped=results(html,url)
  if 'permit' in criteria and any(r['permitNumber']!=criteria['permit'] for r in rows):raise SearchError('Exact permit search mismatch')
  return rows,capped,hashlib.sha256(html.encode()).hexdigest()

def collect(client,criteria,start=None,end=None,depth=0):
 rows,capped,digest=client.search(criteria,start,end)
 if 'use_code' in criteria and any(r.get('useCode') and r['useCode']!=criteria['use_code'] for r in rows):raise SearchError('County ignored proposed-use filter')
 for r in rows:
  if 'use_code' in criteria:r['searchUseCode']=criteria['use_code']
 if capped:
  if start is None or start==end or depth>=6:raise SearchError('County truncated results; narrower criteria required')
  middle=start+(end-start)//2
  left,lproof=collect(client,criteria,start,middle,depth+1);right,rproof=collect(client,criteria,middle+timedelta(days=1),end,depth+1)
  return merge(left+right),lproof+rproof
 if start is not None:
  if any(not r.get('permitIssuedDate') for r in rows):raise SearchError('Date-filtered result missing issue date')
  if any(not (start-timedelta(days=1)).isoformat()<=r['permitIssuedDate']<=(end+timedelta(days=1)).isoformat() for r in rows):raise SearchError('County ignored date filters')
  rows=[r for r in rows if start.isoformat()<=r['permitIssuedDate']<=end.isoformat()]
 return rows,[dict(criteria=criteria,start=str(start) if start else None,end=str(end) if end else None,sourceSHA256=digest,records=len(rows),complete=True)]

def merge(rows):
 found={}
 for r in rows:
  n=r['permitNumber']
  if n in found:
   for k in ['address','permitIssuedDate','useCode']:
    if found[n].get(k) and r.get(k) and found[n][k]!=r[k]:raise SearchError('Conflicting same-permit evidence')
   found[n].update(r)
  else:found[n]=dict(r)
 return list(found.values())

def run(out,today=None,client=None,custom=None):
 today=today or datetime.now(ZoneInfo("America/New_York")).date();client=client or Client();stamp=datetime.now(timezone.utc).isoformat();allrows=[];proof=[];errors=[]
 # County-wide recent issues plus targeted exact identity checks; not pending/unissued coverage.
 tasks=[custom] if custom else [({'permit_type':'1','use_code':code},today-timedelta(days=6),today) for code in sorted(USES)]+[({'permit_type':'6'},today-timedelta(days=6),today),({'permit':'12515106'},None,None)]
 for criteria,start,end in tasks:
  try:
   rows,evidence=collect(client,criteria,start,end);allrows.extend(rows);proof.extend(evidence)
  except Exception as e:errors.append(dict(criteria=criteria,error=type(e).__name__,reason=str(e)[:180]))
 rows=merge(allrows)
 candidates=sorted([r for r in rows if not r.get('title')],key=lambda r:(not bool(re.search(r'210|US.?1',r.get('address',''),re.I)),r['permitNumber']))
 for row in candidates[:20]:
  try:
   html,url=client.read(row['sourceURL']);extra=detail(html,row['permitNumber']);merged=merge([row,extra])[0];row.update(merged)
  except Exception as e:errors.append(dict(permitNumber=row['permitNumber'],error=type(e).__name__,reason=str(e)[:180]))
 # Exact source identity feedback to existing pins, never a name-only/geocoded replacement.
 existing={}
 for path in [ROOT/'feeds/beta-v2.json',ROOT/'projects.json']:
  if not path.exists():continue
  data=json.loads(path.read_text());pins=data.get('projects',[]) if isinstance(data,dict) else data
  for p in pins:
   if isinstance(p,dict) and str(p.get('projectId','')).startswith('SJC-BP-'):existing[p['projectId']]=p
 for row in rows:
  pin=existing.get('SJC-BP-'+row['permitNumber']);row.update(countyID='FL-12109',checkedAt=stamp,existingProjectID=pin.get('projectId') if pin else None,needsLocationReview=True,physicalWorkDatesVerified=False,publicationAllowed=False,developmentLead=(row.get('useCode') or row.get('searchUseCode')) in USES or row['permitNumber'][0]=='6')
  row['followup']=['Cross-check exact permit/clearance and parcel with official geometry','Compare project description, phase and existing pin before any location change','Verify physical work dates separately; issue/close dates are permit events']
 report=dict(schemaVersion=1,status='partial' if errors else 'completed',checkedAt=stamp,searchURL=SEARCH,coverage='Public building searches by commercial/development use plus fire permits: recent7 issue days and exact permit regression. Excludes routine residential work, unissued records and complete history.',queries=proof,records=rows,errors=errors,publicationAllowed=False)
 out=Path(out);out.mkdir(parents=True,exist_ok=True);(out/'permit-search.review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'status':report['status'],'records':len(rows),'queries':len(proof),'errors':errors}));return report
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT/'research-output/permit-search')
 p.add_argument('--field',choices=sorted(FIELDS));p.add_argument('--query');p.add_argument('--start',type=date.fromisoformat);p.add_argument('--end',type=date.fromisoformat)
 a=p.parse_args()
 if bool(a.field)!=bool(a.query) or (a.start is None)!=(a.end is None):p.error('Provide field/query and optional paired start/end dates')
 custom=({a.field:a.query} if a.field else {},a.start,a.end) if a.field or a.start else None
 raise SystemExit(0 if run(a.out,custom=custom)['status']=='completed' else 1)
