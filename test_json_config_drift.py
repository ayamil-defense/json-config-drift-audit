import contextlib
import io
import unittest
from unittest.mock import patch
from json_config_drift import Invalid, parse, compare, main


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

    def test_strict_inputs(self):
        for raw in [b'{"x":1,"x":2}', br'{"a":1,"\u0061":2}', b'{"x":NaN}', b'{"x":Infinity}', b'["x"]', b'{"x":1} {}', b'{"x":"\xff"}', b'{"x": }']:
            with self.subTest(raw=raw), self.assertRaises(Invalid):
                parse(raw)

    def test_input_limits(self):
        for raw in [b' '*1048577, b'{"x":'+b'['*100+b'0'+b']'*100+b'}', b'{"'+b'a'*257+b'":0}', b'{"x":['+b'0,'*25000+b'0]}']:
            with self.subTest(length=len(raw)), self.assertRaises(Invalid):
                parse(raw)

    def test_invalid_cli_diagnostic_does_not_emit_path(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(main(["NONEXISTENT_CANARY_FILE", "right"]), 2)
        self.assertEqual(out.getvalue(), "Invalid baseline: could not read input\n")


if __name__ == "__main__":
    unittest.main()
