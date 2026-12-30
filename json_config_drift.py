"""Offline comparison of JSON declaration shape; never emits scalar values."""
import argparse
import json
import os
from pathlib import Path
import stat
import sys

VERSION = "0.1.0"
MAX_BYTES = 1024 * 1024
MAX_DEPTH = 64
MAX_NODES = 25000
MAX_KEY = 256


class Invalid(ValueError):
    pass


class Number:
    pass


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate key")
        if len(key) > MAX_KEY:
            raise Invalid("object key too long")
        result[key] = value
    return result


def reject_constant(_):
    raise Invalid("non-standard numeric constant")


def parse(raw):
    if len(raw) > MAX_BYTES:
        raise Invalid("input exceeds byte limit")
    try:
        root = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_int=lambda _: Number(), parse_float=lambda _: Number(),
                          parse_constant=reject_constant)
    except UnicodeDecodeError:
        raise Invalid("expected UTF-8") from None
    except json.JSONDecodeError:
        raise Invalid("malformed JSON") from None
    except RecursionError:
        raise Invalid("nesting exceeds limit") from None
    if not isinstance(root, dict):
        raise Invalid("expected a top-level object")
    nodes = 0
    stack = [(0, root)]
    while stack:
        depth, value = stack.pop()
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise Invalid("node or nesting limit exceeded")
        if isinstance(value, dict):
            stack.extend((depth + 1, child) for child in value.values())
        elif isinstance(value, list):
            stack.extend((depth + 1, child) for child in value)
    return root


def read(path):
    try:
        if not stat.S_ISREG(Path(path).stat().st_mode):
            raise Invalid("expected a regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise Invalid("expected a regular file")
            return parse(fh.read(MAX_BYTES + 1))
    except OSError:
        raise Invalid("could not read input") from None


def kind(value):
    return {dict: "object", list: "array", str: "string", bool: "boolean",
            type(None): "null", Number: "number"}[type(value)]


def pointer(parts):
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


def compare(before, after, counts_only=False):
    counts = {"added": 0, "removed": 0, "type_changed": 0}
    entries = []

    def record(change, path, old, new):
        counts[change] += 1
        if not counts_only:
            entries.append({"change": change, "path": pointer(path),
                            "before": old, "after": new})

    def walk(old, new, path):
        a, b = kind(old), kind(new)
        if a != b:
            record("type_changed", path, a, b)
        elif a == "object":
            for key in sorted(old.keys() | new.keys()):
                next_path = path + (key,)
                if key not in old:
                    record("added", next_path, None, kind(new[key]))
                elif key not in new:
                    record("removed", next_path, kind(old[key]), None)
                else:
                    walk(old[key], new[key], next_path)
        elif a == "array":
            for index in range(max(len(old), len(new))):
                next_path = path + (str(index),)
                if index >= len(old):
                    record("added", next_path, None, kind(new[index]))
                elif index >= len(new):
                    record("removed", next_path, kind(old[index]), None)
                else:
                    walk(old[index], new[index], next_path)

    walk(before, after, ())
    report = {"schema_version": 1, "counts": counts}
    if not counts_only:
        report["changes"] = entries
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    cli.add_argument("--show-paths", action="store_true", help="include keys; only for non-sensitive key names")
    cli.add_argument("--json", action="store_true", help="emit a machine-readable report")
    cli.add_argument("baseline")
    cli.add_argument("candidate")
    args = cli.parse_args(argv)
    docs = []
    for label, path in (("baseline", args.baseline), ("candidate", args.candidate)):
        try:
            docs.append(read(path))
        except Invalid as error:
            print(f"Invalid {label}: {error}", file=sys.stderr)
            return 2
    report = compare(*docs, counts_only=not args.show_paths)
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print(", ".join(f"{name}={count}" for name, count in report["counts"].items()))
        for row in report.get("changes", ()):
            print(f'{row["change"]}: {json.dumps(row["path"], ensure_ascii=True)}'
                  f' ({row["before"] or "-"} -> {row["after"] or "-"})')
    return int(any(report["counts"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
