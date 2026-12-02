"""Approximate existing-road references only; new alignments are explicitly withheld."""
import json,re,math
from pathlib import Path
r=Path(__file__).resolve().parents[1]
roads=json.loads((r/'config/nefl-road-catalog.json').read_text())['projects']
work=json.loads((r/'research-output/nefl/sources/work.json').read_text())
index={}
def key(x):
 x=re.sub(r'[-. ]','',x.removeprefix('fdot-'))
 return x if re.fullmatch(r'\d{7}',x) else None
for road in roads:
 for k in {key(x) for x in road['aliases']+[road['id']]}-{None}:index.setdefault(k,[]).append(road)
groups={}
for f in work['features']:
 a=f['attributes'];k=str(a.get('WPITEM',''))+str(a.get('WPITMSEG',''));groups.setdefault(k,[]).append(f)
def simplify(ps,e=.00004):
 if len(ps)<3:return ps
 a,b=ps[0],ps[-1];dx=b[0]-a[0];dy=b[1]-a[1];den=dx*dx+dy*dy
 best=-1;ix=0
 for i,p in enumerate(ps[1:-1],1):
  t=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/den)) if den else 0
  d=(p[0]-a[0]-t*dx)**2+(p[1]-a[1]-t*dy)**2
  if d>best:best=d;ix=i
 return simplify(ps[:ix+1],e)[:-1]+simplify(ps[ix:],e) if best>e*e else [a,b]
routes=[];held=[]
for fin,fs in groups.items():
 matches={x['id']:x for x in index.get(fin,[])}
 if len(matches)!=1:
  held.append({'financial':fin,'reason':'No unique exact seven-digit road-catalog identity'});continue
 road=next(iter(matches.values()))
 types=' '.join(str(f['attributes'].get('PROJECT_TYPE','')) for f in fs).upper()
 if 'first coast expressway' in road['title'].lower() or any(x in types for x in ('NEW ROAD','NEW ALIGN','NEW BRIDGE')):
  held.append({'financial':fin,'reason':'New alignment needs project-specific plan; existing-road references excluded'});continue
 paths=[];seen=set()
 for f in fs:
  if f['attributes'].get('LOC_ERROR')!='NO ERROR':continue
  for ps in f.get('geometry',{}).get('paths',[]):
   if len(ps)<2 or any(len(p)<2 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in p[:2]) or not (-82.6<=p[0]<=-81 and 29.2<=p[1]<=30.9) for p in ps):continue
   signature=json.dumps(ps)
   if signature in seen:continue
   seen.add(signature);small=simplify([p[:2] for p in ps])
   if any((a[0]-b[0])**2+(a[1]-b[1])**2>=.01 for a,b in zip(small,small[1:])):continue
   paths.append([{'latitude':round(p[1],7),'longitude':round(p[0],7)} for p in small])
 if not paths or sum(map(len,paths))>4000:
  held.append({'financial':fin,'reason':'Missing geometry or exceeds display budget'});continue
 routes.append({'id':'fdot-reference-'+fin,'projectID':road['id'],'sourceProjectURL':road['sourceURL'],'sourceMapURL':'https://www.arcgis.com/apps/mapviewer/index.html?layers=47107b2e81ec4ee4beda8b02a286524e&find='+fin,'checkedAt':'2026-12-02','basis':'Approximate existing-road project reference from the FDOT adopted work-program GIS layer, updated '+work['sourceUpdatedAt']+'. Exact financial project '+fin+'. Separate source paths remain separate. This is not a proposed new-road design, lane-level work limit or right-of-way boundary. Funding years do not establish construction dates.','points':paths[0],'additionalPaths':paths[1:]})
from collections import Counter
counts=Counter(x['projectID'] for x in routes)
for x in routes:
 if counts[x['projectID']]>1: held.append({'financial':x['id'],'reason':'Multiple financial segments share one road-catalog page; require scope review'})
routes=[x for x in routes if counts[x['projectID']]==1]
(r/'research-output/nefl/road_routes_regional_review.json').write_text(json.dumps({'schemaVersion':1,'routes':routes},indent=2)+'\n')
(r/'research-output/nefl/route-audit.json').write_text(json.dumps({'routes':len(routes),'withheld':held,'catalogProjects':len(roads),'neverReplaceOriginalRoute':True},indent=2)+'\n')
print(len(routes),'additional existing-road overlays;',len(held),'work-program families held')
