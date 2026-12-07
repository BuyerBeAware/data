"""Reverify one curated Laurelton estimate; retain every existing beta-v2 pin/coordinate."""
import argparse,json,re
from datetime import datetime,timezone
from pathlib import Path
from bs4 import BeautifulSoup
import requests
from bba_county_discovery import inside
from bba_clay_deep_dive import PublicPlans,fetch_json
import bba_publish_feed as core
ROOT=Path(__file__).resolve().parents[1]
ID='FL-12019:community:laurelton-governors-park'
CASE='fd984a46-63ee-4941-8ba0-a835b3b442c2'

def verified_row(root=ROOT):
 row=dict(json.loads((root/'config/clay-curated/laurelton.json').read_text())['projects'][0])
 if row.get('projectId')!=ID or row.get('countyID')!='FL-12019' or row.get('plannedYear')!='Not provided' or any(row.get(k) for k in ['projectedStartDate','projectedCompletionDate','applicationCompletedDate']):raise ValueError('Unexpected curated identity or work date')
 s=requests.Session();r=s.get('https://laureltonfl.com/',timeout=(12,45));r.raise_for_status()
 if len(r.content)>4_000_000:raise ValueError('Developer page too large')
 text=BeautifulSoup(r.text,'html.parser').get_text(' ',strip=True);text=re.sub(r'\s+',' ',text)
 if 'Laurelton' not in text or 'A new master-planned community under construction near Jacksonville' not in text:raise ValueError('Current developer construction statement changed; manual review required')
 case=PublicPlans().get(CASE,'PLAT0425-00014')['result']
 if 'Governors Park' not in str(case.get('ProjectName')) or 'Laurelton' not in str(case.get('Description')):raise ValueError('County marketing/legal-name link changed')
 url='https://maps.claycountygov.com/server/rest/services/CDD/MapServer/0/query';d=fetch_json(s,url,{'f':'json','where':"Name='Governors Park South Community Development District'",'outFields':'OBJECTID,Name,Ordinance','returnGeometry':'true','outSR':4326});fs=d.get('features',[])
 if d.get('exceededTransferLimit') or len(fs)!=1 or fs[0]['attributes']['Name']!='Governors Park South Community Development District':raise ValueError('Missing/ambiguous exact district geometry')
 point=(row['longitude'],row['latitude'])
 if not inside(point,fs[0]['geometry']['rings']):raise ValueError('Reviewed point outside current district; no automatic move')
 d=fetch_json(s,'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query',{'f':'json','where':"GEOID='12019'",'outFields':'GEOID','returnGeometry':'true','outSR':4326});fs=d.get('features',[])
 if len(fs)!=1 or fs[0]['attributes']['GEOID']!='12019' or not inside(point,fs[0]['geometry']['rings']):raise ValueError('County identity/containment failed')
 stamp=datetime.now(timezone.utc).isoformat();row.update(locationReviewedAt=stamp,dateCheckedAt=stamp)
 row['researchContext']=row['researchContext'].replace('checked '+row['researchContext'].split('checked ',1)[1][:10],'checked '+stamp[:10])
 core.validate([row]);return row

def publish(root,row):
 if row.get('projectId')!=ID:raise ValueError('Only the reviewed Laurelton record can be published')
 target=root/'feeds/beta-v2.json';old=json.loads(target.read_text());core.validate(old['projects'])
 if old.get('counties')!=['FL-12109','FL-12035','FL-12019'] or old.get('audience')!='bba-beta':raise ValueError('Unexpected beta-v2 contract')
 rows,changes=core.merge(old['projects'],[row]);out=dict(old);out['projects']=rows;out['generatedAt']=datetime.now(timezone.utc).isoformat();out['revision']=core.digest({'projects':rows,'researchProjects':old.get('researchProjects',[])} if old.get('researchProjects') else rows)
 out=core.display_policy.apply_output(out,changes.get('retirements',[]),root=root)
 if len(json.dumps(out).encode())>8_000_000:raise ValueError('Native feed byte budget exceeded')
 # Original metadata, research records, IDs and coordinates remain intact.
 core.write(root/'feeds/history-v2'/(old['revision']+'.json'),old);core.write(root/'feeds/history-v2'/(out['revision']+'.json'),out);core.write(target,out)
 core.write(root/'feeds/latest-clay-curated-publication.json',{'generatedAt':out['generatedAt'],'recordID':ID,'changes':changes,'scope':'One reviewed community estimate; not full Clay development coverage'})
 print(json.dumps({'published':ID,'total':len(rows),'changes':changes}));return out,changes
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--publish',action='store_true');a=p.parse_args();row=verified_row();out=ROOT/'research-output/clay-deep-dive';out.mkdir(parents=True,exist_ok=True);core.write(out/'laurelton.verified.json',row)
 if a.publish:publish(ROOT,row)
 else:print('Laurelton identity, current primary statement, district/county geometry verified; no feed changed')
