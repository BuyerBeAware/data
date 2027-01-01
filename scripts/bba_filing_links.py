"""Phase-specific filing evidence. No inferred geography, physical work dates or feed writes."""
import re
from urllib.parse import urlsplit
from bba_planning_review import CHECKS, TOPICS

INACTIVE={'denied','void','withdrawn','cancelled','canceled','expired','revoked'}
NUMBER=re.compile(r'\b(?:[A-Z]{1,4})-\d{2}-\d{6}\.\d{3}\b')

def followup_task(county,row):
    identity=row.get('record_number') or row['id']
    values=[identity,row.get('title',''),row.get('address','')]
    fields=row.get('official_fields',{})
    values += [str(fields[k]) for k in ('ADDRESS','SITE_ADDRESS','PARCEL','RE_NUMBER') if fields.get(k)]
    values += row.get('addressAliases',[])+row.get('entityAliases',[])
    terms=list(dict.fromkeys(str(v).replace('"','')[:150] for v in values if v))[:12]
    return {'recordID':row['id'],'countyID':county['id'],'exactIdentity':identity,
      'queries':[f'"{county["name"]}" "{term}" {topic}' for term in terms for topic in
        ('permit civil site clearing stormwater environmental water management','staff report parcel site plan amendment','construction start opening completion', *TOPICS)],
      'requiredEvidence':[*CHECKS,'Same county, exact record and phase; name/address matches are candidates only',
        'Follow explicit linked applications, civil plans, parcel IDs, alternate addresses and owner entities',
        'Separate sitework, lagoon/building, utilities and parent zoning; one denied application does not retire another active phase',
        'Record issued, review, hearing, approval and target dates as different event types; issued permit is not physical commencement',
        'Verify parcel/geometry before pin publication; no coordinates inferred from parent address'],
      'automaticPublication':False}

def validate_seed(seed):
    u=urlsplit(seed['url'])
    if u.scheme!='https' or u.netloc!='jaxepics.coj.net' or not re.fullmatch(r'/Permit/View/[A-Za-z0-9]+',u.path) or u.query or u.fragment:
        raise ValueError('Unapproved public permit detail URL')
    if not NUMBER.fullmatch(seed['number']):raise ValueError('Invalid exact permit identity')

def normalize(seed,overview,specs,fields,checked):
    validate_seed(seed)
    if seed['number'] not in overview:raise ValueError('Permit identity mismatch')
    if re.search(r'captcha|access denied|sign in to continue',overview,re.I):raise ValueError('Blocked source')
    if 'You are viewing this permit as a guest' not in overview:raise ValueError('Missing public detail content')
    def after(label):
        m=re.search(r'(?:^|\n)'+re.escape(label)+r'\s*\n([^\n]+)',overview)
        return m.group(1).strip() if m else None
    status=after('Status');issued=after('Issue Date')
    title=fields.get('Project Name');description=fields.get('Brief Description of Work')
    if not status or not title or not description:raise ValueError('Incomplete project-specific evidence')
    related=sorted(set(NUMBER.findall(specs))-{seed['number']})
    return {'recordID':seed['number'],'countyID':'FL-12031','sourceURL':seed['url'],'checkedAt':checked,
      'title':title,'description':description,'phase':seed['phase'],'address':after('Address'),
      'applicationStatus':status,'permitIssueDateAsPublished':issued,
      'inactiveApplication':status.lower() in INACTIVE,'relatedRecordNumbers':related,
      'relationshipBasis':'Explicit linked record numbers in official Specs; phase details require separate review',
      'physicalWorkStart':None,'openingDate':None,'geometry':None,
      'publicationAllowed':False,'confidence':'official_exact_record',
      'notice':'Permit issuance is an administrative event, not proof construction started. No status/date propagation to other phases.'}

def feedback(path,county_id):
    import json
    if not path.exists():return {'status':'not_run','records':[],'publicationAllowed':False}
    data=json.loads(path.read_text())
    if data['countyID']!=county_id:raise ValueError('Filing feedback county mismatch')
    return data
