"""Resolve permit addresses to exact county GIS site points, including unit disambiguation."""
import re
from sjc_permits import address_key, pin_id


def key(value):
    return address_key(value.upper().replace('SAINT JOHNS', 'ST JOHNS'))


def compact(value):
    return re.sub(r'[^A-Z0-9]', '', str(value).upper())


def unique_address_point(address, features):
    matches = [feature for feature in features
               if key(feature['attributes']['address']) == key(address)]
    unit = re.search(r'\b(?:STE|SUITE|UNIT|BLDG|BUILDING)\s*(.+)$', address, re.I)
    points = {(f['geometry']['x'], f['geometry']['y']) for f in matches}
    if len(points) > 1:
        if unit:
            matches = [f for f in matches if f['attributes'].get('unit')
                       and compact(f['attributes']['unit']) == compact(unit[1])]
        else:
            matches = [f for f in matches if not str(f['attributes'].get('unit') or '').strip()
                       and not str(f['attributes'].get('unit_type') or '').strip()]
        points = {(f['geometry']['x'], f['geometry']['y']) for f in matches}
    if len(points) != 1:
        return None
    point = next(iter(points))
    return dict(longitude=point[0], latitude=point[1],
                siteIDs=sorted({f['attributes']['siteid'] for f in matches}))


def current_parcels(features):
    return sorted({pin_id(f['attributes']['pin']) for f in features})
