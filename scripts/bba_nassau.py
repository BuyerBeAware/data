"""Anonymous Nassau planning search. Normal form submission; no login/challenge bypass."""
import hashlib,re,time
from datetime import datetime,timedelta
from urllib.parse import urljoin,urlsplit,parse_qs
from bs4 import BeautifulSoup
from bba_display_policy import disposition
BASE='https://aca-prod.accela.com'
URL=BASE+'/NASSAU/Cap/CapHome.aspx?module=Planning&TabName=Planning'
def form(html):
 b=BeautifulSoup(html,'html.parser');fields={}
 if not b.find('input',attrs={'name':'__VIEWSTATE'}) or not b.find(id=re.compile('txtGSStartDate$')):raise ValueError('Expected public search form missing')
 for x in b.select('input[name],select[name],textarea[name]'):
  if x.name=='select':
   o=x.find('option',selected=True) or x.find('option');fields[x['name']]=o.get('value','') if o else ''
  elif x.get('type') not in ['radio','checkbox','button','submit','image']:fields[x['name']]=x.get('value','')
 return fields

def is_planning_detail_url(url):
 u=urlsplit(url); q=parse_qs(u.query)
 return (u.scheme=='https' and u.hostname=='aca-prod.accela.com'
         and u.port in (None,443) and u.username is None and u.password is None
         and u.path.lower()=='/nassau/cap/capdetail.aspx'
         and q.get('agencyCode')==['NASSAU'] and q.get('Module')==['Planning']
         and all(len(q.get(key,[]))==1 for key in ('capID1','capID2','capID3')))

def parse_single_redirect(response,checked):
 # A normal Accela search with one result can redirect straight to its detail.
 if not (len(response.history)==1 and response.history[0].status_code in (302,303)
         and response.history[0].url==URL and response.history[0].request.method=='POST'
         and is_planning_detail_url(response.url)):
  raise ValueError('Unrecognized redirect from Nassau planning search')
 b=BeautifulSoup(response.text,'html.parser')
 identity=b.find(id='ctl00_PlaceHolderMain_lblPermitNumber')
 status_box=b.find(id='ctl00_PlaceHolderMain_divRecordStatus')
 number=identity.get_text(' ',strip=True) if identity else ''
 status=status_box.get_text(' ',strip=True).removeprefix('Record Status:').strip() if status_box else ''
 if not re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9]+)+',number) or not status:
  raise ValueError('Missing exact Nassau planning detail identity or status')
 ident='FL-12089:nassau-planning:'+number
 if disposition(status) or status.lower() in {'closed','completed','complete'}:
  return [],[{'id':ident,'reason':'Terminal/closed application','status':status}]
 return [{
  'id':ident,'county_id':'FL-12089','state':'FL','title':number,
  'record_number':number,'record_type':'nassau-planning','authority':'Nassau County Planning',
  'status':status,'address':'','applicationNumber':number,
  'description':'Single result returned by the bounded planning search. Detail shows no listing date. Administrative status only.',
  'source_urls':[response.url],'checked_at':checked,'coordinates':None,
  'physicalWorkDates':None,'physicalWorkStatus':'unknown','publication_eligible':False,
  'applicationEvents':[]
 }],[]

def parse(html,checked,start,end):
 b=BeautifulSoup(html,'html.parser');text=b.get_text(' ',strip=True)
 if re.search(r'cross.site request|an error has occurred|access denied|captcha|verify you are',text,re.I):raise ValueError('Search blocked or error page')
 match=re.search(r'(\d+) Record results matching',text)
 if not match:
  # The portal uses a separate notice (without a count/grid) for legitimate empty searches.
  start_field=b.find('input',id=re.compile('txtGSStartDate$'));end_field=b.find('input',id=re.compile('txtGSEndDate$'))
  if 'Your search returned no results. Please modify your search criteria and try again.' in text and start_field and end_field and start_field.get('value')==start.strftime('%m/%d/%Y') and end_field.get('value')==end.strftime('%m/%d/%Y'):
   return [],[]
  raise ValueError('Explicit result count missing; not an empty success')
 total=int(match.group(1));table=b.find('table',id=re.compile('gdvPermitList$'))
 rows=[];held=[];seen=set()
 for tr in table.select('tr') if table else []:
  link=tr.find('a',id=re.compile('hlPermitNumber$'))
  if not link:continue
  def value(suffix):
   x=tr.find(id=re.compile(suffix+'$'));return x.get_text(' ',strip=True) if x else ''
  number=value('lblPermitNumber1');url=urljoin(BASE,link.get('href',''))
  if not number or not is_planning_detail_url(url):raise ValueError('Untrusted or incomplete exact record link')
  ident='FL-12089:nassau-planning:'+number
  if ident in seen:raise ValueError('Duplicate planning identity')
  seen.add(ident);status=value('lblStatus');date=value('lblUpdatedTime')
  try:parsed=datetime.strptime(date,'%m/%d/%Y').date()
  except ValueError:raise ValueError('Invalid listing date')
  if not start<=parsed<=end:raise ValueError('Returned record outside requested window')
  if not status:raise ValueError('Missing record status')
  if disposition(status) or status.lower() in {'closed','completed','complete'}:
   held.append({'id':ident,'reason':'Terminal/closed application','status':status});continue
  rows.append({'id':ident,'county_id':'FL-12089','state':'FL','title':value('lblProjectName') or number,'record_number':number,'record_type':'nassau-planning','authority':'Nassau County Planning','status':status,'address':value('lblAddress'),'applicationNumber':number,'description':value('lblType')+'. Administrative application status, not physical construction.','source_urls':[url],'checked_at':checked,'coordinates':None,'physicalWorkDates':None,'physicalWorkStatus':'unknown','publication_eligible':False,'applicationEvents':[{'kind':'listing_date_as_published','date':parsed.isoformat(),'physicalWorkDate':False,'sourceURL':url}]})
 if len(rows)+len(held)!=total:raise ValueError('Search is paginated/truncated; subdivide date window before accepting')
 return rows,held

def collect(s,checked,now):
 end=now.date();start=end-timedelta(days=14);deadline=time.monotonic()+180
 def window(a,z):
  if time.monotonic()>deadline:raise ValueError('Nassau search time budget exhausted; no partial result accepted')
  r=s.get(URL,timeout=(12,35));r.raise_for_status();fields=form(r.text)
  fields.update({'__EVENTTARGET':'ctl00$PlaceHolderMain$btnNewSearch','__EVENTARGUMENT':'','ctl00$PlaceHolderMain$generalSearchForm$txtGSStartDate':a.strftime('%m/%d/%Y'),'ctl00$PlaceHolderMain$generalSearchForm$txtGSEndDate':z.strftime('%m/%d/%Y')})
  r=s.post(URL,data=fields,headers={'Referer':URL,'Origin':BASE},timeout=(12,45));r.raise_for_status()
  if len(r.content)>5_000_000:raise ValueError('Search response exceeds limit')
  if r.history:
   rows,held=parse_single_redirect(r,checked)
   return rows,held,[hashlib.sha256(r.content).hexdigest()]
  try:rows,held=parse(r.text,checked,a,z)
  except ValueError as e:
   if 'paginated/truncated' not in str(e) or a==z:raise
   middle=a+(z-a)//2
   left=window(a,middle);right=window(middle+timedelta(days=1),z)
   return left[0]+right[0],left[1]+right[1],left[2]+right[2]
  return rows,held,[hashlib.sha256(r.content).hexdigest()]
 rows,held,hashes=window(start,end)
 return rows,held,{'source':'nassau-planning','status':'bounded_listing_checked','sourceURL':URL,'checkedAt':checked,'records':len(rows),'withheld':len(held),'windowStart':start.isoformat(),'windowEnd':end.isoformat(),'responseSHA256':hashes,'coverageComplete':False,'scope':'Past 15 inclusive calendar days of public planning search only. Older/unchanged applications, building, development services, stormwater and municipalities remain gaps. Listing date is not a construction date.'}
