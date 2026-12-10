# County research datasets v1

The daily **BBA County Agents and Pin QC** workflow now adds two shared public-source adapters to its county-isolated research:

- Jacksonville's public **active zoning/land-use list**, linked from the city's Current Planning page. The adapter uses the same read-only POSTs as that public site's frontend. It checks both the city active-status definitions and a reviewed status allowlist, keeps exact tracking/application/ordinance references, address, hearing events and selected project documents. Historic-preservation records, unknown statuses and inactive/withdrawn applications are excluded. Building/site-work permits in JAXEPICS remain a separate coverage gap; this is not a replacement for them.
- SJRWMD's public ERP GIS for all seven NEFL counties, querying applications received **or edited** since January 1 of the prior calendar year. All object IDs are enumerated and fetched in bounded batches. Exact permit plus sequence IDs remain distinct; identical multipart features collapse, conflicting facts are held. Terminal, expired, administratively closed or never-issued snapshots are held. Untouched older records, municipal building systems and western Baker coverage remain gaps.

## What is delivered

Each existing `county-agent-set-FL-*` artifact additionally contains:

- `FL-*.supplement.json`: adapter receipts, research records and withheld reasons.
- `FL-*.county-feed-v1.json`: a versioned, county-isolated **research** contract combining the current configured intake and supplements. Its audience is `bba-county-research-v1`, with `coverageComplete:false` and `mapPublicationAllowed:false`.

These are retained research artifacts, not a stable production delivery endpoint. The app does not read these datasets. No change to `projects.json`, `feeds/beta.json`, `feeds/beta-v2.json`, app remote URLs, pins or coordinates follows. A future stable county delivery service still needs acceptance, identity/location/status review and client integration after the app freeze.

Records have no coordinates or physical-work date claims. Hearings, application receipt and permit decisions are application events only. No public contact lists, applicant/owner identity fields, alert subscribers or ownership-affidavit links are copied into county datasets. Public project-site addresses and bounded source links remain research references. A fresh retrieval is not a fresh agency update: ERP source timestamps/age are explicit. The inspected hosted ERP layer was last updated August 31, 2026 and is **stale**, so its records cannot establish a current active project or new map pin.

The original county adapter exit status is preserved. Baker's blocked county site remains a visible failed job/coverage gap even when an ERP supplement succeeds. Supplemental failures also fail visibly; they are never disguised as an empty successful search. Successful supplements/artifacts are retained for review when another source fails. No security challenges, login restrictions or 403 blocks are bypassed.

## Coverage audit (December 10, 2026)

| County | Existing daily structured research | Added research | Still missing for paid-launch confidence |
|---|---|---|---|
| St Johns | Eight development/application types | Recent/edited ERP snapshot | Full building permit scope and municipalities; exact phase/status/date review |
| Flagler | Palm Coast planning/capital; county development GIS | Recent/edited ERP snapshot | Complete building and smaller municipal portals |
| Clay | Zoning ordinance and bonded road GIS | Recent/edited ERP snapshot | Pending portal/building/municipal systems; ordinances are not all pending cases |
| Duval | Capital project point GIS | Active zoning/land-use list plus ERP snapshot | JAXEPICS building/civil/sitework collector blocked; Beaches/Baldwin systems |
| Baker | Department/indexed leads, county site blocked | ERP snapshot | County current permit/planning access, municipalities and full district scope |
| Nassau | Department/indexed leads | ERP snapshot | Local Accela/building/planning and municipal adapters |
| Putnam | Department/indexed leads | ERP snapshot | Local building/planning and municipal adapters |

Only St Johns/Flagler/Clay currently flow through the app's remote beta feed contracts. Duval/Baker/Nassau/Putnam in the frozen app are bundled supplements, not daily remote county delivery. County agents' green status is not a county completeness claim. This implementation closes a concrete Duval planning-input gap and adds regional permit discovery, but does not finish all Phase 2 launch blockers.

## Checks

`python -m unittest discover -s scripts -p 'test_*.py'`

`python scripts/bba_county_datasets.py --county FL-12031`

The standalone command is a bounded supplement check; the daily county runner additionally writes the combined v1 artifact and supplies records to existing identity/timing follow-up queues. No public/paid AI API is used by these adapters.
