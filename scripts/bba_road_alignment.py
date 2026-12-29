"""Attach official project-specific lines to existing production road pins."""
import json
import math
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

CLAY_VIEWER = "https://experience.arcgis.com/experience/95646f1556894445ac181d042999fa41/"
CLAY_LAYER = (
    "https://services9.arcgis.com/pH6fw9gU2oojPvt8/arcgis/rest/services/"
    "Clay_County_Bonding_Projects_GIS_Viewer_WFL1/FeatureServer/3"
)
BASIS = (
    "Approximate alignment from Clay County's bonded transportation project layer. "
    "The existing pin marks a representative point on the alignment. "
    "County geometry does not establish lane-level limits or construction status."
)


def path_with_pin(path, pin):
    """Keep source vertices and insert the existing pin only if it lies on the line."""
    if not 2 <= len(path) < 2000:
        return None
    if any(len(point) != 2 or not (-82.6 <= point[0] <= -81 and 29.2 <= point[1] <= 30.9)
           for point in path):
        return None
    if any(not 0 < math.dist(a, b) < 0.05 for a, b in zip(path, path[1:])):
        return None
    if pin in path:
        return path
    distances = []
    for index, (a, b) in enumerate(zip(path, path[1:]), 1):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, ((pin[0] - a[0]) * dx + (pin[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        distances.append((math.dist(pin, (a[0] + t * dx, a[1] + t * dy)), index))
    distance, index = min(distances)
    if distance > 0.000001:
        return None
    return path[:index] + [pin] + path[index:]


def apply_clay_alignments(projects, checked_at):
    candidates = {}
    for row in projects:
        parts = row["projectId"].split(":")
        if (len(parts) == 4 and parts[:2] == ["FL-12019", "clay-bonded-roads"]
                and parts[2].isdigit() and parts[3].isdigit() and row.get("sourceURL") == CLAY_VIEWER
                and row.get("publicationAllowed") is True and not row.get("reviewOnly")):
            fid = int(parts[3])
            if fid in candidates:
                raise ValueError("Duplicate Clay road feature identity")
            candidates[fid] = (int(parts[2]), row)
    if not candidates:
        return 0
    query = urlencode(dict(objectIds=",".join(map(str, candidates)), outFields="FID,ProjectNo,Project_Name",
                           returnGeometry="true", outSR=4326, f="json"))
    try:
        with urlopen(f"{CLAY_LAYER}/query?{query}", timeout=20) as response:
            raw = response.read(2_000_001)
    except (URLError, TimeoutError):
        print("::warning::Clay road geometry source unavailable; retained previously verified routes.")
        return 0
    if len(raw) > 2_000_000:
        raise ValueError("Clay road geometry response exceeded size limit")
    data = json.loads(raw)
    if (data.get("geometryType") != "esriGeometryPolyline"
            or data.get("spatialReference", {}).get("wkid") != 4326
            or data.get("exceededTransferLimit")):
        raise ValueError("Expected complete Clay road polylines in WGS84")
    features = {}
    for feature in data["features"]:
        fid = feature["attributes"]["FID"]
        if fid in features or fid not in candidates:
            raise ValueError("Unexpected Clay road feature identity")
        features[fid] = feature
    updated = 0
    for fid, (number, row) in candidates.items():
        feature = features.get(fid, {})
        attrs = feature.get("attributes", {})
        paths = feature.get("geometry", {}).get("paths", [])
        if attrs.get("ProjectNo") != number or attrs.get("Project_Name") != row["title"] or len(paths) != 1:
            print(f"::warning::Clay alignment needs scope review for feature {fid}.")
            continue
        points = path_with_pin(paths[0], [row["longitude"], row["latitude"]])
        if not points:
            print(f"::warning::Clay alignment needs location review for feature {fid}.")
            continue
        route = dict(id=f"clay-bonded-road-{fid}", projectID=row["projectId"],
                     sourceProjectURL=CLAY_VIEWER, sourceMapURL=CLAY_VIEWER,
                     checkedAt=checked_at[:10], basis=BASIS,
                     points=[dict(latitude=lat, longitude=lon) for lon, lat in points])
        prior = row.get("roadAlignment")
        if prior and {k: v for k, v in prior.items() if k != "checkedAt"} == {
                k: v for k, v in route.items() if k != "checkedAt"}:
            continue
        if prior:
            print(f"::warning::Changed Clay route geometry requires review for feature {fid}.")
            continue
        row["roadAlignment"] = route
        updated += 1
    return updated
