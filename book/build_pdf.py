from __future__ import annotations

import html
import re
from pathlib import Path

BOOK_DIR = Path(__file__).parent
VOLUMES = [
    ("Volume I", "Foundations, Models, KV Cache & Local SLMs", BOOK_DIR / "vol1_foundations.md"),
    ("Volume II", "RAG in Plain English, Hybrid Search & Data Pipelines", BOOK_DIR / "vol2_rag.md"),
    ("Volume III", "Tools, Function Calling, MCP & Code-Level Guardrails", BOOK_DIR / "vol3_tools_mcp.md"),
    ("Volume IV", "Coding Agent Harnesses & Minimal Replicas", BOOK_DIR / "vol4_harnesses.md"),
    ("Volume V", "Multi-Agent Systems, Evals, Model Ops & 2026 Landscape", BOOK_DIR / "vol5_prod_ops_landscape.md"),
]

CALLOUT_RE = re.compile(r"^>\s*\*\*(NOTE|CAVEAT|WARNING|DANGER)[:\*]*\*?\*?\s*(.*)", re.IGNORECASE)


def clean_math(expr: str) -> str:
    s = expr.strip()
    s = re.sub(r"\\text\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\mathrm\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\mathbf\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\mathbb\{R\}", "ℝ", s)
    s = re.sub(r"\\vec\{([^}]*)\}", r"\1⃗", s)
    s = re.sub(r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1) / (\2)", s)
    s = re.sub(r"\\sqrt\{([^}]*)\}", r"sqrt(\1)", s)
    for old, new in [
        (r"\_", "_"),
        (r"\left", ""),
        (r"\right", ""),
        (r"\dots", "…"),
        (r"\ldots", "…"),
        (r"\cdots", "⋯"),
        (r"\times", "×"),
        (r"\cdot", "·"),
        (r"\approx", "≈"),
        (r"\infty", "∞"),
        (r"\parallel", "∥"),
        (r"\le", "≤"),
        (r"\ge", "≥"),
        (r"\theta", "θ"),
        (r"\alpha", "α"),
        (r"\beta", "β"),
        (r"\lambda", "λ"),
        (r"\sum", "Σ"),
        (r"\in", "∈"),
        (r"\rightarrow", "→"),
        (r"\to", "→"),
    ]:
        s = s.replace(old, new)
    return s.strip()


def inline_md(text: str) -> str:
    text = re.sub(r"\$\$([^$]+)\$\$", lambda m: f'<code class="formula-inline">{html.escape(clean_math(m.group(1)))}</code>', text)
    text = re.sub(r"\$([^$\n]+)\$", lambda m: f'<code class="formula-inline">{html.escape(clean_math(m.group(1)))}</code>', text)
    text = html.escape(text)
    text = text.replace('&lt;code class=&quot;formula-inline&quot;&gt;', '<code class="formula-inline">').replace('&lt;/code&gt;', '</code>')
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    return text


def highlight_code(code: str, lang: str) -> str:
    esc = html.escape(code, quote=False)
    l = lang.lower()
    if l not in ("go", "golang", "python", "py", "bash", "sh", "json", "sql"):
        return esc
    tokens: list[str] = []

    def stash(m: re.Match[str], cls: str) -> str:
        idx = len(tokens)
        tokens.append(f'<span class="{cls}">{m.group(0)}</span>')
        return f"\x00TOK{idx}\x00"

    # Comments
    if l in ("go", "golang"):
        esc = re.sub(r"//[^\n]*", lambda m: stash(m, "syn-cmt"), esc)
    elif l in ("python", "py", "bash", "sh"):
        esc = re.sub(r"#[^\n]*", lambda m: stash(m, "syn-cmt"), esc)
    elif l == "sql":
        esc = re.sub(r"--[^\n]*", lambda m: stash(m, "syn-cmt"), esc)
    # Strings (use literal quotes since quote=False avoids &#x27; in code)
    esc = re.sub(r'"[^"\n]*?"|\'[^\'\n]*?\'', lambda m: stash(m, "syn-str"), esc)
    # Keywords
    if l in ("go", "golang"):
        esc = re.sub(r"\b(package|import|func|type|struct|interface|return|if|else|for|range|switch|case|default|defer|go|var|const|map|chan|select|nil|true|false|err|error|string|int|bool|byte|any)\b", r'<span class="syn-kw">\1</span>', esc)
    elif l in ("python", "py"):
        esc = re.sub(r"\b(def|class|return|if|elif|else|for|in|while|import|from|as|try|except|with|None|True|False|and|or|not|async|await|str|int|float|bool|dict|list)\b", r'<span class="syn-kw">\1</span>', esc)
    elif l == "sql":
        esc = re.sub(r"\b(SELECT|FROM|WHERE|INSERT|INTO|VALUES|UPDATE|SET|CREATE|TABLE|INDEX|JOIN|LEFT|ON|AS|ORDER|BY|LIMIT|WITH|GROUP|DESC|ASC)\b", r'<span class="syn-kw">\1</span>', esc)
    # Numbers
    esc = re.sub(r"\b(\d+(?:\.\d+)?)\b", r'<span class="syn-num">\1</span>', esc)
    for idx, tok in enumerate(tokens):
        esc = esc.replace(f"\x00TOK{idx}\x00", tok)
    return esc


def md_to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    code_lang = ""
    in_table = False
    in_list = False
    in_callout = False
    callout_type = ""
    callout_buf: list[str] = []

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    def close_table() -> None:
        nonlocal in_table
        if in_table:
            out.append("</tbody></table>")
            in_table = False

    def close_callout() -> None:
        nonlocal in_callout, callout_buf
        if in_callout:
            body = " ".join(inline_md(x) for x in callout_buf)
            icons = {
                "NOTE": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
                "CAVEAT": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 9v4m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/></svg>',
                "WARNING": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
                "DANGER": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
            }
            icon = icons.get(callout_type, "")
            out.append(
                f'<div class="callout callout-{callout_type.lower()}">'
                f'<div class="callout-label" style="display:flex;align-items:center;gap:5px;">{icon}{callout_type}</div>'
                f'<div class="callout-body">{body}</div></div>'
            )
            in_callout = False
            callout_buf = []

    for line in lines:
        if line.startswith("```"):
            close_list()
            close_table()
            close_callout()
            if not in_code:
                in_code = True
                code_lang = line[3:].strip()
                code_buf = []
            else:
                in_code = False
                esc = highlight_code("\n".join(code_buf), code_lang)
                out.append(
                    f'<div class="code-wrap"><button class="copy-btn" onclick="copyCode(this)">Copy</button>'
                    f'<pre class="lang-{html.escape(code_lang)}"><code>{esc}</code></pre></div>'
                )
            continue

        if in_code:
            code_buf.append(line)
            continue

        if line.strip().startswith(">"):
            close_list()
            close_table()
            m = CALLOUT_RE.match(line.strip())
            if m:
                close_callout()
                in_callout = True
                callout_type = m.group(1).upper()
                callout_buf = [m.group(2)] if m.group(2) else []
            elif in_callout:
                callout_buf.append(line.strip()[1:].strip())
            else:
                out.append(f"<blockquote>{inline_md(line.strip()[1:].strip())}</blockquote>")
            continue
        else:
            close_callout()

        if "|" in line and line.strip().startswith("|") and line.strip().endswith("|"):
            close_list()
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                continue
            if not in_table:
                in_table = True
                ths = "".join(f"<th>{inline_md(c)}</th>" for c in cells)
                out.append(f"<table><thead><tr>{ths}</tr></thead><tbody>")
            else:
                tds = "".join(f"<td>{inline_md(c)}</td>" for c in cells)
                out.append(f"<tr>{tds}</tr>")
            continue
        else:
            close_table()

        s = line.strip()
        if not s:
            close_list()
            continue
        if s == "---":
            close_list()
            out.append("<hr />")
            continue
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            close_list()
            expr = html.escape(clean_math(s[2:-2]))
            out.append(f'<div class="formula-box"><code>{expr}</code></div>')
            continue
        if s.startswith("# "):
            close_list()
            out.append(f'<h1 class="chapter-break">{inline_md(s[2:])}</h1>')
        elif s.startswith("## "):
            close_list()
            out.append(f"<h2>{inline_md(s[3:])}</h2>")
        elif s.startswith("### "):
            close_list()
            out.append(f"<h3>{inline_md(s[4:])}</h3>")
        elif s.startswith("#### "):
            close_list()
            out.append(f"<h4>{inline_md(s[5:])}</h4>")
        elif s.startswith(("- ", "* ")):
            if not in_list:
                in_list = True
                out.append("<ul>")
            out.append(f"<li>{inline_md(s[2:])}</li>")
        elif re.match(r"^\d+\.\s+", s):
            if not in_list:
                in_list = True
                out.append("<ul>")
            out.append(f"<li>{inline_md(re.sub(r'^\\d+\\.\\s+', '', s))}</li>")
        else:
            close_list()
            out.append(f"<p>{inline_md(s)}</p>")

    close_list()
    close_table()
    close_callout()
    return "\n".join(out)


CSS = """
@page { size: A4 portrait; margin: 15mm 14mm 16mm 14mm; }
* { box-sizing: border-box; }
:root { --bg: #ffffff; --surface: #f8fafc; --border: #e4e4e7; --text: #09090b; --muted: #52525b; --accent: #10b981; }
html.dark { --bg: #000000; --surface: #181818; --border: #272727; --text: #ffffff; --muted: #a1a1aa; }
html, body { background: var(--bg); color: var(--text); margin: 0; padding: 0; font-family: "Geist", system-ui, sans-serif; font-size: 10pt; line-height: 1.65; -webkit-font-smoothing: antialiased; }
.topbar { position: sticky; top: 0; z-index: 40; display: flex; align-items: center; justify-content: space-between; padding: 10px 20px; border-bottom: 1px solid var(--border); background: var(--bg); }
.topbar .brand { font-weight: 600; font-size: 10pt; }
.topbar .actions { display: flex; gap: 8px; }
.btn { font-family: "Geist", sans-serif; font-size: 8.5pt; font-weight: 600; padding: 6px 12px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface); color: var(--text); cursor: pointer; }
.btn-primary { background: #10b981; border-color: #10b981; color: #000000; }
.layout { display: flex; max-width: 1280px; margin: 0 auto; }
.sidebar { width: 240px; flex-shrink: 0; position: sticky; top: 49px; height: calc(100vh - 49px); overflow-y: auto; border-right: 1px solid var(--border); padding: 16px 12px; background: var(--bg); }
.sidebar .slabel { font-size: 7.5pt; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 600; padding: 0 8px 8px; }
.sidebar a { display: block; font-size: 8.5pt; color: var(--muted); text-decoration: none; padding: 6px 8px; border-radius: 6px; margin-bottom: 2px; }
.sidebar a:hover { background: var(--surface); color: var(--text); }
.content { flex: 1; min-width: 0; max-width: 820px; margin: 0 auto; padding: 24px 28px 60px; }
.code-wrap { position: relative; margin: 10px 0; }
.copy-btn { position: absolute; top: 7px; right: 7px; font-family: "Geist Mono", monospace; font-size: 7pt; font-weight: 600; background: #272727; color: #f4f4f5; border: 1px solid #3f3f46; border-radius: 4px; padding: 3px 8px; cursor: pointer; }
.copy-btn:hover { background: #3f3f46; }
@media (max-width: 900px) { .sidebar { display: none; } .content { padding: 16px; } }
.reveal { opacity: 0; transform: translateY(20px); transition: opacity 0.65s cubic-bezier(0.22,1,0.36,1), transform 0.65s cubic-bezier(0.22,1,0.36,1); }
.reveal.in { opacity: 1; transform: translateY(0); }
.tagline-reveal { max-width: 680px; margin: 28px 0; font-size: 20pt; font-weight: 600; line-height: 1.25; letter-spacing: -0.02em; }
.tagline-reveal span { opacity: 0.28; transition: opacity 0.55s cubic-bezier(0.22,1,0.36,1); }
.tagline-reveal.in span { opacity: 1; }
@media (prefers-reduced-motion: reduce) {
  .reveal, .tagline-reveal span { opacity: 1 !important; transform: none !important; transition: none !important; }
}
.cover { page-break-after: always; break-after: page; background: #faf6ee; min-height: 252mm; padding: 24mm 16mm; border: 1px solid #e7e2d5; border-radius: 6px; display: flex; flex-direction: column; justify-content: space-between; margin-bottom: 12mm; }
.pill { display: inline-block; font-size: 7.5pt; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: #166534; background: #dcfce7; padding: 4px 10px; border-radius: 999px; }
.cover h1 { font-size: 28pt; line-height: 1.14; letter-spacing: -0.03em; margin: 14px 0; color: #09090b; border: none; padding: 0; }
.cover .sub { font-size: 11.5pt; color: #3f3f46; max-width: 155mm; }
.cover-box { background: #ffffff; border: 1px solid #e4e4e7; border-radius: 8px; padding: 14px 18px; font-size: 9.2pt; color: #27272a; }
.meta-grid { display: flex; justify-content: space-between; border-top: 1px solid #d4d4d8; padding-top: 10px; font-size: 8.8pt; color: #3f3f46; }
.page-break { page-break-before: always; break-before: page; }
.chapter-break { page-break-before: always; break-before: page; margin-top: 0; }
.vol-banner { page-break-before: always; break-before: page; background: #0f172a; color: #f8fafc; padding: 18mm 14mm; border-radius: 8px; margin: 8mm 0 8mm; }
.vol-banner .vnum { font-size: 9.5pt; letter-spacing: 0.14em; text-transform: uppercase; color: #34d399; font-weight: 700; }
.vol-banner h1 { font-size: 23pt; margin: 8px 0 6px; color: #ffffff; border: none; padding: 0; }
.vol-banner p { font-size: 10.5pt; color: #cbd5e1; margin: 0; }
h1 { font-size: 16.5pt; color: var(--text); border-bottom: 1.5px solid var(--border); padding-bottom: 5px; margin-top: 14px; page-break-after: avoid; }
h2 { font-size: 12.5pt; color: var(--text); margin-top: 16px; page-break-after: avoid; }
h3 { font-size: 10.5pt; color: var(--text); margin-top: 11px; page-break-after: avoid; }
p, li { margin: 4.5px 0; orphans: 3; widows: 3; color: var(--text); }
ul { padding-left: 18px; }
code { font-family: "Geist Mono", "DejaVu Sans Mono", monospace; font-size: 7.9pt; background: var(--surface); color: var(--text); border: 1px solid var(--border); padding: 1px 4px; border-radius: 3px; }
pre { background: #1e1e1e; color: #d4d4d4; border: 1px solid #333333; padding: 10px 12px; border-radius: 6px; font-size: 7.4pt; line-height: 1.45; page-break-inside: avoid; break-inside: avoid; white-space: pre-wrap; word-break: break-word; overflow: hidden; }
pre code { background: none; color: inherit; border: none; padding: 0; font-size: inherit; }
.syn-kw { color: #569cd6; font-weight: 500; }
.syn-str { color: #ce9178; }
.syn-cmt { color: #6a9955; }
.syn-num { color: #b5cea8; }
table { width: 100%; border-collapse: collapse; margin: 9px 0; font-size: 7.8pt; page-break-inside: avoid; break-inside: avoid; table-layout: fixed; word-wrap: break-word; }
th, td { border: 1px solid var(--border); padding: 5px 7px; text-align: left; vertical-align: top; color: var(--text); }
th { background: var(--surface); font-weight: 600; color: var(--text); }
blockquote { border-left: 3px solid #10b981; margin: 7px 0; padding: 4px 10px; color: var(--muted); background: var(--surface); }
.callout { border-radius: 6px; padding: 9px 12px; margin: 9px 0; page-break-inside: avoid; break-inside: avoid; border: 1px solid; }
.callout-label { font-size: 7.2pt; font-weight: 700; letter-spacing: 0.08em; margin-bottom: 2px; }
.callout-body { font-size: 8.6pt; }
.callout-note { background: rgba(59,130,246,0.12); border-color: #3b82f6; color: var(--text); }
.callout-caveat { background: rgba(245,158,11,0.12); border-color: #f59e0b; color: var(--text); }
.callout-warning { background: rgba(249,115,22,0.12); border-color: #f97316; color: var(--text); }
.callout-danger { background: rgba(239,68,68,0.12); border-color: #ef4444; color: var(--text); }
.formula-box { background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 8px 12px; margin: 8px 0; text-align: center; page-break-inside: avoid; break-inside: avoid; }
.formula-box code { font-family: "Geist Mono", "DejaVu Sans Mono", monospace; font-size: 8.6pt; background: none; border: none; color: var(--text); }
.formula-inline { font-family: "Geist Mono", "DejaVu Sans Mono", monospace; font-size: 8.1pt; background: var(--surface); border: 1px solid var(--border); padding: 1px 4px; border-radius: 3px; color: var(--text); }
hr { border: none; border-top: 1px solid var(--border); margin: 14px 0; }
.toc-item { display: flex; justify-content: space-between; border-bottom: 1px dotted var(--border); padding: 5px 0; font-size: 9.2pt; color: var(--text); }
@media print {
  :root, html, html.dark {
    color-scheme: light !important;
    --bg: #ffffff !important;
    --surface: #f8fafc !important;
    --border: #d4d4d8 !important;
    --text: #09090b !important;
    --muted: #3f3f46 !important;
    --accent: #10b981 !important;
  }
  html, body, main, aside, .layout, .content,
  html.dark, html.dark body, html.dark main, html.dark aside, html.dark .layout, html.dark .content {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: #09090b !important;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .topbar, .sidebar, aside.sidebar, .copy-btn { display: none !important; }
  .layout, .content, main.content { display: block !important; width: 100% !important; max-width: none !important; margin: 0 !important; padding: 0 !important; }
  .reveal, .reveal.in, .tagline-reveal, .tagline-reveal span { opacity: 1 !important; transform: none !important; transition: none !important; }
  .cover, html.dark .cover {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: #09090b !important;
    border: 1px solid #d4d4d8 !important;
  }
  .cover h1, .cover .sub, .cover-box, .cover-box strong, .meta-grid, .meta-grid div, .meta-grid strong {
    color: #09090b !important;
  }
  .cover-box { background: #f8fafc !important; border-color: #cbd5e1 !important; }
  .pill { background: #dcfce7 !important; color: #166534 !important; border: 1px solid #86efac !important; }
  .vol-banner, html.dark .vol-banner {
    background: #f8fafc !important;
    background-color: #f8fafc !important;
    color: #09090b !important;
    border: 1.5px solid #cbd5e1 !important;
    border-left: 6px solid #10b981 !important;
  }
  .vol-banner .vnum { color: #047857 !important; }
  .vol-banner h1, .vol-banner p { color: #09090b !important; }
  h1, h2, h3, h4, p, li, th, td, blockquote, .toc-item, .tagline-reveal, .tagline-reveal span, strong, em, a {
    color: #09090b !important;
  }
  h1 { border-bottom-color: #d4d4d8 !important; }
  hr { border-top-color: #d4d4d8 !important; }
  .toc-item { border-bottom-color: #d4d4d8 !important; }
  table { background: #ffffff !important; color: #09090b !important; border-color: #cbd5e1 !important; }
  th, td { border-color: #cbd5e1 !important; color: #09090b !important; }
  th { background: #f1f5f9 !important; }
  td { background: #ffffff !important; }
  blockquote { background: #f8fafc !important; color: #18181b !important; border-left: 3px solid #10b981 !important; }
  .callout-label, .callout-body { color: #09090b !important; }
  .callout-note { background: #eff6ff !important; border-color: #3b82f6 !important; color: #09090b !important; }
  .callout-caveat { background: #fffbeb !important; border-color: #d97706 !important; color: #09090b !important; }
  .callout-warning { background: #fff7ed !important; border-color: #ea580c !important; color: #09090b !important; }
  .callout-danger { background: #fef2f2 !important; border-color: #dc2626 !important; color: #09090b !important; }
  .formula-box { background: #f8fafc !important; border-color: #cbd5e1 !important; color: #09090b !important; }
  code, .formula-inline { color: #09090b !important; background: #f4f4f5 !important; border-color: #d4d4d8 !important; }
  .formula-box code { color: #09090b !important; background: transparent !important; border: none !important; }
  pre, html.dark pre { background: #f8fafc !important; background-color: #f8fafc !important; color: #09090b !important; border: 1px solid #cbd5e1 !important; }
  pre code, html.dark pre code { background: transparent !important; border: none !important; color: #09090b !important; }
  .syn-kw { color: #0033b3 !important; }
  .syn-str { color: #067d17 !important; }
  .syn-cmt { color: #52525b !important; }
  .syn-num { color: #1750eb !important; }
  svg rect { fill: #f8fafc !important; }
  svg text, svg tspan { fill: #09090b !important; color: #09090b !important; }
}
"""


def main() -> None:
    sections: list[str] = []

    # Cover Page (Version 1.0 with inline vector cover illustration)
    sections.append(
        """
        <div class="cover">
          <div>
            <span class="pill">Version 1.0 • 2026 Engineering Field Guide • 5 Volumes</span>
            <h1>GenAI Engineering for Backend &amp; Systems Engineers</h1>
            <p class="sub">From OS primitives, tokenization, and local tiny models (Ollama smollm2:135m) to Hybrid RAG, MCP servers, coding agent harnesses, Go ADK multi-agent graphs, OpenTelemetry, and the December 2026 open-source vs. hyperscaler landscape.</p>
          </div>
          <div style="text-align:center; margin: 14px 0;">
            <svg viewBox="0 0 640 220" style="width:100%; max-width:520px; height:auto;" role="img" aria-label="GenAI Systems Architecture Illustration">
              <rect x="16" y="70" width="128" height="78" rx="10" fill="#0f172a" stroke="#10b981" stroke-width="2"/>
              <text x="80" y="102" text-anchor="middle" fill="#f8fafc" font-size="13" font-weight="600">Agent Harness</text>
              <text x="80" y="122" text-anchor="middle" fill="#34d399" font-size="10.5">AGENTS.md • SKILL.md</text>
              <line x1="144" y1="109" x2="188" y2="109" stroke="#10b981" stroke-width="2"/>
              <rect x="192" y="20" width="150" height="58" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-width="1.8"/>
              <text x="267" y="45" text-anchor="middle" fill="#f8fafc" font-size="12" font-weight="600">Search Docs (RAG)</text>
              <text x="267" y="63" text-anchor="middle" fill="#7dd3fc" font-size="10">BM25 + Embeddings + RRF</text>
              <rect x="192" y="92" width="150" height="58" rx="9" fill="#0f172a" stroke="#a78bfa" stroke-width="1.8"/>
              <text x="267" y="117" text-anchor="middle" fill="#f8fafc" font-size="12" font-weight="600">MCP Server (Go)</text>
              <text x="267" y="135" text-anchor="middle" fill="#c4b5fd" font-size="10">JSON-RPC 2.0 • HMAC</text>
              <rect x="192" y="164" width="150" height="44" rx="9" fill="#0f172a" stroke="#f59e0b" stroke-width="1.8"/>
              <text x="267" y="191" text-anchor="middle" fill="#fde68a" font-size="11.5" font-weight="600">Evals &amp; OTel Traces</text>
              <line x1="342" y1="49" x2="404" y2="92" stroke="#64748b" stroke-width="1.6"/>
              <line x1="342" y1="121" x2="404" y2="112" stroke="#64748b" stroke-width="1.6"/>
              <line x1="342" y1="186" x2="404" y2="132" stroke="#64748b" stroke-width="1.6"/>
              <rect x="408" y="60" width="210" height="98" rx="12" fill="#064e3b" stroke="#10b981" stroke-width="2.2"/>
              <text x="513" y="96" text-anchor="middle" fill="#ecfdf5" font-size="14" font-weight="700">Reasoning &amp; SLMs</text>
              <text x="513" y="118" text-anchor="middle" fill="#a7f3d0" font-size="11">gemini-3.5-flash • gemma-4</text>
              <text x="513" y="138" text-anchor="middle" fill="#6ee7b7" font-size="10.5">Ollama smollm2:135m (local)</text>
            </svg>
          </div>
          <div class="cover-box">
            <strong>WHAT THIS BOOK COVERS</strong><br/>
            Every production GenAI system maps directly to distributed systems primitives you already know:
            stateless reasoning CPUs, bounded RAM context windows, search indexes before answering (RAG),
            JSON-RPC 2.0 syscalls (MCP), HMAC code-level guardrails, and OpenTelemetry tracing.
          </div>
          <div class="meta-grid">
            <div><strong>Author &amp; Curator</strong><br/>Ramu Mangalarapu</div>
            <div><strong>Edition</strong><br/>Version 1.0 (December 2026) • CC BY-NC-SA 4.0</div>
          </div>
        </div>
        """
    )

    # About & Disclaimer
    sections.append(
        """
        <div class="page-break">
          <h1>About the Author</h1>
          <p><strong>Ramu Mangalarapu</strong> — Senior SDE, Platform Engineering (8+ years in IT since Dec 6, 2018). Golang, Kubernetes, Linux internals, observability (OpenTelemetry, Prometheus, Grafana, eBPF), and Agentic AI (Google ADK, MCP, Microsoft Copilot Studio).</p>
          <p>Over the past eight years across financial services, retail checkout, enterprise cloud, and edge environments, Ramu has designed high-throughput REST/gRPC APIs, IAM systems, custom Kubernetes operators, and cloud-native telemetry pipelines. Currently, he focuses on internal developer platforms, cloud dev environments, and GenAI-assisted SRE triage workflows using the Google ADK Go SDK, Model Context Protocol (MCP), and Microsoft Copilot Studio.</p>
          <table>
            <thead><tr><th>Role / Era</th><th>Focus &amp; Highlights</th></tr></thead>
            <tbody>
              <tr><td><strong>UBS</strong><br/>(Current)</td><td>Internal Developer Platform (IDP) on Kubernetes with Go microservices, custom operators, TypeScript, Azure Cosmos DB / Event Hub / Redis, LGTM observability, pprof &amp; K6 tuning, and GenAI-assisted SRE triage (Google ADK Go SDK &amp; Microsoft Copilot Studio).</td></tr>
              <tr><td><strong>HPE / OpsRamp</strong></td><td>Kubernetes-native telemetry, Go REST/gRPC services, Docker/containerization, and enterprise observability workflows.</td></tr>
              <tr><td><strong>NCR Voyix</strong><br/>(Oct 2021)</td><td>Cloud-native Go IAM microservice supporting high-throughput authentication across distributed retail edge nodes (OAuth 2.0, OIDC, JWT, SAML, RBAC, MQTT, PostgreSQL, Redis, CouchDB, GCP/Helm). Submitted multiple invention disclosures advancing through internal innovation review stages.</td></tr>
              <tr><td><strong>TCS</strong><br/>(Dec 2018)</td><td>Go REST/gRPC services for leading networking and semiconductor clients, organizational SSO (OAuth 2.0, OIDC, SAML), PostgreSQL, concurrent goroutine log processing, and Docker/Kubernetes deployments.</td></tr>
            </tbody>
          </table>
          <p>Outside work, Ramu writes technical deep dives on Go, Linux, distributed systems, and GenAI, holds the CNCF KCNA certification (2024), and builds independent side projects.</p>
          <div style="display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 16px;">
            <a href="https://github.com/developer1622" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:8pt;text-decoration:none;"><svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z"/></svg>GitHub</a>
            <a href="https://linkedin.com/in/ramu-mangalarapu" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:8pt;text-decoration:none;"><svg width="12" height="12" viewBox="0 0 24 24" fill="#0a66c2"><path d="M19 0H5a5 5 0 00-5 5v14a5 5 0 005 5h14a5 5 0 005-5V5a5 5 0 00-5-5zM8 19H5V8h3v11zM6.5 6.732c-.966 0-1.75-.79-1.75-1.764s.784-1.764 1.75-1.764 1.75.79 1.75 1.764-.783 1.764-1.75 1.764zM20 19h-3v-5.604c0-3.368-4-3.113-4 0V19h-3V8h3v1.765c1.396-2.586 7-2.777 7 2.476V19z"/></svg>LinkedIn</a>
            <a href="https://medium.com/@ramu.mangalarapu1622" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:8pt;text-decoration:none;"><svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M13.54 12a6.8 6.8 0 01-6.77 6.82A6.8 6.8 0 010 12a6.8 6.8 0 016.77-6.82A6.8 6.8 0 0113.54 12zM20.96 12c0 3.54-1.51 6.42-3.38 6.42-1.87 0-3.39-2.88-3.39-6.42s1.52-6.42 3.39-6.42 3.38 2.88 3.38 6.42M24 12c0 3.17-.53 5.75-1.19 5.75-.66 0-1.19-2.58-1.19-5.75s.53-5.75 1.19-5.75C23.47 6.25 24 8.83 24 12z"/></svg>Medium</a>
            <a href="https://vishvakosha.com" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:8pt;text-decoration:none;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 014 10 15.3 15.3 0 01-4 10 15.3 15.3 0 01-4-10 15.3 15.3 0 014-10z"/></svg>vishvakosha.com</a>
            <a href="https://drishtiscope.com" style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:8pt;text-decoration:none;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2"><circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/></svg>drishtiscope.com</a>
          </div>
          <h2>Safe Use Notice</h2>
          <p>Written for backend, platform, SRE, and full-stack developers who already understand HTTP/gRPC, SQL indexes, concurrency, and Linux processes, and want a clear, hype-free path into production GenAI engineering using official Google SDKs, Go, Python, and local open-weight models.</p>
          <h2>Legal Notice, Disclaimer &amp; Limitation of Liability</h2>
          <p><strong>Independent personal work.</strong> This guide is an independent, non-commercial educational publication authored and curated by Ramu Mangalarapu strictly in his personal capacity. The views, opinions, architecture sketches, and code examples expressed here are solely the author's own and do <strong>not</strong> represent the views, policies, endorsements, or official documentation of any current, previous, or future employer, client, organization, vendor, open-source foundation, or university.</p>
          <div class="callout callout-note">
            <div class="callout-label">NO WARRANTY &amp; NO LIABILITY</div>
            <div class="callout-body">All text, diagrams, commands, and Go/Python/SQL examples are provided <strong>"AS IS"</strong> without warranty of any kind, express or implied, including fitness for a particular purpose, accuracy, security, or completeness. To the maximum extent permitted by law, neither the author nor any current, previous, or future employer, client, organization, or university shall be held liable for any direct, indirect, incidental, special, consequential, or punitive damages (including outages, data loss, security incidents, cloud billing charges, or financial loss) arising from the use of this guide or its accompanying repositories.</div>
          </div>
          <div class="callout callout-caveat">
            <div class="callout-label">NO CONFIDENTIAL DATA &amp; TRADEMARKS</div>
            <div class="callout-body">This publication contains zero confidential, proprietary, or trade-secret information belonging to any employer, client, or institution. All product names, cloud services, and model names (including Google, Gemini, Gemma, Vertex AI, Go, Python, Kubernetes, Docker, Ollama, Anthropic, OpenAI, AWS, Microsoft, and Adobe) are trademarks of their respective owners and are used solely for educational identification under nominative fair use. This guide is licensed under <strong>CC BY-NC-SA 4.0</strong> and is not legal, security, or compliance advice.</div>
          </div>
          <div class="callout callout-note">
            <div class="callout-label">NOTE</div>
            <div class="callout-body">All code snippets are grounded in the working multi-repo workspace (<code>svc-rag-python/</code>, <code>svc-mcp-go/</code>, <code>svc-adk-orchestrator-go/</code>, <code>svc-evals-observability-python/</code>, <code>mini-agent-go/</code>, <code>mini-agent-cli/</code>, and <code>ollama-go-guide/</code>). Full source code and runnable repos are on GitHub: <a href="https://github.com/developer1622/genai-for-software-engineers">github.com/developer1622/genai-for-software-engineers</a>.</div>
          </div>
          <div class="callout callout-warning">
            <div class="callout-label">WARNING</div>
            <div class="callout-body">Always test agent tools, shell allowlists, and MCP server policies inside isolated development environments before connecting them to production clusters or databases.</div>
          </div>
          <div class="callout callout-danger">
            <div class="callout-label">DANGER</div>
            <div class="callout-body">Never commit real API keys (such as <code>GOOGLE_API_KEY</code>) to source control, and never rely on prompt-only rules to guard mutating production operations.</div>
          </div>
          <h2>Table of Contents</h2>
        """
        + "\n".join(
            f'<div class="toc-item"><span><strong>{vnum}</strong> — {vtitle}</span><span>{path.name}</span></div>'
            for vnum, vtitle, path in VOLUMES
        )
        + "</div>"
    )

    sidebar_links = "".join(
        f'<a href="#vol-{i}"><strong>{vnum}</strong> — {vtitle}</a>'
        for i, (vnum, vtitle, _) in enumerate(VOLUMES, start=1)
    )
    vol_sections = []
    for i, (vnum, vtitle, path) in enumerate(VOLUMES, start=1):
        md = path.read_text(encoding="utf-8")
        vol_sections.append(
            f'<div id="vol-{i}" class="vol-banner reveal"><div class="vnum">{vnum}</div><h1>{html.escape(vtitle)}</h1></div>'
        )
        vol_sections.append(md_to_html(md))

    tagline_words = "Build reliable AI systems using the same distributed systems instincts you already trust.".split()
    tagline_html = '<div class="tagline-reveal" id="tagline-b11">' + " ".join(
        f'<span style="transition-delay:{idx * 55}ms">{html.escape(w)}</span>'
        for idx, w in enumerate(tagline_words)
    ) + "</div>"

    full_html = (
        "<!doctype html><html class='dark'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>GenAI Engineering for Backend Engineers</title>"
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link href="https://fonts.googleapis.com/css2?family=Geist+Mono:wght@400;500;600&family=Geist:wght@400;500;600;700&display=swap" rel="stylesheet">'
        f"<style>{CSS}</style></head><body>"
        '<header class="topbar"><div class="brand">GenAI Engineering — 5-Volume Field Guide</div>'
        '<div class="actions">'
        '<button class="btn" onclick="document.documentElement.classList.toggle(\'dark\')">Toggle Theme</button>'
        '<button class="btn btn-primary" onclick="exportPdf()">Export A4 PDF</button>'
        '</div></header>'
        '<div class="layout">'
        f'<aside class="sidebar"><div class="slabel">Volumes</div>{sidebar_links}</aside>'
        '<main class="content">'
        + "\n".join(sections[:2])
        + tagline_html
        + "\n".join(vol_sections)
        + '</main></div>'
        "<script>"
        "var wasDarkBeforePrint=false;"
        "function forceLightForPrint(){if(document.documentElement.classList.contains('dark')){wasDarkBeforePrint=true;document.documentElement.classList.remove('dark');}}"
        "function restoreThemeAfterPrint(){if(wasDarkBeforePrint){document.documentElement.classList.add('dark');wasDarkBeforePrint=false;}}"
        "window.addEventListener('beforeprint',forceLightForPrint);"
        "window.addEventListener('afterprint',restoreThemeAfterPrint);"
        "function exportPdf(){forceLightForPrint();void document.documentElement.offsetHeight;window.print();}"
        "function copyCode(btn){var code=btn.nextElementSibling.innerText;navigator.clipboard.writeText(code).then(function(){var t=btn.innerText;btn.innerText='Copied';setTimeout(function(){btn.innerText=t;},1200);});}"
        "var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target);}});},{threshold:0.12});"
        "document.querySelectorAll('.reveal,.tagline-reveal').forEach(function(el){io.observe(el);});"
        "</script>"
        + "</body></html>"
    )
    out_html = BOOK_DIR / "GenAI-Engineering-for-Backend-Engineers-A4.html"
    out_html.write_text(full_html, encoding="utf-8")
    print(f"Wrote {out_html} ({len(full_html):,} bytes)")


if __name__ == "__main__":
    main()
