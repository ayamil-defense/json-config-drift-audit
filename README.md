# JSON Config Drift Audit

Offline, dependency-free structural audit for two authorized local UTF-8 JSON configuration files. Python 3.11+. Version 0.3.0.

## Quick start

```sh
python3 json_config_drift.py baseline.json candidate.json --json
python3 json_config_drift.py baseline.json candidate.json --show-paths
python3 -m unittest -v
```

Windows PowerShell: use `py -3` in place of `python3`. Inspect path-bearing reports before sharing: object key names can contain private information. Counts only is the default. `--show-paths` is now capped at 1000 path rows by default. Use `--path-limit N` (1–25000) only with `--show-paths`; the complete counts and exit code are unchanged, and a truncated report includes the number omitted. Scalar values and raw parser errors are never emitted. Do not pass secrets or confidential names as file arguments.

## Semantics

| Exit | Result |
| --- | --- |
| 0 | Same structure and JSON types |
| 1 | Added, removed, or type-changed path |
| 2 | Invalid input or CLI usage |

Object keys are sorted deterministically; arrays compare by index, not identity, so insertions may shift comparisons. JSON numbers share one type. Missing keys differ from nulls. A missing or type-replaced subtree produces one record at its boundary; descendants are not double-counted. Paths use JSON Pointer escaping. JSON output has schema version 1. No scans, network, value comparison, policy compliance or schema validation.

Duplicate keys (including escaped equivalents), malformed UTF-8, nonstandard numeric constants and non-object top levels are rejected. Per input: 1 MiB, 25,000 nodes, depth 64; keys max 256 Unicode code points. Explicit ordinary local files only: refuses URL/UNC-like inputs, symbolic links and reparse-point path components, parent path components, special files and detected file replacement/change during reading. This is not an atomic filesystem security boundary. Intended for ordinary, trusted local paths. The tool does not establish a security boundary against hostile concurrent filesystem changes.

## Aggregate subtree impact

Use `--structure-impact` with either text or JSON output to quantify the number of nodes in disjoint affected subtrees, without revealing any key names or scalar values:

```sh
python3 json_config_drift.py examples/baseline.json examples/candidate.json --structure-impact --json
```

The optional `structure_impact` section reports before/after node totals by added, removed and type-changed boundary, plus overall totals. Every object, array and scalar (including null) is one node. Newly added or removed branch descendants count here while retaining the original one-boundary drift count; a type replacement counts each side independently. Array comparisons remain positional. Counts-only privacy, path caps, schema version 1 and exit status are unchanged. Aggregate node totals do not establish policy compliance or consequence severity.

## Start with the synthetic examples

```sh
python3 json_config_drift.py examples/baseline.json examples/candidate.json --json
```

Expected: 2 added paths, 1 removed path, 1 type change (exit 1). For installation, Windows commands, output interpretation and operational limits, read the [operator guide](docs/usage.md).

### Scope
This is a local defensive configuration-review utility, not a vulnerability scanner, credential reader, or compliance certification tool.

Maintained by [Ayamil Defense](https://ayamilcoders.com/ayamil-defense), the defensive engineering initiative of Ayamil Coders.
