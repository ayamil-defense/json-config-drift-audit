import contextlib
import io
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import json
import subprocess
import sys
from json_config_drift import Invalid, parse, compare, main, read


def report(a, b, **kw):
    return compare(parse(a), parse(b), **kw)


class DriftTest(unittest.TestCase):
    def test_unicode_rejects_escaped_lone_surrogates_in_keys_and_values(self):
        for raw in (br'{"\ud800":1}', br'{"\udfff":1}', br'{"x":"\ud800"}',
                    br'{"x":[{"y":"\udc00"}]}', br'{"x":"\ud800x"}',
                    br'{"x":"\udc00\ud800"}'):
            with self.subTest(raw=raw), self.assertRaisesRegex(Invalid, "invalid Unicode scalar"):
                parse(raw)

    def test_valid_supplementary_unicode_and_escaped_equivalence(self):
        actual = '{"😀":"𐐷"}'.encode("utf-8")
        escaped = br'{"\ud83d\ude00":"\ud801\udc37"}'
        self.assertEqual(parse(actual), parse(escaped))
        self.assertFalse(any(report(actual, escaped)["counts"].values()))
        duplicate = '{"😀":1,"\\ud83d\\ude00":2}'.encode("utf-8")
        with self.assertRaisesRegex(Invalid, "duplicate key"):
            parse(duplicate)

    def test_structure_profile_inventory_and_impact_conservation(self):
        a = b'{"a":[1,{"x":null},true],"b":"FIXTURE_VALUE","c":{}}'
        b = b'{"a":[false],"b":{"z":[]}}'
        r = report(a, b, include_profile=True, counts_only=True, structure_impact=True)
        self.assertEqual(r["structure_profile"], {
            "before": {"total_nodes":8, "max_depth":3, "object_members":4, "array_items":3,
                       "by_type":{"object":3,"array":1,"string":1,"number":1,"boolean":1,"null":1}},
            "after": {"total_nodes":5, "max_depth":2, "object_members":3, "array_items":1,
                      "by_type":{"object":2,"array":2,"string":0,"number":0,"boolean":1,"null":0}},
        })
        for profile in r["structure_profile"].values():
            self.assertEqual(profile["total_nodes"], sum(profile["by_type"].values()))
            self.assertEqual(profile["total_nodes"] - 1, profile["object_members"] + profile["array_items"])
        delta = r["structure_profile"]["after"]["total_nodes"] - r["structure_profile"]["before"]["total_nodes"]
        self.assertEqual(delta, r["structure_impact"]["after_nodes"] - r["structure_impact"]["before_nodes"])
        self.assertNotIn("FIXTURE_VALUE", str(r))
        self.assertNotIn("structure_profile", report(a, b))

    def test_structure_profile_empty_root_and_path_cap_independence(self):
        a = b'{}'
        b = b'{"FIXTURE_KEY":[0,1],"OTHER_FIXTURE":null}'
        r = report(a, b, include_profile=True, path_limit=1)
        self.assertEqual(r["omitted_changes"], 1)
        self.assertEqual(r["structure_profile"]["before"], {
            "total_nodes":1, "max_depth":0, "object_members":0, "array_items":0,
            "by_type": {"object":1,"array":0,"string":0,"number":0,"boolean":0,"null":0}})
        self.assertEqual(r["structure_profile"],
                         report(a, b, include_profile=True, counts_only=True)["structure_profile"])

    def test_gate_added_only_does_not_hide_drift(self):
        a,b = b'{"record":{}}', b'{"record":{"field":"FIXTURE"}}'
        r = report(a,b,counts_only=True,gate="removals-or-type-changes")
        self.assertEqual(r["counts"]["added"],1)
        self.assertEqual(r["gate"],{"mode":"removals-or-type-changes","triggered":False,"triggered_boundaries":0})
        self.assertEqual(report(a,b,gate="any")["gate"]["triggered_boundaries"],1)
        self.assertNotIn("gate", report(a,b))
        with self.assertRaises(ValueError):
            report(a,b,gate="unknown")

    def test_gate_removal_type_and_positional_array_still_trigger(self):
        r = report(b'{"a":[1,true],"x":{}}',b'{"a":[false],"z":null}',
                   gate="removals-or-type-changes",path_limit=1)
        self.assertEqual(r["counts"],{"added":1,"removed":2,"type_changed":1})
        self.assertEqual(r["gate"]["triggered_boundaries"],3)
        self.assertTrue(r["gate"]["triggered"])
        self.assertEqual(r["omitted_changes"],3)
        self.assertFalse(report(b'{"a":1}',b'{"a":2}',gate="removals-or-type-changes")["gate"]["triggered"])

    def test_cli_gate_and_profile_subprocess_exit_and_privacy(self):
        script = Path(__file__).resolve().with_name("json_config_drift.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            left,right = root/"left.json",root/"right.json"
            left.write_bytes(b'{}')
            right.write_bytes(b'{"FIXTURE_KEY":"FIXTURE_VALUE"}')
            def run(*flags):
                return subprocess.run([sys.executable,str(script),str(left),str(right),*flags],
                                      capture_output=True,text=True,check=False)
            standard = run("--json")
            self.assertEqual(standard.returncode,1,standard.stderr)
            self.assertNotIn("gate",json.loads(standard.stdout))
            gated = run("--gate","removals-or-type-changes","--structure-profile","--structure-impact","--json")
            self.assertEqual(gated.returncode,0,gated.stderr)
            r=json.loads(gated.stdout)
            self.assertEqual(r["counts"]["added"],1)
            self.assertFalse(r["gate"]["triggered"])
            self.assertEqual(r["structure_profile"]["after"]["by_type"]["string"],1)
            self.assertNotIn("FIXTURE",gated.stdout)
            text = run("--gate","removals-or-type-changes","--structure-profile")
            self.assertEqual(text.returncode,0,text.stderr)
            self.assertIn("triggered=false",text.stdout)
            self.assertIn("structure_profile_after_total_nodes=2",text.stdout)
            self.assertNotIn("FIXTURE",text.stdout)
            left.write_bytes(b'{"x":true}')
            removed = run("--gate","removals-or-type-changes","--json")
            self.assertEqual(removed.returncode,1,removed.stderr)
            self.assertTrue(json.loads(removed.stdout)["gate"]["triggered"])
            right.write_bytes(br'{"key":"\ud800"}')
            invalid = run("--gate","removals-or-type-changes","--json","--structure-profile")
            self.assertEqual(invalid.returncode,2)
            self.assertEqual(invalid.stdout,"")
            self.assertEqual(invalid.stderr,"Invalid candidate: invalid Unicode scalar\n")

    def test_gate_usage_invalid_does_not_read_or_echo_arguments(self):
        out,err = io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err),patch("json_config_drift.read") as reader:
            with self.assertRaises(SystemExit) as ex:
                main(["--gate","FIXTURE_CANARY","left","right"])
        self.assertEqual(ex.exception.code,2)
        reader.assert_not_called()
        self.assertEqual(out.getvalue(),"")
        self.assertNotIn("CANARY",err.getvalue())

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
