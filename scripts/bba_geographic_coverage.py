"""Compare a county's geographic discovery with public map records for review."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/geographic-coverage.json"
PRODUCTION = ROOT / "projects.json"


def scope_for(county):
    return json.loads(CONFIG.read_text()).get(county["id"])


def search_tasks(county, scope):
    if not scope:
        return []
    area = "(" + " OR ".join(f'"{term}"' for term in scope["terms"]) + ")"
    place = '"Jacksonville"' if county["id"] == "FL-12031" else f'{county["name"]} Florida'
    return [
        (f'{place} {area} construction development groundbreaking', "news"),
        (f'{place} {area} building permit site clearing plat rezoning inspection', "official-or-developer-lead"),
        (f'{place} {area} road bridge capital project bid widening', "official-or-developer-lead"),
    ]


def in_bounds(point, bounds):
    lat = point.get("latitude")
    lon = point.get("longitude")
    west, south, east, north = bounds
    return isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (
        west <= lon <= east and south <= lat <= north
    )


def scope_report(county, scope, report, production):
    """Exact ID matches are evidence of coverage; unmatched rows require review."""
    bounds = scope["bounds"]
    queries = {q for q, _ in search_tasks(county, scope)}
    ids = {
        str(identity).strip().casefold()
        for row in production if row.get("countyID") == county["id"]
        for identity in [row.get("projectId"), *(row.get("relatedApplicationIDs") or [])]
        if identity
    }
    pins = [
        {"id": row["projectId"], "title": row.get("title"), "type": row.get("type")}
        for row in production if row.get("countyID") == county["id"] and in_bounds(row, bounds)
    ]
    current = [row for row in report["records"] if row.get("in_current_snapshot", True)]
    candidates = [
        {"id": row["id"], "title": row.get("title"), "recordType": row.get("record_type"),
         "sourceURLs": row.get("source_urls", []),
         "exactIDMatch": any(str(identity).strip().casefold() in ids
                             for identity in (row["id"], row.get("record_number")) if identity)}
        for row in current if in_bounds(row.get("location_candidate") or {}, bounds)
    ]
    return {
        "countyID": county["id"], "scope": scope, "coverageComplete": False, "publicationAllowed": False,
        "localMapPins": pins,
        "nearbySourceRecords": candidates,
        "countyRecordsWithoutLocatedCandidate": sum(not row.get("location_candidate") for row in current),
        "searchAttempts": [item for item in report["coverage"] if item.get("query") in queries],
        "indexedLeadsForReview": [
            {"title": lead.get("title"), "sourceURL": lead.get("source_url"),
             "queries": sorted(set(lead.get("queries", [lead.get("query")])) & queries)}
            for lead in report["leads"] if set(lead.get("queries", [lead.get("query")])) & queries
        ],
        "sourceCoverageGaps": report["known_gaps"],
        "interpretation": (
            "A search index or low mapped count does not establish completeness. "
            "Correlate by authoritative parcel or record and stage before publication. "
            "Road, planning, building and sitework sources must each be checked."
        ),
    }
