"""Pinpoint test suite — unittest only, fixtures generated in temp dirs.

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pinpoint.audit import audit, near, norm, parse_requirement  # noqa: E402
from pinpoint.report import render, render_html  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Project:
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        return Path(self.tmp.name)

    def __exit__(self, *exc):
        self.tmp.cleanup()


def build(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def codes(result):
    return {(f["code"], f["module"]) for f in result["findings"]}


class AuditTests(unittest.TestCase):
    def run_audit(self, files, **kw):
        with Project() as root:
            return audit(build(root, files), dist_map=kw.get("dist_map", {}))

    def test_stdlib_only_is_clean(self):
        r = self.run_audit({"app.py": "import json, os.path\nfrom collections import Counter\n"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["summary"]["stdlib"], 3)

    def test_missing_third_party(self):
        r = self.run_audit({"app.py": "import requests\n"})
        self.assertIn(("MISSING", "requests"), codes(r))
        self.assertFalse(r["ok"])

    def test_declared_satisfies_import(self):
        r = self.run_audit({"app.py": "import requests\n",
                            "requirements.txt": "requests==2.32.3\n"})
        self.assertEqual(r["findings"], [])

    def test_alias_yaml_to_pyyaml(self):
        r = self.run_audit({"app.py": "import yaml\n"})
        missing = [f for f in r["findings"] if f["code"] == "MISSING"][0]
        self.assertIn("PyYAML", missing["hint"])
        r2 = self.run_audit({"app.py": "import yaml\n", "requirements.txt": "PyYAML==6.0.2\n"})
        self.assertEqual(r2["findings"], [])

    def test_injected_dist_map(self):
        r = self.run_audit({"app.py": "import PIL\n", "requirements.txt": "Pillow==11.0.0\n"},
                           dist_map={"PIL": ["Pillow"]})
        self.assertEqual(r["findings"], [])

    def test_relative_imports_ignored(self):
        r = self.run_audit({"pkg/__init__.py": "", "pkg/a.py": "from . import b\nfrom .b import x\n",
                            "pkg/b.py": "x = 1\n"})
        self.assertNotIn("MISSING", {f["code"] for f in r["findings"]})

    def test_function_and_type_checking_imports_counted(self):
        src = ("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import requests\n"
               "def f():\n    import flask\n")
        r = self.run_audit({"app.py": src, "requirements.txt": "requests==2.0\nflask==3.0\n"})
        self.assertEqual(r["findings"], [])

    def test_local_sibling_and_src_layout(self):
        r = self.run_audit({"app.py": "import helper\n", "helper.py": "x = 1\n"})
        self.assertEqual(r["findings"], [])
        r2 = self.run_audit({"src/app.py": "import helper\n", "src/helper.py": "x = 1\n"})
        self.assertNotIn(("MISSING", "helper"), codes(r2))

    def test_shadow_stdlib(self):
        r = self.run_audit({"json.py": "x = 1\n", "app.py": "import json\n"})
        self.assertIn(("SHADOW", "json"), codes(r))

    def test_parse_error_does_not_abort(self):
        r = self.run_audit({"bad.py": "def broken(:\n", "app.py": "import requests\n"})
        self.assertIn("PARSE", {f["code"] for f in r["findings"]})
        self.assertIn(("MISSING", "requests"), codes(r))

    def test_requirements_parsing(self):
        files = {"app.py": "import requests\n",
                 "requirements.txt": "# comment\nRequests[security]>=2.0 ; python_version>'3.8'\n"
                                     "-r more.txt\n", "more.txt": "flask==3.0\n"}
        r = self.run_audit(files)
        self.assertIn(("UNUSED", "flask"), codes(r))
        self.assertIn(("UNPINNED", "requests"), codes(r))

    def test_pyproject_dependencies_and_optional(self):
        pyproject = ('[project]\nname = "x"\ndependencies = ["requests==2.0"]\n'
                     '[project.optional-dependencies]\ndev = ["pytest==8.0"]\n')
        r = self.run_audit({"app.py": "import requests\n", "pyproject.toml": pyproject})
        self.assertEqual(r["findings"], [])  # optional dep: declared, not unused-flagged

    def test_unused_declared_warns_not_errors(self):
        r = self.run_audit({"app.py": "import os\n", "requirements.txt": "flask==3.0\n"})
        self.assertIn(("UNUSED", "flask"), codes(r))
        self.assertTrue(r["ok"])

    def test_unpinned_duplicate_conflict_typosquat(self):
        req = "requests\nrequests\nflask==3.0\nflask==2.0\nreqeusts==1.0\n"
        r = self.run_audit({"app.py": "import requests, flask\n", "requirements.txt": req})
        got = codes(r)
        self.assertIn(("UNPINNED", "requests"), got)
        self.assertIn(("DUPLICATE", "requests"), got)
        self.assertIn(("CONFLICT", "flask"), got)
        self.assertIn(("TYPOSQUAT", "reqeusts"), got)

    def test_dynamic_imports_detected(self):
        src = "import importlib\nm = importlib.import_module('requests')\nn = __import__('flask')\n"
        r = self.run_audit({"app.py": src})
        self.assertEqual(r["summary"]["dynamic_imports"], 2)
        self.assertIn(("MISSING", "requests"), codes(r))
        self.assertIn(("MISSING", "flask"), codes(r))

    def test_empty_tree(self):
        r = self.run_audit({"README.md": "hi\n"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["summary"]["files"], 0)
        self.assertIn("No Python files", render(r))

    def test_dotted_imports_collapse(self):
        r = self.run_audit({"app.py": "import a.b.c\nfrom a.b import d\n"})
        missing = [f for f in r["findings"] if f["code"] == "MISSING"]
        self.assertEqual([f["module"] for f in missing], ["a"])

    def test_deterministic_order(self):
        files = {"app.py": "import zebra\nimport apple\n", "requirements.txt": "flask==3\n"}
        self.assertEqual(self.run_audit(files)["findings"], self.run_audit(files)["findings"])

    def test_helpers(self):
        self.assertEqual(norm("Foo_Bar.baz"), "foo-bar-baz")
        self.assertTrue(near("reqeusts", "requests"))
        self.assertTrue(near("request", "requests"))
        self.assertFalse(near("requests", "requests"))
        self.assertFalse(near("flask", "django"))
        self.assertEqual(parse_requirement("Requests>=2"), ("requests", ">=2"))
        self.assertIsNone(parse_requirement("# just a comment"))

    def test_hostile_pyproject_types_never_crash(self):
        variants = [
            'project = "oops"\n',
            '[project]\nname = "x"\noptional-dependencies = ["pytest==8.0"]\n',
            '[project]\nname = "x"\ndependencies = [123, "requests==2.0"]\n',
            '[tool.poetry.dependencies]\nrequests = [{version = "==2.0"}, {version = "==2.1"}]\n',
            'tool = "oops"\n',
            '[tool]\npoetry = "oops"\n',
        ]
        for text in variants:
            with self.subTest(pyproject=text):
                r = self.run_audit({"app.py": "import os\n", "pyproject.toml": text})
                self.assertIn("summary", r)  # degrades to findings, never a traceback

    def test_unreadable_files_degrade_not_crash(self):
        real_read = Path.read_text

        def denied(self, *args, **kwargs):
            if self.name == "requirements.txt":
                raise PermissionError("denied")
            return real_read(self, *args, **kwargs)

        with Project() as root:
            build(root, {"app.py": "import os\n", "requirements.txt": "flask==3.0\n"})
            with mock.patch.object(Path, "read_text", denied):
                r = audit(root, dist_map={})
            self.assertTrue(r["ok"])  # unreadable requirements = no declarations, no crash
        with Project() as root:
            build(root, {"app.py": "import os\n"})
            with mock.patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
                r = audit(root, dist_map={})
            self.assertTrue(r["ok"])  # unreadable local dir = no local modules, no crash

    def test_conflict_ignores_specifier_spacing(self):
        files = {"app.py": "import requests\n", "requirements.txt": "requests>=2.0\n",
                 "pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests >= 2.0"]\n'}
        got = codes(self.run_audit(files))
        self.assertNotIn(("CONFLICT", "requests"), got)
        self.assertIn(("DUPLICATE", "requests"), got)
        clash = {"app.py": "import flask\n", "requirements.txt": "flask==3.0\nflask==2.0\n"}
        self.assertIn(("CONFLICT", "flask"), codes(self.run_audit(clash)))

    def test_requirements_include_loop_via_parent_path(self):
        files = {"app.py": "import flask\n", "requirements.txt": "-r x/a.txt\n",
                 "x/a.txt": "-r ../x/a.txt\nflask==3.0\n"}
        self.assertEqual(self.run_audit(files)["findings"], [])  # included once, then stops

    def test_bom_and_encoding_cookie(self):
        with Project() as root:
            build(root, {"app.py": "import requests, flask\n"})
            (root / "requirements.txt").write_bytes(b"\xef\xbb\xbfrequests==2.0\n")
            (root / "pyproject.toml").write_bytes(
                b'\xef\xbb\xbf[project]\nname = "x"\ndependencies = ["flask==3.0"]\n')
            (root / "legacy.py").write_bytes(
                "# -*- coding: latin-1 -*-\nimport os\nx = 'café'\n".encode("latin-1"))
            self.assertEqual(audit(root, dist_map={})["findings"], [])

    def test_shadow_only_for_top_level_packages(self):
        nested = {"app.py": "import json\n", "tests/json/__init__.py": ""}
        self.assertNotIn(("SHADOW", "json"), codes(self.run_audit(nested)))
        top = {"app.py": "import json\n", "json/__init__.py": ""}
        self.assertIn(("SHADOW", "json"), codes(self.run_audit(top)))

    def test_render_and_html(self):
        r = self.run_audit({"app.py": "import requests\n"})
        plain = render(r, color=False)
        self.assertNotIn("\033[", plain)
        self.assertIn("PINPOINT", plain)
        self.assertIn("MISSING", plain)
        self.assertIn("\033[", render(r, color=True))
        page = render_html(r)
        self.assertIn("<!doctype html>", page)
        self.assertIn("requests", page)


class CliTests(unittest.TestCase):
    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-m", "pinpoint", *args], cwd=ROOT,
                              capture_output=True, text=True, env={**os.environ, **(env or {})})

    def test_exit_codes_and_json(self):
        with Project() as root:
            build(root, {"app.py": "import requests\n"})
            bad = self.cli(str(root))
            self.assertEqual(bad.returncode, 1)
            self.assertIn("MISSING", bad.stdout)
            self.assertNotIn("\033[", bad.stdout)  # piped output is colour-free
            data = json.loads(self.cli(str(root), "--json").stdout)
            self.assertEqual(data["summary"]["third_party"], 1)
            s = data["summary"]
            self.assertEqual(s["stdlib"] + s["local"] + s["third_party"], s["imports"])
            build(root, {"requirements.txt": "requests==2.0\nflask==3.0\n"})
            self.assertEqual(self.cli(str(root)).returncode, 0)       # unused = warning
            self.assertEqual(self.cli(str(root), "--strict").returncode, 1)

    def test_missing_path_exit_2_no_traceback(self):
        r = self.cli("/nonexistent/definitely-not-here")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_no_color_env_and_version(self):
        with Project() as root:
            build(root, {"app.py": "import os\n"})
            r = self.cli(str(root), env={"NO_COLOR": "1"})
            self.assertNotIn("\033[", r.stdout)
            self.assertIn("all imports accounted for", r.stdout)
        self.assertIn("pinpoint 1.0.0", self.cli("--version").stdout)

    def test_hostile_pyproject_cli_no_traceback(self):
        with Project() as root:
            build(root, {"app.py": "import os\n", "pyproject.toml": 'project = "oops"\n'})
            r = self.cli(str(root))
            self.assertIn(r.returncode, (0, 1, 2))
            self.assertNotIn("Traceback", r.stderr)

    def test_self_audit_is_clean(self):
        # Pinpoint on its own repo: stdlib only, nothing declared, nothing missing.
        r = self.cli(".")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
