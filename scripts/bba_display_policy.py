"""Active display eligibility. Audit history stays outside app-visible collections."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,re
ROOT=Path(__file__).resolve().parents[1]
TERMINAL={'withdrawn','denied','rejected','cancelled','canceled','abandoned','void','voided','revoked','expired','superseded','terminated'}
COMPLETE={'complete','completed','project complete','project completed','construction complete','construction completed','open to traffic','opened to traffic'}
def normal(value):return ' '.join(re.findall('[a-z]+',str(value or '').lower()))
def disposition(value):
 text=normal(value)
 for word in sorted(TERMINAL):
  if text==word or text.startswith(word+' ') or any(text==p+' '+word or text.startswith(p+' '+word+' ') for p in ['application','permit','plan','project','approval','county permit','county application','agency record']):return word
 if text in {'application failed','plan failed','project failed'}:return 'rejected'
 return None
def exclusions(root=ROOT):
 path=Path(root)/'config/display-policy.json'
 if not path.exists():return []
 data=json.loads(path.read_text());rows=data['displayExclusions']
 if data['schemaVersion']!=1 or len({r['projectId'] for r in rows})!=len(rows):raise ValueError('Invalid exclusion registry')
 if any((not disposition(r['disposition']) and r['disposition']!='completed') or not r.get('sourceURL','').startswith('https://') for r in rows):raise ValueError('Unsourced exclusion')
 return rows
def reason(row,registry=None):
 known=exclusions() if registry is None else registry
 ident=row.get('projectId',row.get('id',''))
 for r in known:
  if r['projectId']==ident:return r['disposition']
 for key in ['applicationDisposition','applicationStatus','status','constructionStatus']:
  value=disposition(row.get(key))
  if value:return value
 title=str(row.get('title','')).strip().lower()
 for word in TERMINAL:
  if title.endswith('('+word+')'):return word
 # Parse a dedicated agency-status label, not arbitrary narrative/mentions of neighbors.
 marker='Agency record status (not confirmation of physical completion): '
 for line in row.get('details','').splitlines():
  if line.startswith(marker):
   value=disposition(line[len(marker):])
   if value:return value
 application=any(w in row.get('type','').lower() for w in ['application','permit'])
 if normal(row.get('constructionStatus')) in COMPLETE or (not application and normal(row.get('status')) in COMPLETE):return 'completed'
 return None
def partition(rows,root=ROOT):
 registry=exclusions(root);by={r['projectId']:r for r in registry};active=[];retired=[]
 for r in rows:
  why=reason(r,registry)
  if not why:active.append(r);continue
  ident=r.get('projectId',r.get('id'))
  retired.append(by.get(ident) or {'projectId':ident,'disposition':why,'sourceURL':r['sourceURL'],'checkedAt':r.get('dateCheckedAt') or datetime.now(timezone.utc).isoformat()})
 return active,retired
def apply_output(output,retirements=(),root=ROOT,previous=None):
 out=dict(output);out['projects'],removed=partition(out['projects'],root)
 if 'researchProjects' in out:out['researchProjects']=[r for r in out['researchProjects'] if not reason(r,exclusions(root))]
 ledger={r['projectId']:r for r in (previous or {}).get('displayExclusions',[])}
 ledger.update({r['projectId']:r for r in out.get('displayExclusions',[])})
 for r in [*removed,*retirements,*exclusions(root)]:ledger[r['projectId']]=r
 if ledger:
  out['displayExclusions']=list(ledger.values())
  out['projects']=[r for r in out['projects'] if r['projectId'] not in ledger]
  if 'researchProjects' in out:out['researchProjects']=[r for r in out['researchProjects'] if r['projectId'] not in ledger]
 content=({'projects':out['projects'],'researchProjects':out.get('researchProjects',[]),'displayExclusions':out['displayExclusions']} if ledger else ({'projects':out['projects'],'researchProjects':out['researchProjects']} if out.get('researchProjects') else out['projects']))
 out['revision']=hashlib.sha256(json.dumps(content,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return out
