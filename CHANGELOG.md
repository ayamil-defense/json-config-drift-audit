# Changelog

## 0.4.0 · 2027-01-02
- Reject escaped unpaired Unicode surrogate code units in object keys and string values; preserve valid supplementary characters and count-only output.
- Add optional whole-document structural inventory with before/after node type and container counts and maximum depth.
- Add an explicit removals/type-changes gate while preserving complete drift counts, default exit semantics and schema version 1; invalid inputs never produce partial reports.
- Add eight synthetic regression tests for Unicode, report conservation, privacy and CLI gate behavior.
- Pin CI action references and run syntax/version verification.

## 0.3.0 · 2027-01-01
- Add opt-in aggregate subtree node impact by change category, independent of path reporting; preserve shape-only privacy, original boundary counts and gate exit codes.

## 0.2.0 · 2026-12-31
- Refuse URL/network-like, linked/reparse-point, parent-traversal and special-file paths; verify input identity and stable metadata across the bounded read.
- Bound requested path rows with a configurable limit; preserve full counts, exit codes and default privacy. Sanitize invalid argument diagnostics. Add synthetic tests.

## 0.1.0
- Offline UTF-8 JSON structural drift and type comparison.
- Duplicate/nonstandard input rejection and bounded resource use.
- Counts-only default, opt-in JSON Pointer paths, stable JSON output and gate exit codes.
- Synthetic examples and cross-platform regression workflow.
