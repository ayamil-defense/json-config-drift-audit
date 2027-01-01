import contextlib
import io
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from json_config_drift import Invalid, parse, compare, main, read


def report(a, b, **kw):
    return compare(parse(a), parse(b), **kw)


class DriftTest(unittest.TestCase):
    def test_scalar_values_and_key_order_ignored(self):
        self.assertFalse(any(report(b'{"b":"x","a":1}', b'{"a":2.0,"b":"y"}')["counts"].values()))

    def test_positional_array_and_type_changes(self):
        r = report(b'{"a":[12,null,true]}', b'{"a":[false,43]}')
        self.assertEqual(r["counts"], {"added": 0, "removed": 1, "type_changed": 2})
        self.assertEqual([x["path"] for x in r["changes"]], ["/a/0", "/a/1", "/a/2"])
        self.assertEqual(r["changes"][0]["after"], "boolean")

    def test_pointer_escape(self):
        self.assertEqual(report(b'{}', b'{"~x/y":{"anon":1}}')["changes"][0]["path"], "/~0x~1y")

    def test_default_counts_only_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch("json_config_drift.read", side_effect=[parse(b'{}'), parse(b'{"KEY_CANARY":"VALUE_CANARY"}')]):
            self.assertEqual(main(["--json", "left", "right"]), 1)
        self.assertNotIn("CANARY", out.getvalue())

    def test_show_paths_cli_never_exposes_values(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch("json_config_drift.read", side_effect=[parse(b'{}'), parse(b'{"KEY_CANARY":"VALUE_CANARY"}')]):
            self.assertEqual(main(["--show-paths", "left", "right"]), 1)
        self.assertIn("KEY_CANARY", out.getvalue())
        self.assertNotIn("VALUE_CANARY", out.getvalue())

    def test_structure_impact_disjoint_boundaries_and_null(self):
        before = b'{"same":{"value":"PRIVATE"},"gone":{"nested":[1,null]},"replace":[0,{}],"null":null}'
        after = b'{"same":{"value":"NEW_PRIVATE"},"added":[1,{"nested":true}],"replace":{"x":0}}'
        result = report(before, after, counts_only=True, structure_impact=True)
        self.assertEqual(result["counts"], {"added":1,"removed":2,"type_changed":1})
        self.assertEqual(result["structure_impact"], {
            "by_change":{"added":{"before_nodes":0,"after_nodes":4},
                         "removed":{"before_nodes":5,"after_nodes":0},
                         "type_changed":{"before_nodes":3,"after_nodes":2}},
            "before_nodes":8,"after_nodes":6})
        self.assertNotIn("PRIVATE", str(result))
        self.assertNotIn("gone", str(result))
        self.assertNotIn("structure_impact", report(before, after))

    def test_structure_impact_independent_of_row_cap(self):
        result = report(b'{}', b'{"a":[1,2],"b":null}', path_limit=1,
                        structure_impact=True)
        self.assertEqual(result["omitted_changes"], 1)
        self.assertEqual(result["structure_impact"]["after_nodes"], 4)
        self.assertEqual(result["structure_impact"]["before_nodes"], 0)

    def test_structure_impact_cli_and_matching_exit(self):
        for flags in (["--json"], []):
            for a, b, code in ((b'{}', b'{"SECRET_KEY":["SECRET_VALUE"]}',1),
                                (b'{"a":1}', b'{"a":2}',0)):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), patch("json_config_drift.read",
                        side_effect=[parse(a), parse(b)]):
                    self.assertEqual(main(["--structure-impact",*flags,"left","right"]),code)
                self.assertIn("structure_impact",out.getvalue())
                self.assertNotIn("SECRET",out.getvalue())

    def test_strict_inputs(self):
        for raw in [b'{"x":1,"x":2}', br'{"a":1,"\u0061":2}', b'{"x":NaN}', b'{"x":Infinity}', b'["x"]', b'{"x":1} {}', b'{"x":"\xff"}', b'{"x": }']:
            with self.subTest(raw=raw), self.assertRaises(Invalid):
                parse(raw)

    def test_input_limits(self):
        for raw in [b' '*1048577, b'{"x":'+b'['*100+b'0'+b']'*100+b'}', b'{"'+b'a'*257+b'":0}', b'{"x":['+b'0,'*25000+b'0]}']:
            with self.subTest(length=len(raw)), self.assertRaises(Invalid):
                parse(raw)

    def test_path_limit_keeps_complete_counts_and_omissions(self):
        r = report(b'{}', b'{"c":1,"b":2,"a":3}', path_limit=1)
        self.assertEqual(r["counts"]["added"], 3)
        self.assertEqual(r["changes"][0]["path"], "/a")
        self.assertEqual(r["omitted_changes"], 2)
        self.assertNotIn("omitted_changes", report(b'{}', b'{"a":1}', counts_only=True, path_limit=1))
        with self.assertRaises(ValueError):
            report(b'{}', b'{}', path_limit=0)

    def test_local_regular_read_and_parent_path_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "data.json"
            target.write_bytes(b'{"value":1}')
            self.assertIsInstance(read(target), dict)
            with self.assertRaises(Invalid):
                read(root / ".." / root.name / "data.json")
            with self.assertRaises(Invalid):
                read(root)
            for path in ("//server.invalid/file", "https://example.invalid/file"):
                with self.assertRaisesRegex(Invalid, "expected a local file"):
                    read(path)

    def test_linked_path_refused_where_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "target.json"
            target.write_bytes(b'{}')
            linked = root / "link.json"
            folder = root / "linked-folder"
            try:
                linked.symlink_to(target)
                folder.symlink_to(root, target_is_directory=True)
            except OSError:
                self.skipTest("symlink privileges unavailable")
            for path in (linked, folder / "target.json"):
                with self.assertRaisesRegex(Invalid, "linked path"):
                    read(path)

    def test_path_limit_cli_text_and_json(self):
        for flags in (["--show-paths", "--path-limit", "1"],
                      ["--show-paths", "--path-limit", "1", "--json"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), patch("json_config_drift.read",
                side_effect=[parse(b'{}'), parse(b'{"a":1,"b":2}')]):
                self.assertEqual(main([*flags, "left", "right"]), 1)
            self.assertIn("omitted", out.getvalue())

    def test_path_limit_invalid_no_data_read(self):
        for flags in (["--path-limit", "0"], ["--path-limit", "2"], ["--path-limit", "1000"], ["--path-limit", "25001"]):
            with contextlib.redirect_stderr(io.StringIO()), patch("json_config_drift.read") as reader:
                self.assertEqual(main([*flags, "left", "right"]), 2)
                reader.assert_not_called()

    def test_invalid_cli_diagnostic_does_not_emit_path(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(main(["NONEXISTENT_CANARY_FILE", "right"]), 2)
        self.assertEqual(out.getvalue(), "Invalid baseline: could not read input\n")


if __name__ == "__main__":
    unittest.main()
