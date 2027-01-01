"""Keep planning observations for review regardless of size, use or construction date."""
import re
from bba_display_policy import disposition

TOPICS = (
    'planning zoning board agenda minutes cases land use rezoning site plan',
    'variance special exception overlay tree removal dock setback parking public hearing',
    'subdivision plat development review proposed land use application decision withdrawn',
)
CHECKS = ['latest agenda and minutes', 'decision and later filings', 'exact site and jurisdiction',
          'live ID, alias, parcel and nearby duplicates', 'category and timing filters',
          'exclude inactive cases and personal information', 'separate permits from physical work']

def categories(text):
    rules = {
        'plans': r'rezon|land use|zoning map|planned unit development',
        'roads': r'road widening|turn lane|intersection|traffic signal|crosswalk|sidewalk',
        'homes': r'apartment|subdivision|townho|residential|single.family|dwelling',
        'businesses': r'commercial|retail|warehouse|restaurant|office|tavern|hotel|bakery|self.storage|event venue',
        'community': r'school|museum|park\b|library|hospital|community center|amphitheat',
        'utilities': r'stormwater|sewer|drainage|water treatment|utility|substation',
        'property': r'setback|dock|tree|canopy|pool|accessory|fence|variance|retaining wall',
    }
    return [k for k,v in rules.items() if re.search(v, text, re.I)] or ['other']

def review(rows, production, authority):
    """Group repeat hearings within one authority, never drop minor or undated filings."""
    live = {p['projectId'] for p in production}
    for p in production:
        if p['projectId'].startswith(authority + ':'):
            live.update(authority + ':' + key for key in p.get('relatedApplicationIDs') or [])
    result = {}
    for row in rows:
        case = row.get('case_number')
        key = case or row.get('id')
        if not key:
            raise ValueError('Missing planning record identity')
        pid = authority + ':' + case if case else key
        if pid.startswith('FL-12109:sjc:'):
            pid = ''.join(pid.split(':')[-2:])
        entry = result.setdefault(pid, dict(projectId=pid, possibleLiveMatch=pid in live,
                                           publicationAllowed=False, observations=[]))
        text = ' '.join(str(row.get(k) or '') for k in ('title','description','excerpt'))
        status = row.get('status') or ''
        entry['observations'].append(dict(
            observed=row.get('meeting') or row.get('checked_at'),
            minutesURL=row.get('minutes_url'),
            sources=[row['source_url']] if row.get('source_url') else row.get('source_urls',[]),
            categoryHints=categories(text),
            inactiveReview=bool(disposition(status) or re.search(
                r'\b(withdrawn|denied|revoked|cancell?ed|expired|superseded)\b', text, re.I)),
            stage='agenda' if case else 'search lead' if row.get('source_class') else 'agency record'))
    return dict(authority=authority, checks=CHECKS, cases=list(result.values()), publicationAllowed=False)
