"""Descarga un corpus inicial liviano sobre la tensión de Hubble a data/docs/.

- Por cada arXiv ID: título, autores, fecha y abstract → un .md pequeño.
- Para FULL_HTML: además el paper completo en HTML (solo existe para papers recientes).

Uso:  python data/fetch_sample_corpus.py   →   aws s3 sync data/docs s3://<bucket>/docs/
Solo usa la biblioteca estándar.
"""

from __future__ import annotations

import html
import re
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).parent / "docs"
UA = {"User-Agent": "astro-agent-mvp/0.1 (research prototype)"}

PAPERS = [
    "1807.06209",  # Planck 2018: parámetros cosmológicos (lado CMB / universo temprano)
    "2112.04510",  # SH0ES 2022: medición con Cefeidas (lado escalera de distancias)
    "2408.06153",  # CCHP 2024: JWST con TRGB/JAGB
    "2408.11770",  # SH0ES 2024: JWST valida las distancias de HST
    "2103.01183",  # Review: el estado de la tensión de Hubble
    "2404.03002",  # DESI 2024: BAO y restricciones cosmológicas
]
FULL_HTML = ["2408.06153"]


def get(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="ignore")


def meta(page: str, name: str) -> list[str]:
    return [html.unescape(m) for m in re.findall(rf'<meta name="{name}" content="([^"]*)"', page)]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for arxiv_id in PAPERS:
        page = get(f"https://arxiv.org/abs/{arxiv_id}")
        title = (meta(page, "citation_title") or ["(sin título)"])[0]
        authors = meta(page, "citation_author")
        date = (meta(page, "citation_date") or [""])[0]
        abstract = (meta(page, "citation_abstract") or [""])[0]
        shown = ", ".join(authors[:6]) + (" et al." if len(authors) > 6 else "")

        (OUT / f"arxiv-{arxiv_id}.md").write_text(
            f"# {title}\n\narXiv:{arxiv_id}\nAutores: {shown}\nFecha: {date}\n"
            f"URL: https://arxiv.org/abs/{arxiv_id}\n\n## Abstract\n\n{abstract}\n",
            encoding="utf-8",
        )
        print(f"abstract  {arxiv_id}  {date[:4]}  {title[:80]}")

        if arxiv_id in FULL_HTML:
            (OUT / f"arxiv-{arxiv_id}-full.html").write_text(get(f"https://arxiv.org/html/{arxiv_id}"), encoding="utf-8")
            print(f"completo  {arxiv_id}  (HTML)")
        time.sleep(1)  # cortesía con arXiv


if __name__ == "__main__":
    main()
