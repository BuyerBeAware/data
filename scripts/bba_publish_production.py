"""Publish source-linked project locations from the vetted project feed."""
import argparse
from bba_display_policy import disposition, exclusions, reason
import datetime as dt
import json
import math
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BOUNDS = {
    "FL-12109": (29.3, 30.4, -81.8, -81.0),
    "FL-12019": (29.5, 30.35, -82.2, -81.45),
    "FL-12035": (29.15, 29.8, -81.65, -80.95),
}
HOSTS = {
    "webapp.sjcfl.us", "sjcfl.maps.arcgis.com", "maps.claycountygov.com",
    "www.palmcoast.gov", "flaglercountyfl-fcmaps.opendata.arcgis.com",
    "experience.arcgis.com", "permitting.sjrwmd.com",
}
INACTIVE = re.compile(r"^(?:(?:county )?(?:permit|application)|agency record|plan|project|approval)?\s*(?:withdrawn|denied|rejected|cancelled|canceled|abandoned|voided?|revoked|expired|superseded|terminated|completed)\b")
PUBLIC_FIELDS = set("""
projectId countyID title type status buyerCategories plannedYear address parcelNumber latitude longitude
details schedule sourceURL locationSourceKind locationSourceRef locationPrecision
locationEstimateBasis locationEvidenceURLs locationReviewedAt coordinateVerification
evidenceConfidence projectHorizon applicationType relatedApplicationIDs projectAliases
constructionStatus agencyPhaseStatus agencyProjectPhase applicationIssuedDate
dateCheckStatus dateCheckedAt dateEvidence evidenceEvents projectedCompletionDate
projectedStartDate recordStage timingEvidenceConflicts timingVerificationSummary
""".split())


def https_url(value):
    url = urlparse(value)
    return url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None


def point_evidence(row, features, checked_at):
    matches = features.get(row["projectId"], [])
    if len(matches) != 1:
        return row
    feature = matches[0]
    geometry = feature.get("geometry") or {}
    result = str(feature["attributes"].get("RESULT") or "").lower()
    if INACTIVE.match(result):
        return row
    if not all(isinstance(geometry.get(key), (float, int)) for key in ("x", "y")):
        return row
    if abs(geometry["x"] - row["longitude"]) > 0.00015 or abs(geometry["y"] - row["latitude"]) > 0.00015:
        return row
    link = row.get("locationSourceRef", "")
    query = parse_qs(urlparse(link).query).get("where", [])
    if urlparse(link).hostname != "services1.arcgis.com" or query != [f"PROJECT_NUM='{row['projectId']}'"]:
        return row
    return {**row, "locationPrecision": "estimated", "locationReviewedAt": checked_at,
            "locationEvidenceURLs": [row["sourceURL"], link],
            "locationEstimateBasis": "County GIS returned a representative point for this exact application. The marked location is approximate."}


def ready(row):
    if row.get("reviewOnly") is not True or row.get("publicationAllowed") is not False:
        return False
    county = row.get("countyID") or "FL-12109"
    if county not in BOUNDS or not all(row.get(key) for key in ("title", "type", "status", "sourceURL")):
        return False
    if reason(row, []) or any(INACTIVE.match(str(row.get(key) or "").lower().strip()) for key in ("status", "constructionStatus")):
        return False
    lat, lon = row.get("latitude"), row.get("longitude")
    south, north, west, east = BOUNDS[county]
    if not all(isinstance(n, (float, int)) and math.isfinite(n) for n in (lat, lon)):
        return False
    if not (south <= lat <= north and west <= lon <= east):
        return False
    source = row["sourceURL"]
    if not https_url(source) or urlparse(source).hostname not in HOSTS:
        return False
    links = row.get("locationEvidenceURLs") or []
    if not links or not all(https_url(link) for link in links):
        return False
    try:
        reviewed = dt.datetime.fromisoformat(row.get("locationReviewedAt", "").replace("Z", "+00:00"))
    except ValueError:
        return False
    return bool(reviewed.tzinfo and (row.get("locationPrecision") == "verified" or
                (row.get("locationPrecision") == "estimated" and row.get("locationEstimateBasis"))))


def apply_confirmed_tenants(projects, confirmations):
    by_id = {project["projectId"]: project for project in projects}
    updated = 0
    for confirmation in confirmations:
        project = by_id.get(confirmation["projectId"])
        if not project or project.get("title") != confirmation["title"]:
            continue
        tenant = confirmation["tenant"]
        aliases = project.get("projectAliases") or []
        details = project.get("details") or ""
        evidence = f'{confirmation["summary"]} Retailer confirmation: {confirmation["sourceURL"]}'
        changed = False
        if not any(alias.casefold() == tenant.casefold() for alias in aliases):
            project["projectAliases"] = [*aliases, tenant]
            changed = True
        if evidence not in details:
            # Older installed builds search details as well as the title.
            project["details"] = f"{details.rstrip()} {evidence}".strip()
            changed = True
        updated += changed
    return updated


def opportunity_ended(row, now):
    # Only opportunity-only pins expire at bid close. Retain independent projects.
    deadline = row.get("opportunityClosesAt")
    if not deadline:
        return False
    end = dt.datetime.fromisoformat(deadline.replace("Z", "+00:00"))
    return end <= now


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production", type=Path, default=Path("projects.json"))
    parser.add_argument("--feed", type=Path, default=Path("feeds/beta-v3.json"))
    parser.add_argument("--legacy-gis", type=Path)
    parser.add_argument("--confirmed-tenants", type=Path, default=Path("config/confirmed-tenants.json"))
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    current = json.loads(args.production.read_text())
    feed = json.loads(args.feed.read_text())
    rows = feed["projects"]
    if feed["audience"] != "bba-beta" or len({r["projectId"] for r in rows}) != len(rows):
        raise ValueError("Unexpected source feed audience or duplicate project IDs")
    existing = {row["projectId"] for row in current}
    if len(existing) != len(current):
        raise ValueError("Duplicate IDs in production")
    retired = {row["projectId"] for row in feed.get("displayExclusions", [])}
    retired.update(row["projectId"] for row in exclusions())
    now = dt.datetime.now(dt.timezone.utc)
    retired.update(r["projectId"] for r in current if opportunity_ended(r, now))
    # Remove only sourced retirements and explicit dispositions, never a missing snapshot.
    retained = [p for p in current if p["projectId"] not in retired and not any(
        disposition(p.get(field)) for field in ("status", "constructionStatus", "applicationDisposition", "applicationStatus"))]
    removed = len(current) - len(retained)
    features = {}
    if args.legacy_gis:
        for feature in json.loads(args.legacy_gis.read_text())["features"]:
            features.setdefault(feature["attributes"]["PROJECT_NUM"], []).append(feature)
    checked_at = dt.datetime.now(dt.timezone.utc).isoformat()
    additions, held = [], []
    for raw in rows:
        if raw["projectId"] in existing or raw["projectId"] in retired or opportunity_ended(raw, now):
            continue
        row = raw if raw.get("locationPrecision") else point_evidence(raw, features, checked_at)
        if not ready(row):
            held.append(raw["projectId"])
            continue
        public = {key: value for key, value in row.items() if key in PUBLIC_FIELDS}
        if raw.get("opportunityClosesAt"):
            public["opportunityClosesAt"] = raw["opportunityClosesAt"]
        public.update(reviewOnly=False, publicationAllowed=True)
        additions.append(public)
    published = retained + additions
    confirmations = json.loads(args.confirmed_tenants.read_text()) if args.confirmed_tenants.exists() else []
    enriched = apply_confirmed_tenants(published, confirmations)
    from bba_road_alignment import apply_clay_alignments
    route_updates = apply_clay_alignments(published, checked_at)
    if args.write and (removed or additions or enriched or route_updates):
        args.production.write_text(json.dumps(published, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"retained": len(retained), "removed": removed, "added": len(additions), "tenantAliasesUpdated": enriched, "roadAlignmentsAdded": route_updates, "held": held}, indent=2))


if __name__ == "__main__":
    main()
