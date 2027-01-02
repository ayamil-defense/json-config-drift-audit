"""Offline comparison of JSON declaration shape; never emits scalar values."""
import argparse
import json
import os
from pathlib import Path
import stat
import sys

VERSION = "0.4.0"
MAX_BYTES = 1024 * 1024
MAX_DEPTH = 64
MAX_NODES = 25000
MAX_KEY = 256
NODE_KINDS = ("object", "array", "string", "number", "boolean", "null")
GATES = ("any", "removals-or-type-changes")


class Invalid(ValueError):
    pass


class Number:
    pass


def validate_unicode(value):
    """Reject escaped lone UTF-16 surrogate code units, not supplementary characters."""
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise Invalid("invalid Unicode scalar")


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate key")
        if len(key) > MAX_KEY:
            raise Invalid("object key too long")
        validate_unicode(key)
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
        elif isinstance(value, str):
            validate_unicode(value)
    return root


def _regular(info):
    return stat.S_ISREG(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _signature(info):
    # Windows path/handle metadata can differ in st_ctime; use stable size/mtime.
    basic = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    return basic if os.name == "nt" else (*basic, info.st_ctime_ns)


def read(path):
    raw = os.fspath(path)
    if raw.startswith(("//", "\\")) or "://" in raw:
        raise Invalid("expected a local file")
    target = Path(path)
    if os.name == "nt" and target.drive and not target.is_absolute():
        raise Invalid("expected a local file")
    target = target.absolute()
    if ".." in target.parts:
        raise Invalid("parent path components are not supported")
    fd = None
    try:
        # Do not follow symlinks or Windows reparse points in the selected path.
        for entry in reversed([target, *target.parents]):
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise Invalid("linked path is not supported")
        before = target.lstat()
        if not _regular(before):
            raise Invalid("expected a regular file")
        if before.st_size > MAX_BYTES:
            raise Invalid("input exceeds byte limit")
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0)
                     | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            fd = None
            opened = os.fstat(fh.fileno())
            if not _regular(opened) or _signature(before) != _signature(opened):
                raise Invalid("input changed before reading")
            data = fh.read(MAX_BYTES + 1)
            after = os.fstat(fh.fileno())
        final = target.lstat()
        if not _regular(final) or _signature(opened) != _signature(after) or _signature(after) != _signature(final) or len(data) != opened.st_size:
            raise Invalid("input changed while reading")
        return parse(data)
    except (OSError, ValueError) as ex:
        if isinstance(ex, Invalid):
            raise
        raise Invalid("could not read input") from None
    finally:
        if fd is not None:
            os.close(fd)


def kind(value):
    return {dict: "object", list: "array", str: "string", bool: "boolean",
            type(None): "null", Number: "number"}[type(value)]


def pointer(parts):
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


def node_count(value):
    """Count nodes in a validated subtree without accessing scalar content."""
    pending = [value]
    count = 0
    while pending:
        item = pending.pop()
        count += 1
        if isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return count


def structure_profile(root):
    """Inventory shape only: node types and container sizes, not values or names."""
    by_type = dict.fromkeys(NODE_KINDS, 0)
    depth_max = object_members = array_items = 0
    stack = [(0, root)]
    while stack:
        depth, node = stack.pop()
        depth_max = max(depth_max, depth)
        node_kind = kind(node)
        by_type[node_kind] += 1
        if node_kind == "object":
            object_members += len(node)
            stack.extend((depth + 1, child) for child in node.values())
        elif node_kind == "array":
            array_items += len(node)
            stack.extend((depth + 1, child) for child in node)
    return {
        "total_nodes": sum(by_type.values()),
        "max_depth": depth_max,
        "object_members": object_members,
        "array_items": array_items,
        "by_type": by_type,
    }


def gate_decision(counts, mode):
    """Evaluate a stated structural-drift policy, never a safety judgement."""
    if mode not in GATES:
        raise ValueError("invalid comparison gate")
    selected = ("added", "removed", "type_changed") if mode == "any" else ("removed", "type_changed")
    count = sum(counts[change] for change in selected)
    return {"mode": mode, "triggered": count > 0, "triggered_boundaries": count}


def compare(before, after, counts_only=False, path_limit=1000, structure_impact=False,
            include_profile=False, gate=None):
    if type(path_limit) is not int or not 1 <= path_limit <= MAX_NODES:
        raise ValueError("invalid path limit")
    if gate is not None and gate not in GATES:
        raise ValueError("invalid comparison gate")
    counts = {"added": 0, "removed": 0, "type_changed": 0}
    entries = []
    impact = {change: {"before_nodes": 0, "after_nodes": 0} for change in counts}

    def record(change, path, old, new, *, old_present=True, new_present=True):
        counts[change] += 1
        if structure_impact:
            if old_present:
                impact[change]["before_nodes"] += node_count(old)
            if new_present:
                impact[change]["after_nodes"] += node_count(new)
        if not counts_only and len(entries) < path_limit:
            entries.append({"change": change, "path": pointer(path),
                            "before": kind(old) if old_present else None,
                            "after": kind(new) if new_present else None})

    def walk(old, new, path):
        a, b = kind(old), kind(new)
        if a != b:
            record("type_changed", path, old, new)
        elif a == "object":
            for key in sorted(old.keys() | new.keys()):
                next_path = path + (key,)
                if key not in old:
                    record("added", next_path, None, new[key], old_present=False)
                elif key not in new:
                    record("removed", next_path, old[key], None, new_present=False)
                else:
                    walk(old[key], new[key], next_path)
        elif a == "array":
            for index in range(max(len(old), len(new))):
                next_path = path + (str(index),)
                if index >= len(old):
                    record("added", next_path, None, new[index], old_present=False)
                elif index >= len(new):
                    record("removed", next_path, old[index], None, new_present=False)
                else:
                    walk(old[index], new[index], next_path)

    walk(before, after, ())
    report = {"schema_version": 1, "counts": counts}
    if structure_impact:
        # Changed boundaries are disjoint; affected descendants are not double-counted.
        report["structure_impact"] = {
            "by_change": impact,
            "before_nodes": sum(row["before_nodes"] for row in impact.values()),
            "after_nodes": sum(row["after_nodes"] for row in impact.values()),
        }
    if include_profile:
        report["structure_profile"] = {
            "before": structure_profile(before),
            "after": structure_profile(after),
        }
    if gate is not None:
        report["gate"] = gate_decision(counts, gate)
    if not counts_only:
        report["changes"] = entries
        omitted = sum(counts.values()) - len(entries)
        if omitted:
            report["omitted_changes"] = omitted
    return report


def main(argv=None):
    class QuietParser(argparse.ArgumentParser):
        def error(self, message):
            self.exit(2, "error: invalid arguments; use --help\n")
    cli = QuietParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--version", action="version", version=VERSION)
    cli.add_argument("--show-paths", action="store_true", help="include keys; only for non-sensitive key names")
    cli.add_argument("--path-limit", type=int, help="max path rows (1–25000), default 1000 with --show-paths")
    cli.add_argument("--json", action="store_true", help="emit a machine-readable report")
    cli.add_argument("--structure-impact", action="store_true",
                     help="report aggregate node counts within affected subtrees; no names or values")
    cli.add_argument("--structure-profile", action="store_true",
                     help="inventory aggregate shape, node types and container size before and after")
    cli.add_argument("--gate", choices=GATES,
                     help="exit 1 on any drift (default), or only removal/type change; report all drift")
    cli.add_argument("baseline")
    cli.add_argument("candidate")
    args = cli.parse_args(argv)
    if args.path_limit is not None and (not 1 <= args.path_limit <= MAX_NODES or not args.show_paths):
        print("error: invalid path limit", file=sys.stderr)
        return 2
    docs = []
    for label, path in (("baseline", args.baseline), ("candidate", args.candidate)):
        try:
            docs.append(read(path))
        except Invalid as error:
            print(f"Invalid {label}: {error}", file=sys.stderr)
            return 2
    report = compare(*docs, counts_only=not args.show_paths,
                     path_limit=args.path_limit if args.path_limit is not None else 1000,
                     structure_impact=args.structure_impact,
                     include_profile=args.structure_profile, gate=args.gate)
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print(", ".join(f"{name}={count}" for name, count in report["counts"].items()))
        for row in report.get("changes", ()):
            print(f'{row["change"]}: {json.dumps(row["path"], ensure_ascii=True)}'
                  f' ({row["before"] or "-"} -> {row["after"] or "-"})')
        if report.get("omitted_changes"):
            print(f'Additional changes omitted: {report["omitted_changes"]}')
        if "structure_impact" in report:
            impact = report["structure_impact"]
            for change, row in impact["by_change"].items():
                print(f"structure_impact_{change}_before_nodes={row['before_nodes']}, "
                      f"after_nodes={row['after_nodes']}")
            print(f"structure_impact_before_nodes={impact['before_nodes']}, "
                  f"after_nodes={impact['after_nodes']}")
        if "structure_profile" in report:
            for side, profile in report["structure_profile"].items():
                for field in ("total_nodes", "max_depth", "object_members", "array_items"):
                    print(f"structure_profile_{side}_{field}={profile[field]}")
                for node_type, count in profile["by_type"].items():
                    print(f"structure_profile_{side}_{node_type}={count}")
        if "gate" in report:
            gate = report["gate"]
            print(f"gate_mode={gate['mode']}, triggered={str(gate['triggered']).lower()}, "
                  f"triggered_boundaries={gate['triggered_boundaries']}")
    return int(report["gate"]["triggered"] if "gate" in report else any(report["counts"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
