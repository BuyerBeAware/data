"""Keep planning observations for review regardless of size, use or construction date."""
import re
from bba_display_policy import disposition

EARLY_TOPICS = (
    '("accepting bids" OR RFP OR "request for proposals") (lease OR concession OR operator)',
    '("pre-bid" OR "invitation to bid" OR RFQ OR "pre-proposal") (renovation OR construction OR design OR improvements)',
)
TOPICS = (
    *EARLY_TOPICS,
    'planning zoning board agenda minutes cases land use rezoning site plan',
    'variance special exception overlay tree removal dock setback parking public hearing',
    'subdivision plat development review proposed land use application decision withdrawn',
)
CHECKS = ['verify current solicitation, amendments and closing time, site versus meeting venue, and any later award', 'latest agenda and minutes', 'decision and later filings', 'exact site and jurisdiction',
          'live ID, alias, parcel and nearby duplicates', 'category and timing filters',
          'exclude inactive cases and personal information', 'separate permits from physical work']

def categories(text):
    rules = {
        'plans': r'special use|rezon|land use|zoning map|planned unit development',
        'roads': r'road (?:reconstruction|construction)|roundabout|shared.use path|road widening|turn lane|intersection|traffic signal|crosswalk|sidewalk',
        'homes': r'apartment|subdivision|townho|residential|single.family|dwelling',
        'businesses': r'manufacturing|concession|bait (?:shop|shack)|commercial|retail|warehouse|restaurant|office|tavern|hotel|bakery|self.storage|event venue',
        'community': r'beach walkover|boat ramp|athletic complex|government complex|school|museum|\bpark\b|library|hospital|community center|amphitheat',
        'utilities': r'water (?:main|improvement)|communications? tower|stormwater|sewer|drainage|water reclamation|water treatment|utility|substation',
        'property': r'setback|dock|\btrees?\b|canopy|pool|accessory|fence|variance|retaining wall',
    }
    if re.search(r"veteran.s services.*office renovation", text, re.I):
        return ["community", "construction"]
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
