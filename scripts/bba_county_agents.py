"""County-isolated instances of BBA's shared discovery, corroboration and review pipeline.
No feed writes. A cloned role is not proof that a county's permit portal is integrated.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import bba_county_discovery as discovery

ROOT=Path(__file__).resolve().parents[1]

def followups(county, report):
    tasks=[]
    for row in report.get('records',[]):
        identity=row.get('record_number') or row['id']
        tasks.append({'recordID':row['id'],'countyID':county['id'],'exactIdentity':identity,
            'queries':[f'"{county["name"]}" "{identity}" {topic}' for topic in
                ['staff report parcel site plan','construction start opening completion','amendment hearing approval denial']],
            'requiredEvidence':['Same county and exact legal identity/phase','Parcel or official project geometry; compare description and existing point','Dated project-specific passage; hearings, permits and fiscal years are separate events'],
            'automaticPublication':False})
    return tasks

def run(county, out, state):
    code=discovery.run(county,out,state)
    report=json.loads((out/(county['id']+'.review.json')).read_text())
    structured=bool(county.get('register') or county.get('gis'))
    result={'countyID':county['id'],'generatedAt':datetime.now(timezone.utc).isoformat(),
        'template':county['agent_set']['template'],'roles':county['agent_set']['roles'],
        'intakeStatus':'structured_adapter' if structured else 'needs_structured_adapter',
        'collectorExitCode':code,'coverageStatus':report['status'],
        'recordCount':len(report['records']),'leadCount':len(report['leads']),
        'knownGaps':report['known_gaps'],'followupTasks':followups(county,report),
        'publicationAllowed':False,'note':'Indexed leads and department pages are research inputs, not verified pins. Existing timing policy/publishers remain the acceptance gates.'}
    (out/(county['id']+'.agents.json')).write_text(json.dumps(result,indent=2)+'\n')
    # New county scaffolds can collect useful leads, but report missing adapters explicitly.
    # Structured adapters failing must remain a visible failed job.
    return code if structured else (1 if any(x['status']=='failed' for x in report['coverage']) else 0)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--county',required=True)
    p.add_argument('--config',type=Path,default=ROOT/'config/county-agents/nefl.json')
    p.add_argument('--out',type=Path,default=ROOT/'research-output/county-agents')
    p.add_argument('--state',type=Path,default=ROOT/'research-state/county-agents')
    a=p.parse_args();cfg=json.loads(a.config.read_text());county=next(c for c in cfg['counties'] if c['id']==a.county)
    raise SystemExit(run(county,a.out,a.state))
