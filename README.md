# ◆ Pinpoint

**A dependency & supply-chain auditor for Python projects — in 298 lines of
pure standard library.** Point it at any project: it reads every import,
cross-checks them against what the project *declared*, and reports what's
missing, unused, unpinned, duplicated, conflicting, shadowing the stdlib,
or one typo away from a popular package. Offline, read-only, zero installs.

> **Code Olympics Winter Championship 2026 — Sprint discipline.**
> ≤300 non-blank non-comment lines, standard library only. Verified with the
> official `sprint_count.py`: **298 / 300** (tests, docs and config are free
> under the brief's counting rule). Built entirely inside the 18–21 Dec
> 2026 build window.

![Pinpoint auditing a messy demo project](docs/demo.png)

▶ **[68-second demo video](docs/demo.mp4)** — real runs, no mockups.

## Run it (30 seconds, nothing to install)

```bash
git clone https://github.com/Klowor2002/pinpoint.git
cd pinpoint
python3 -m pinpoint .            # audit this repo — Pinpoint audits itself clean
python3 -m pinpoint ~/my-project # audit any Python project
```

Requires Python ≥ 3.10 (≥ 3.11 also parses `pyproject.toml` via `tomllib`;
older versions still audit `requirements*.txt`). No dependencies, no network.

```bash
python3 -m pinpoint PATH --json          # machine-readable report for CI
python3 -m pinpoint PATH --html out.html # self-contained winter HTML report
python3 -m pinpoint PATH --strict        # warnings fail too
python3 -m pinpoint PATH --no-color      # plain output (also: NO_COLOR, pipes)
```

Exit codes are CI-shaped: **0** clean · **1** error findings (or any warning
under `--strict`) · **2** usage/IO error, never a traceback.

## What it checks

| Code | Severity | Meaning |
|---|---|---|
| `MISSING` | error | imported but not declared — with the distribution name to add (`yaml` → `PyYAML`) |
| `SHADOW` | error | a local module named like a stdlib module (`json.py`) |
| `PARSE` | error | a file that doesn't parse; the rest of the audit still runs |
| `CONFLICT` | error | same package declared with different specifiers |
| `UNUSED` | warning | declared but never imported |
| `UNPINNED` | warning | no exact `==` pin — installs won't be reproducible |
| `DUPLICATE` | warning | declared more than once |
| `TYPOSQUAT` | warning | one edit from a popular package (`reqeusts` → `requests`) |

Declared dependencies are read from `requirements*.txt` (including `-r`
includes, extras, markers, editable/VCS lines), `pyproject.toml`
(`[project] dependencies`, optional-dependencies, and Poetry). Imports are
collected with `ast` — top-level, function-level, `TYPE_CHECKING`, and
literal dynamic imports (`__import__('x')`, `importlib.import_module('x')`) —
then classified stdlib / local (root and `src/` layouts) / third-party.
Import→distribution aliases (`PIL`→Pillow, `sklearn`→scikit-learn, …) plus
the installed environment's `packages_distributions()` map resolve names.

Real output on a four-line demo project:

```text
╭────────────────────────────────────────────────────────────────────────╮
│ ◆ PINPOINT · dependency audit                                          │
│   pinpoint-demo                                                        │
╰────────────────────────────────────────────────────────────────────────╯

  ✕ MISSING    yaml                   app.py:3
      imported but not declared (1 use(s))
      → add `PyYAML` to your dependencies
  ▲ TYPOSQUAT  reqeusts
      looks like a typo of the popular package `requests`
      → verify the spelling; did you mean `requests`?
  ▲ UNPINNED   requests
      no exact pin in requirements.txt (>=2.0)
      → pin with == so installs are reproducible
  ▲ UNUSED     reqeusts
      declared but never imported
      → remove it, or keep it if a plugin loads it dynamically

  ▰▰▰▰▰▰▰▰▰▰▰▰▰▱▱▱▱▱▱▱  ✕ 1 error(s) need attention
  1 files · 4 imports (1 stdlib, 0 local, 3 third-party) · 3 declared
  1 errors · 3 warnings
```

## Tests

```bash
python3 -m unittest discover -s tests -v   # 31 tests, unittest only
```

Fixtures are generated in temp dirs (no committed fixture code). Coverage
includes alias resolution, `src/` layouts, relative imports, shadow/parse
handling, requirements + pyproject parsing, every finding code, JSON schema
and count sums, colour suppression, exit codes — and a self-audit test that
runs Pinpoint on this repo and demands a clean verdict.

## Design decisions

- **Declared set is the truth.** The installed environment only *helps*
  resolve aliases; an uninstalled-but-declared dependency is never "missing".
- **Hostile input degrades, never crashes.** Syntax errors, unreadable
  files, broken or wrongly-typed `pyproject.toml` sections, BOM/encoding-
  cookie files, looping `-r` includes, empty trees and 20k-file trees all
  produce findings or verdicts, not tracebacks — each pinned by a test.
- **Severity is glyph + word, never colour alone**, and plain mode
  (`--no-color`, `NO_COLOR`, pipes) keeps the identical layout.
- **The face fits the budget too:** `pinpoint/report.py` is 57 of the 298
  counted lines, terminal and HTML reports included.

## Limitations (honest list)

- Dynamic imports with non-literal names (`import_module(name)`) are
  invisible to static analysis; literal ones are caught and counted.
- `UNUSED` can false-positive on plugin/entry-point packages loaded by
  other tools; the hint says so, and it's a warning, not an error.
- Typosquat detection covers one edit against a built-in popular-package
  list — a smoke alarm, not a registry audit. No network calls are made.
- Namespace packages without `__init__.py` outside root/`src/` may read as
  third-party.
- `TYPE_CHECKING`-only imports count as real imports: undeclared, they read
  as `MISSING` — declare them (e.g. in optional-dependencies) to silence it.

## AI tools

Built with AI assistance (Muse) inside the build window, per the brief's
AI-tools rule: concept, architecture and every line were directed, reviewed
and verified by the entrant, who can explain each part. The test suite and
the official line counter are the proof artifacts.

## Layout

```text
pinpoint/audit.py    core: parsing, AST scan, checks        (205 lines)
pinpoint/report.py   the face: terminal + HTML reports      ( 57 lines)
pinpoint/cli.py      flags, exit codes                      ( 33 lines)
pinpoint/__init__.py, __main__.py                           (  3 lines)
tests/               31 unittest tests (free under Sprint counting)
```
