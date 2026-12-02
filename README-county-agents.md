# County agent sets, regional transportation and pin QC

One BBA engine, seven county-isolated configurations, queues, state caches and
artifacts. `config/county-agents/nefl.json` clones the St. Johns research topics
and six roles for Baker, Clay, Duval, Flagler, Nassau, Putnam and St. Johns.
BBA's correlation/evidence rules remain shared so a correction benefits every
county. Cloning the workflow does not make public records proprietary.

## Run and inspect

GitHub Actions → **BBA County Agents and Pin QC** → Run workflow. It also runs daily
at14:35UTC. Tests gate seven county jobs, regional transportation and pin QC.
Each job is independent; a blocked source does not cancel other counties.
Public-source intake needs no API secret and makes no paid AI calls. Existing
optional AI/timing workflows and their explicit budget controls are unchanged.

Download `county-agent-set-FL-*`, `regional-transport-review` and
`pin-quality-review`. The county `.agents.json` reports roles, adapter coverage,
counts and exact-identity follow-up tasks; `.review.json` retains official fields,
source context, links and indexed leads. State caches retain historical records
and fair rotating details. This new workflow writes no app feeds and publishes no
pins automatically. Existing tested publishers remain the acceptance gates.

## Actual coverage, not assumed coverage

| County | Structured intake reused | Outstanding |
|---|---|---|
| St. Johns | Seven application types, rotating detail/history intake | Other permit types and municipal systems; selected commercial pilot remains its existing separate workflow |
| Flagler | Palm Coast planning/capital and Flagler development GIS | Other municipal systems and complete building permits |
| Clay | County zoning and bonded-road GIS | Full pending/permit system and municipal systems |
| Duval | Jacksonville capital point GIS | Building/zoning and Beaches/Baldwin systems |
| Baker | Department pages and indexed public leads | Structured permit/planning adapter; county website can return403 |
| Nassau | Department pages and indexed public leads | New Accela permit/planning adapter and municipal systems |
| Putnam | Department pages and indexed public leads | Structured applications and municipal systems |

All county sets run the same discovery roles and create identity/location/timing
review tasks. They do **not** claim that St. Johns-specific permit HTML parsers can
read another county's software. `needs_structured_adapter` is visible even when a
lead-only run succeeds. A source failure remains visible; a successful job is not
complete county coverage. Private/logged-in community groups are not scraped.
Public community/news/developer leads cannot establish a location or work date
alone. Fiscal/hearing/approval/plan-horizon years are not construction dates.

## Cross-county transportation

`bba_regional_transport.py --refresh` reuses official NFLRoads all-county active/
future lists and CFLRoads US1 lists, plus the current JTA/rail adapter and FDOT's
First Coast Expressway corridor page. Seven county scopes are indexed, including
related corridor context for a single-county user. Full FIN segment identifiers
are preserved; six-digit parent IDs, name similarity or corridor membership never
join work dates. Multiple-source identity conflicts are held. County membership
comes from agency county fields; a place name in a title is insufficient.

The FCE corridor's three-county scope is distinct from each construction segment.
JTA's Jacksonville terminal remains a Duval project; the related proposed regional
rail corridor is separate context, not terminal construction in St. Johns.

Proposed user notice retained in each regional record:

> This project may extend beyond this county. Its starting and ending points,
> phases and schedules can differ by segment; review the full project limits
> and sources.

Full related record IDs and source links are retained in `countyIndex`; a future
county-limited delivery API must include relevant corridor context. **This notice
is not yet wired into the iOS app.** No subscription selection changes here.
No guessed endpoints, lines, polygons or pins. Not all districts, ports, airports,
rail operators, federal approvals or historical projects are integrated yet.

## Pin QC: what is actually checked

`bba_pin_qc.py --online --budget 50` checks all current beta-v2 pin identities, app
record fields, safe source URLs, finite coordinates, estimated-location evidence
and current official Census county polygons. It reports stale/missing evidence,
physical-work status/date gaps and date claims needing source passages. It rotates
50 oldest-checked source links per daily run, preserving results in a state cache.
Reachable does not mean correct: redirects, login/access pages and machine JSON
links are separate review outcomes, and each pin has explicit required checks.

On pull requests, QC compares candidate beta-v2 with the PR base. Deleted pins,
changed coordinates/counties, duplicate identities and malformed records fail.
County-polygon conflicts also fail; the audit never silently moves or removes a
protected pin. Online failures are reported without presenting an unchecked
boundary as verified. Individual link failures and factual gaps become review
queue entries. `liveAuditComplete` remains false until all links in that run have
been checked successfully, all boundaries checked and there are no hard failures.

GitHub cannot independently inspect a construction site or prove native iOS
search, clustering, tapping or sharing works. Those still require the protected
full Xcode build, resource checks and device tests. The separate bundled Duval
supplement is not present in beta-v2 and is not automatically audited by the
scheduled default; pass its app-shaped project array via `--feed` for a separate
audit. No claims of full production/mobile verification follow from a green job.

## Verification feedback and publication

County follow-up queues and QC tasks are review artifacts keyed to exact record
IDs. They can be fed into the existing bounded timing/evidence acceptance process;
they do not bypass its authority, phase, freshness or conflict rules. Automated
consumption of new-county queues by the existing three-county publisher is deferred
until each adapter and versioned county feed contract is validated. The daily
three-county remote feed and production `projects.json` remain unchanged.

Commands from repository root:

```sh
python -m unittest discover -s scripts -p 'test_*.py'
python scripts/bba_county_agents.py --county FL-12089
python scripts/bba_regional_transport.py --refresh
python scripts/bba_pin_qc.py --online --budget 50
```
