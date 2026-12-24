"""Find named commercial operators and site leads in the seven county datasets."""
import argparse
import json
import re
from pathlib import Path


def scan(root, profile):
    operator = re.compile("|".join(profile["operatorPatterns"]), re.I)
    sites = re.compile("|".join(profile["sitePatterns"]), re.I)
    sources = [(root / "projects.json", "production"), (root / "feeds/beta-v3.json", "beta")]
    sources.extend((p, "county research") for p in sorted((root / "feeds/county-research/v1").glob("FL-*.json")))
    matches = {}
    coverage = []
    for path, channel in sources:
        data = json.loads(path.read_text())
        rows = data if isinstance(data, list) else data.get("projects", data.get("records", []))
        coverage.append({"file": str(path.relative_to(root)), "records": len(rows)})
        for row in rows:
            title = row.get("title") or ""
            description = row.get("description") or row.get("details") or ""
            aliases = " ".join(row.get("projectAliases") or [])
            named = operator.search(" ".join((title, aliases)))
            mentioned = operator.search(description)
            site = sites.search(title)
            if not (named or mentioned or site):
                continue
            project = row.get("projectId") or row.get("id")
            urls = row.get("source_urls") or [row.get("sourceURL")]
            key = (row.get("countyID") or row.get("county_id"), tuple(url for url in urls if url) or (project,))
            hit = matches.setdefault(key, {
                "projectId": project, "county": key[0], "title": title, "sources": list(key[1]),
                "channels": [], "status": row.get("status"), "publicationEligible": False,
                "match": "operator named in title or alias" if named else (
                    "operator mentioned in description" if mentioned else "site-name lead only"),
            })
            if channel not in hit["channels"]:
                hit["channels"].append(channel)
    return {"operator": profile["name"], "coverage": coverage, "trackedSites": profile["trackedSites"],
            "matches": sorted(matches.values(), key=lambda r: (r["match"], r["title"].lower())),
            "notice": "Research leads only. Verify exact parcel, case or permit and current status before publication."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=Path("config/gate-project-watch.json"))
    parser.add_argument("--output", type=Path, default=Path("research-output/gate-project-watch.json"))
    args = parser.parse_args()
    result = scan(Path.cwd(), json.loads(args.profile.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(len(result["coverage"]), "sources,", len(result["matches"]), "matched records")


if __name__ == "__main__":
    main()
