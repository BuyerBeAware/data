"""Review exact master-development parcels and related plan/permit identities."""
import json
import re
from pathlib import Path

import requests
from bba_clay_deep_dive import GIS, FIELDS, PublicPlans, fetch_json
from bba_county_datasets import ERP, ERP_FIELDS

ROOT = Path(__file__).resolve().parents[1]


def collect(config, client, plans):
    ids = config['parcel_ids']
    if not ids or any(not re.fullmatch(r'\d{2}-\d{2}-\d{2}-\d{6}-\d{3}-\d{2}', value) for value in ids):
        raise ValueError('Invalid Clay parcel identity')
    full_where = "ParcelDisp IN (" + ','.join("'" + p + "'" for p in ids) + ")"
    short_where = "SpatialID IN (" + ','.join("'" + p[9:] + "'" for p in ids) + ")"
    report = {'name':config['name'], 'publicationAllowed':False, 'parcels':[], 'cases':[], 'planDetails':[], 'environmentalPermits':[], 'errors':[]}
    jobs = [
        ('parcels', GIS+'7/query', {'where':full_where,'outFields':'ParcelDisp,StreetName,TotalAcres','returnGeometry':'false'}),
        *[('cases', GIS+str(layer)+'/query', {'where':short_where,'outFields':FIELDS,'returnGeometry':'false'}) for layer in (37,41)],
        ('environmentalPermits', ERP+'/query', {'where':f"OFFCL_PRMT_ID={int(config['environmental_permit_family'])} AND COUNTY='Clay'",'outFields':ERP_FIELDS,'returnGeometry':'false'})
    ]
    for kind, url, query in jobs:
        try:
            data=fetch_json(client,url,dict(query,f='json'))
            if data.get('exceededTransferLimit'):
                raise ValueError('Truncated listing')
            report[kind].extend(f['attributes'] for f in data['features'])
        except Exception as exc:
            report['errors'].append({'source':url,'reason':str(exc)[:300]})
    if {p['ParcelDisp'] for p in report['parcels']} != set(ids):
        report['errors'].append({'source':'parcel-set','reason':'Incomplete parcel identity coverage'})
    targets = dict(config['plan_cases'])
    for case in report['cases']:
        if case['MODULENAME']=='PlanManagement':
            targets.setdefault(case['CASEID'],case['CASENUMBER'])
    report['deferredPlanDetails']=max(0,len(targets)-20)
    for ident, number in list(targets.items())[:20]:
        try:
            report['planDetails'].append(plans.get(ident,number))
        except Exception as exc:
            report['errors'].append({'source':number,'reason':str(exc)[:300]})
    report['status']='partial' if report['errors'] else 'checked'
    return report


def main():
    config=json.loads((ROOT/'config/clay-curated/agricola-watch.json').read_text())
    report=collect(config,requests.Session(),PublicPlans())
    out=ROOT/'research-output/clay-deep-dive/agricola-parcel-watch.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'parcels':len(report['parcels']),'case_observations':len(report['cases']),'plans':len(report['planDetails']),'environmentalPermits':len(report['environmentalPermits'])}))


if __name__=='__main__':
    main()
