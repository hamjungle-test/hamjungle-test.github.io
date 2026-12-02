#!/usr/bin/env python3
"""Legacy JSON-based bibliography builder, separate from the YAML-based CLI.

The current workflow uses ``jungle build`` and templates/references.html.
This standalone script reads website/data/references.json instead.

Usage from the repository root:
    python3 website/build_references.py
"""

import html
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
JSON_PATH = HERE / "data" / "references.json"
OUT_PATH = HERE / "references.html"

# ── Static nav (identical across all pages) ──────────────────────────────────
NAV = """\
<nav class="site-nav">
  <div class="nav-inner">
    <a href="index.html" class="nav-logo">The Hamiltonian <span>Jungle</span></a>
    <ul class="nav-links">
      <li><a href="index.html">Home</a></li>
      <li class="nav-dropdown">
        <button aria-haspopup="true">Models <span class="dropdown-caret">▾</span></button>
        <ul class="nav-dropdown-menu">
          <li><a href="2-local-pauli.html">2-Local Pauli</a></li>
          <li><a href="k-local.html">k-Local</a></li>
          <li><a href="3-local.html">3-Local</a></li>
          <li><a href="stoquastic.html">Stoquastic</a></li>
          <li><a href="commuting.html">Commuting</a></li>
          <li><a href="ising.html">Ising</a></li>
          <li><a href="heisenberg.html">Heisenberg</a></li>
          <li><a href="fermi-hubbard.html">Fermi-Hubbard</a></li>
          <li><a href="bose-hubbard.html">Bose-Hubbard</a></li>
          <li><a href="qudit.html">Qudit</a></li>
          <li><a href="weakly-interacting.html">Weakly Interacting</a></li>
          <li><a href="electronic-structure.html">Electronic Structure</a></li>
        </ul>
      </li>
      <li><a href="glossary.html">Glossary</a></li>
      <li><a href="references.html" class="active">References</a></li>
      <li><a href="about.html">About</a></li>
    </ul>
  </div>
</nav>"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def is_stub(entry: dict) -> bool:
    """Recognise both explicit stub flags and the older note convention."""
    return entry.get("stub") is True or "stub:true" in entry.get("notes", "").lower()


def venue_line(entry: dict) -> str:
    """Return a human-readable venue + year string."""
    venue = (entry.get("venue") or "").strip()
    venue_type = entry.get("venue_type") or ""
    year = entry.get("year") or ""
    if venue_type == "preprint" and venue.lower() in ("arxiv", "arxiv.org"):
        return f"arXiv preprint, {year}"
    return f"{venue}, {year}"


def arxiv_link(arxiv_str: str) -> str:
    """'arXiv:1234.5678' → HTML anchor."""
    arxiv_id = re.sub(r"(?i)^arxiv:", "", arxiv_str).strip()
    url = f"https://arxiv.org/abs/{html.escape(arxiv_id)}"
    return f'<a href="{url}">arXiv:{html.escape(arxiv_id)}</a>'


def render_entry(entry: dict) -> str:
    """Render one bibliography entry, escaping text before inserting it in HTML."""
    reference_id = entry["id"]
    # Preserve the anchor convention used by this site's reference links.
    html_id = re.sub(r"[^A-Za-z0-9_\-]", "", reference_id)

    stub = is_stub(entry)
    authors = ", ".join(entry.get("authors") or [])
    title = entry.get("title") or ""
    venue = venue_line(entry)

    # ref-key: show stub badge when needed
    if stub:
        key_inner = f'{html.escape(reference_id)} <span class="ref-stub-badge">stub</span>'
    else:
        key_inner = html.escape(reference_id)

    # Build link list: arXiv first, then DOI
    links = []
    arxiv_field = entry.get("arxiv")
    url_field = entry.get("url") or ""

    if arxiv_field:
        links.append(arxiv_link(arxiv_field))
    if url_field and "doi.org" in url_field:
        links.append(f'<a href="{html.escape(url_field)}">DOI</a>')

    links_html = ""
    if links:
        links_html = f'\n      <div class="ref-links">{" ".join(links)}</div>'

    return (
        f'  <div id="{html_id}" class="ref-entry">\n'
        f'    <div class="ref-key">{key_inner}</div>\n'
        f'    <div class="ref-body">\n'
        f'      <div class="ref-authors">{html.escape(authors)}</div>\n'
        f'      <div class="ref-title">{html.escape(title)}</div>\n'
        f'      <div class="ref-venue">{html.escape(venue)}</div>'
        f'{links_html}\n'
        f'    </div>\n'
        f'  </div>'
    )


# ── Main ──────────────────────────────────────────────────────────────────────

def build() -> None:
    """Read the legacy JSON catalogue and replace its references.html page."""
    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    references = data["references"]

    # Alphabetical order by id (case-insensitive)
    references.sort(key=lambda reference: reference["id"].casefold())

    entries_html = "\n\n".join(render_entry(reference) for reference in references)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>References \u2014 The Hamiltonian Jungle</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
  <link rel="stylesheet" href="media/style/main.css">
  <link rel="icon" href="media/graphics/favicon.ico"/>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
   ></script>
  <script defer src="media/scripts/main.js"></script>
</head>
<body>
{NAV}

<div class="page-wrap">
  <div class="page-header">
    <h1>References</h1>
    <p class="subtitle">Full bibliography for all results in the catalogue. Entries marked <span class="ref-stub-badge">stub</span> need their bibliographic details filled in.</p>
  </div>

{entries_html}

</div><!-- .page-wrap -->
</body>
</html>
"""
    OUT_PATH.write_text(page, encoding="utf-8")
    print(f"Written {OUT_PATH}  ({len(references)} entries)")


if __name__ == "__main__":
    build()
