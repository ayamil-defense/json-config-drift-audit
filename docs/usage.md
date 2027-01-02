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
By default, exit zero means matching shapes, not identical values or valid policy; an explicitly selected gate may permit added-only drift. Exit two means invalid input.
PowerShell reads the exit code with `$LASTEXITCODE`; POSIX shells use `$?`.

## Limits and verification
Only top-level JSON objects and regular local files. Each input is bounded to 1 MiB, 25,000 nodes, depth 64, and key length 256 code points. Strict UTF-8, duplicate-key and Unicode scalar checks (escaped unpaired surrogate code units are invalid); no network, scans or value lookups. Arrays are positional. Changes replacing an entire branch count at the branch boundary. No schema validation or claim of compliance. Use trusted ordinary local paths; concurrent hostile filesystem modification is outside the threat model.

Run `python3 -m unittest -v` (Windows: `py -3 -m unittest -v`). Test synthetic files only and use exit 1 as a meaningful drift gate, not an execution failure.

## Bounded reviews and stable file reads
`--show-paths --path-limit 10` emits at most ten deterministic path rows, with all change counts and the omitted count preserved. Default cap is 1000. Counts-only output remains the default and never emits path rows. Explicit local input paths must not traverse linked or reparse-point components or use parent traversal, network-like or URL-like paths; detected replacement/change fails closed. No new reads outside the selected path's metadata checks and explicit file contents. Not designed to resist a hostile process racing filesystem mutations.

## Assess structural blast radius without paths

`python3 json_config_drift.py baseline.json candidate.json --structure-impact --json` (Windows: `py -3`) adds node counts grouped by change category, with complete before/after totals independent of path display and truncation. An array, object or scalar is one node; keys are not nodes. Missing or replaced branches contribute their entire affected side; these boundaries are disjoint, so nested nodes are not counted twice on one side. Matching shapes produce zeros. Counts remain unchanged and values/keys remain suppressed unless paths have been explicitly requested. Use aggregate results to prioritize manual review, not as severity or compliance verdicts.

## Build a path-free shape baseline

1. Use the supplied synthetic example first: `python3 json_config_drift.py examples/baseline.json examples/candidate.json --structure-profile --structure-impact --json`.
2. Review the full primary counts and the optional profile. The example has 9 before nodes and 11 after nodes, both at depth 3. These totals count the root, containers and scalar values as nodes without inspecting their content for drift.
3. Each profile has `total_nodes`, `max_depth` (top-level object = depth zero), `object_members`, `array_items` and `by_type` counts. Object member values and array items are counted once per immediate container, so their totals sum to the number of non-root nodes. The six type counts sum to `total_nodes`. The total-node difference matches the difference between complete affected-subtree node counts when both optional reports are selected.
4. Compare these aggregate results internally. Counts and structure can still be sensitive; share only when appropriate. No profile or gate is emitted if either input is invalid.

## Optional CI review gate

1. Keep the default behavior for strict structure matching. Use `--gate any` only when you also want the explicit gate fields in the output.
2. If your own review policy permits additions and gates removals and type changes, use `python3 json_config_drift.py examples/baseline.json examples/candidate.json --gate removals-or-type-changes --json` (Windows: replace `python3` with `py -3`). This example still exits 1 because it has one removal and one type change.
3. Read the full `counts` object regardless of exit code. An added-only comparison exits 0 with this opt-in gate but may still need review. `gate.triggered_boundaries` is the selected count; the original counts and optional path rows are not filtered.
4. Exit 2 always signals invalid input or usage. The gate cannot establish whether a configuration is safe or compliant; the reviewer must make deployment decisions independently.

The selected gate and profile are additive JSON schema-version-1 fields, independent of `--show-paths`, `--path-limit`, and `--structure-impact`.
