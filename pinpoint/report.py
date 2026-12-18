"""Pinpoint's face: a premium winter terminal report and a matching HTML report.

Design tokens: deep-navy ink, ice cyan, medal gold, signal red/amber. Severity
is always glyph + word, never colour alone; plain mode keeps the same layout.
"""
from html import escape

INK, ICE, GOLD, RED, AMBER, DIM, OFF = "38;5;189", "38;5;81", "38;5;220", "38;5;203", "38;5;215", "2", "0"
GLYPH = {"MISSING": "✕", "SHADOW": "◆", "PARSE": "✕", "CONFLICT": "✕",
         "UNUSED": "▲", "UNPINNED": "▲", "DUPLICATE": "▲", "TYPOSQUAT": "▲"}


def _paint(text, code, color):
    return f"\033[{code}m{text}\033[{OFF}m" if color else text


def render(result, color=False):
    """The terminal report: boxed header, finding rows, health bar footer."""
    s, width = result["summary"], 74
    verdict = "✓ all imports accounted for" if result["ok"] and not result["findings"] else (
        "✓ no errors" if result["ok"] else f"✕ {s['errors']} error(s) need attention")
    head, shown = " ◆ PINPOINT · dependency audit ", f"   {result['path']}"[:width - 2]
    lines = ["╭" + "─" * (width - 2) + "╮",
             "│" + _paint(head, ICE, color) + " " * (width - 2 - len(head)) + "│",
             "│" + _paint(shown, DIM, color) + " " * (width - 2 - len(shown)) + "│",
             "╰" + "─" * (width - 2) + "╯", ""]
    if s["files"] == 0:
        lines += ["  No Python files found here — nothing to audit.", ""]
    for f in result["findings"]:
        tone = RED if f["severity"] == "error" else AMBER
        where = f"{f['file']}:{f['line']}" if f["file"] else ""
        lines.append(f"  {_paint(GLYPH[f['code']], tone, color)} "
                     f"{_paint(f['code'].ljust(10), tone, color)} {f['module'].ljust(22)} {where}")
        lines.append(f"      {f['message']}")
        lines.append(_paint(f"      → {f['hint']}", DIM, color))
    if result["findings"]:
        lines.append("")
    total = max(s["imports"] + s["declared"], 1)
    clean = max(1 - (s["errors"] * 2 + s["warnings"]) / (2 * total), 0)
    bar = "▰" * round(clean * 20) + "▱" * (20 - round(clean * 20))
    lines.append(f"  {_paint(bar, GOLD if result['ok'] else RED, color)}  {verdict}")
    lines.append(f"  {s['files']} files · {s['imports']} imports "
                 f"({s['stdlib']} stdlib, {s['local']} local, {s['third_party']} third-party) · "
                 f"{s['declared']} declared")
    lines.append(f"  {s['errors']} errors · {s['warnings']} warnings"
                 + (f" · {s['dynamic_imports']} dynamic import(s)" if s["dynamic_imports"] else ""))
    return "\n".join(lines) + "\n"


def render_html(result):
    """A single self-contained winter-themed HTML report (no external assets)."""
    s = result["summary"]
    rows = "\n".join(
        f"<tr class='{f['severity']}'><td>{GLYPH[f['code']]} {f['code']}</td>"
        f"<td><code>{escape(f['module'])}</code></td><td>{escape(f['message'])}<br>"
        f"<span>→ {escape(f['hint'])}</span></td>"
        f"<td>{escape(f['file'] or '')}{':' + str(f['line']) if f['line'] else ''}</td></tr>"
        for f in result["findings"]) or "<tr><td colspan='4'>✓ all imports accounted for</td></tr>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Pinpoint — {escape(result['path'])}</title><style>
body{{margin:0;font:16px/1.55 system-ui,sans-serif;color:#dbe7ff;background:linear-gradient(160deg,#071426,#0b2440)}}
main{{max-width:880px;margin:48px auto;padding:36px;background:rgba(10,28,52,.82);border:1px solid #2b4a73;
border-radius:20px;box-shadow:0 24px 70px rgba(0,0,0,.45)}} h1{{margin:0;color:#7dd7f5;letter-spacing:.04em}}
.badge{{display:inline-block;padding:2px 12px;border:1px solid #f5c542;color:#f5c542;border-radius:999px}}
table{{width:100%;border-collapse:collapse;margin-top:24px}} td{{padding:10px 8px;border-top:1px solid #23405f;
vertical-align:top}} .error td:first-child{{color:#ff7b72;font-weight:700}} .warn td:first-child{{color:#f0b35e}}
span{{color:#8fa8c8}} code{{color:#ffe08a}} footer{{margin-top:22px;color:#8fa8c8}}</style></head><body><main>
<p class="badge">◆ PINPOINT · SPRINT</p><h1>Dependency audit</h1><p>{escape(result['path'])}</p>
<table>{rows}</table><footer>{s['files']} files · {s['imports']} imports · {s['declared']} declared ·
{s['errors']} errors · {s['warnings']} warnings</footer></main></body></html>
"""
