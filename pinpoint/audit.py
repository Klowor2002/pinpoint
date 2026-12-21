"""Pinpoint core: audit a Python project's imports against its declared dependencies.

Pure standard library, offline, read-only. One pass over the tree collects
imports (static and literal-dynamic), declared dependencies are read from
requirements files and pyproject.toml, and the two sets are cross-checked.
"""
import ast, os, re, sys
from importlib.metadata import packages_distributions
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11: requirements files still work
    tomllib = None

ALIASES = {"PIL": "Pillow", "yaml": "PyYAML", "sklearn": "scikit-learn", "bs4": "beautifulsoup4",
           "cv2": "opencv-python", "dotenv": "python-dotenv", "jwt": "PyJWT", "Crypto": "pycryptodome",
           "serial": "pyserial", "usb": "pyusb", "git": "GitPython", "fitz": "PyMuPDF",
           "attr": "attrs", "OpenSSL": "pyOpenSSL", "psycopg2": "psycopg2-binary", "magic": "python-magic"}
POPULAR = set("""requests numpy pandas flask django fastapi pillow pyyaml setuptools wheel pip pytest
sqlalchemy pydantic uvicorn httpx aiohttp celery redis boto3 click typer rich tqdm matplotlib scipy
scikit-learn tensorflow torch transformers openai anthropic cryptography pyjwt python-dotenv uvicorn
gunicorn black ruff mypy isort coverage tox sphinx mkdocs streamlit gradio langchain chromadb""".split())
SKIP = {".git", ".hg", ".venv", "venv", "__pycache__", "node_modules", ".tox", ".mypy_cache",
        ".pytest_cache", "build", "dist", ".eggs", "site-packages", ".idea"}
REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9]|[A-Za-z0-9])(\[[^\]]*\])?\s*(.*)$")


def norm(name):
    """PEP 503 normalized distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def near(a, b):
    """True when a and b are one edit (or one adjacent transposition) apart."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(diff) == 1:
            return True
        i, j = diff if len(diff) == 2 else (-1, -1)
        return j == i + 1 and a[i] == b[j] and a[j] == b[i]
    short, long = (a, b) if len(a) < len(b) else (b, a)
    i = next((k for k in range(len(short)) if short[k] != long[k]), len(short))
    return short[i:] == long[i + 1:]


def finding(code, severity, module, message, hint, where=None):
    file, line = where if where else (None, None)
    return {"code": code, "severity": severity, "module": module, "file": file,
            "line": line, "message": message, "hint": hint}


def parse_requirement(text):
    """(normalized name, specifier) from one requirement string, or None."""
    text = text.split(";")[0].strip()  # drop environment marker
    if not text or text.startswith(("#", "-c", "--constraint")):
        return None
    if text.startswith("-e") or "://" in text or text.startswith(("git+", "hg+", "svn+")):
        egg = re.search(r"#egg=([A-Za-z0-9._-]+)", text)
        return (norm(egg.group(1)), "@direct") if egg else None
    match = REQ.match(text)
    return (norm(match.group(1)), match.group(3).strip()) if match else None


def read_requirements(path, declared, seen):
    path = Path(os.path.abspath(path))  # normalize ../ so include loops terminate
    if path in seen or not path.is_file():
        return
    seen.add(path)
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return  # unreadable requirements degrade to no declarations, never a crash
    for raw in lines:
        line = raw.split(" #")[0].strip()
        if line.startswith(("-r", "--requirement")):
            read_requirements(path.parent / line.split(None, 1)[-1], declared, seen)
        elif (parsed := parse_requirement(line)):
            declared.setdefault(parsed[0], []).append((parsed[1], path.name))


def read_pyproject(path, declared, optional):
    if tomllib is None or not path.is_file():
        return
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception:
        return  # a broken pyproject is the project's problem, not a crash here
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    for req in project.get("dependencies", []) if isinstance(project.get("dependencies"), list) else []:
        if isinstance(req, str) and (parsed := parse_requirement(req)):
            declared.setdefault(parsed[0], []).append((parsed[1], "pyproject.toml"))
    groups = project.get("optional-dependencies", {})
    for group in groups.values() if isinstance(groups, dict) else []:
        for req in group if isinstance(group, list) else []:
            if isinstance(req, str) and (parsed := parse_requirement(req)):
                optional.add(parsed[0])
                declared.setdefault(parsed[0], [])
    tool = data.get("tool", {})
    poetry = tool.get("poetry", {}) if isinstance(tool, dict) else {}
    poetry = poetry.get("dependencies", {}) if isinstance(poetry, dict) else {}
    for name, spec in poetry.items() if isinstance(poetry, dict) else []:
        if norm(name) != "python":
            text = spec if isinstance(spec, str) else spec.get("version", "") if isinstance(spec, dict) else ""
            declared.setdefault(norm(name), []).append((text if isinstance(text, str) else "", "pyproject.toml"))


def declared_deps(root):
    """{normalized name: [(specifier, source), ...]} plus optional-only names."""
    declared, optional, seen = {}, set(), set()
    for pattern in ("requirements*.txt", "requirements/*.txt"):
        for path in sorted(root.glob(pattern)):
            read_requirements(path, declared, seen)
    read_pyproject(root / "pyproject.toml", declared, optional)
    return declared, optional


def python_files(root):
    if root.is_file():
        return [root] if root.suffix == ".py" else []
    found = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        found += [Path(base) / n for n in sorted(names) if n.endswith(".py")]
        if len(found) > 20000: break  # hostile-tree guard: bounded prefix
    return found[:20000]


def local_modules(root, files):
    """Names importable from the project itself (root, src layout, packages)."""
    local = set()
    for base in (root, root / "src"):
        try:
            if base.is_dir():
                local |= {p.stem for p in base.glob("*.py")} | \
                         {p.name for p in base.iterdir() if p.is_dir() and any(p.glob("*.py"))}
        except OSError:
            continue  # unreadable directory degrades to no local modules, never a crash
    local |= {p.parent.name for p in files if p.name == "__init__.py" and p.parent.parent in (root, root / "src")}
    return local - SKIP


def scan(root, files):
    """({top-level import: [(file, line), ...]}, parse findings, dynamic count)."""
    imports, problems, dynamic = {}, [], 0
    for path in files:
        rel = str(path.relative_to(root)) if root.is_dir() else path.name
        try:
            tree = ast.parse(path.read_bytes())  # bytes: BOM and encoding cookies honoured
        except SyntaxError as err:
            problems.append(finding("PARSE", "error", rel, f"cannot parse: {err.msg}",
                                    "fix the syntax error; this file was not audited",
                                    (rel, err.lineno)))
            continue
        except (OSError, ValueError):
            problems.append(finding("PARSE", "error", rel, "cannot read file",
                                    "check the file is readable UTF-8", (rel, None)))
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Call) and node.args:
                func = node.func
                called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if called in ("__import__", "import_module") and isinstance(node.args[0], ast.Constant):
                    names, dynamic = [str(node.args[0].value)], dynamic + 1
            for name in names:
                top = name.split(".")[0]
                if top.isidentifier():
                    imports.setdefault(top, []).append((rel, node.lineno))
    return imports, problems, dynamic


def audit(path, dist_map=None):
    """Audit the project at path; returns a JSON-ready result dict."""
    root = Path(path).expanduser()
    files = python_files(root)
    base = root if root.is_dir() else root.parent
    declared, optional = declared_deps(base)
    imports, findings, dynamic = scan(root, files)
    local = local_modules(base, files)
    stdlib = getattr(sys, "stdlib_module_names", set())
    if dist_map is None:
        try:
            dist_map = packages_distributions()
        except Exception:
            dist_map = {}
    counts, used = {"stdlib": 0, "local": 0, "third_party": 0}, set()
    for top in sorted(imports):
        if top in local:
            counts["local"] += 1
        elif top in stdlib:
            counts["stdlib"] += 1
        else:
            counts["third_party"] += 1
            candidates = {norm(top), norm(ALIASES.get(top, top))} | \
                {norm(d) for d in dist_map.get(top, [])}
            hit = candidates & declared.keys()
            used |= hit
            if not hit:
                guess = ALIASES.get(top, top)
                findings.append(finding(
                    "MISSING", "error", top, f"imported but not declared ({len(imports[top])} use(s))",
                    f"add `{guess}` to your dependencies", imports[top][0]))
    for name in sorted(local & stdlib):
        findings.append(finding("SHADOW", "error", name,
                                "local module shadows a standard-library module",
                                f"rename `{name}`; imports of it will not reach the stdlib"))
    for name, specs in sorted(declared.items()):  # bare names count: they are the unpinned case
        if name not in used and name not in optional:
            findings.append(finding("UNUSED", "warn", name, "declared but never imported",
                                    "remove it, or keep it if a plugin loads it dynamically"))
        distinct = {",".join(sorted(re.sub(r"\s+", "", s).split(","))) for s, _ in specs}
        if len(distinct) > 1:
            findings.append(finding("CONFLICT", "error", name,
                                    f"declared with conflicting specifiers: {', '.join(sorted(distinct))}",
                                    "keep one declaration with one specifier"))
        elif len(specs) > 1:
            findings.append(finding("DUPLICATE", "warn", name, f"declared {len(specs)} times",
                                    "keep a single declaration"))
        for spec, source in specs:
            if not re.search(r"(===?|~=|@)", spec):
                findings.append(finding("UNPINNED", "warn", name,
                                        f"no exact pin in {source} ({spec or 'bare name'})",
                                        "pin with == so installs are reproducible"))
                break
        if name not in POPULAR and (twin := next((p for p in sorted(POPULAR) if near(name, p)), None)):
            findings.append(finding("TYPOSQUAT", "warn", name,
                                    f"looks like a typo of the popular package `{twin}`",
                                    f"verify the spelling; did you mean `{twin}`?"))
    order = {"error": 0, "warn": 1}
    findings.sort(key=lambda f: (order[f["severity"]], f["code"], f["module"]))
    errors = sum(f["severity"] == "error" for f in findings)
    summary = {"files": len(files), "imports": len(imports), "dynamic_imports": dynamic,
               "declared": len(declared), "errors": errors, "warnings": len(findings) - errors,
               **counts}
    return {"path": str(root), "ok": errors == 0, "findings": findings, "summary": summary}
