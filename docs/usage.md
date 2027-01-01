# Operator guide

## Installation
No external dependencies. Use a local Python 3.11+ installation. On Linux/macOS:
```sh
git clone https://github.com/ayamil-defense/json-config-drift-audit.git
cd json-config-drift-audit
python3 --version
python3 json_config_drift.py --version
```
Windows PowerShell (Python launcher):
```powershell
git clone https://github.com/ayamil-defense/json-config-drift-audit.git
Set-Location json-config-drift-audit
py -3 --version
py -3 json_config_drift.py --version
```
Use only authorized local JSON files. Run independently of a deployed service; no files are modified.

## Comparing two declarations
```sh
python3 json_config_drift.py examples/baseline.json examples/candidate.json --json
```
Expected counts: added 2, removed 1, type_changed 1; exit 1.
The retry count changes value but not type, so it is intentionally not reported.
`--show-paths` adds escaped JSON Pointer keys and indices to the report.
Never share path-bearing reports without reviewing key names. For automated checks, prefer counts-only JSON.
Exit zero means matching shapes, not identical values or valid policy. Exit two means invalid input.
PowerShell reads the exit code with `$LASTEXITCODE`; POSIX shells use `$?`.

## Limits and verification
Only top-level JSON objects and regular local files. Each input is bounded to 1 MiB, 25,000 nodes, depth 64, and key length 256 code points. Strict UTF-8 and duplicate-key checks; no network, scans or value lookups. Arrays are positional. Changes replacing an entire branch count at the branch boundary. No schema validation or claim of compliance. Use trusted ordinary local paths; concurrent hostile filesystem modification is outside the threat model.

Run `python3 -m unittest -v` (Windows: `py -3 -m unittest -v`). Test synthetic files only and use exit 1 as a meaningful drift gate, not an execution failure.

## Bounded reviews and stable file reads
`--show-paths --path-limit 10` emits at most ten deterministic path rows, with all change counts and the omitted count preserved. Default cap is 1000. Counts-only output remains the default and never emits path rows. Explicit local input paths must not traverse linked or reparse-point components or use parent traversal, network-like or URL-like paths; detected replacement/change fails closed. No new reads outside the selected path's metadata checks and explicit file contents. Not designed to resist a hostile process racing filesystem mutations.

## Assess structural blast radius without paths

`python3 json_config_drift.py baseline.json candidate.json --structure-impact --json` (Windows: `py -3`) adds node counts grouped by change category, with complete before/after totals independent of path display and truncation. An array, object or scalar is one node; keys are not nodes. Missing or replaced branches contribute their entire affected side; these boundaries are disjoint, so nested nodes are not counted twice on one side. Matching shapes produce zeros. Counts remain unchanged and values/keys remain suppressed unless paths have been explicitly requested. Use aggregate results to prioritize manual review, not as severity or compliance verdicts.
