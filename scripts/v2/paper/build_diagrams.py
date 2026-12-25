"""Fill the labels of the hand-drawn diagrams and export them (task S5.3).

The drawings are native SVG templates in ``paper/iscience/figures/src``. This script only inserts the
English or Chinese labels and prints the result to PDF (and PNG for the graphical abstract) with a
locally installed Chromium-based browser, so the shapes stay editable and the text stays text.

    python scripts/v2/paper/build_diagrams.py --browser "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "paper/iscience/figures/src"
OUT = ROOT / "paper/iscience/figures"
BROWSERS = (
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
)


def fill(template: str, labels: dict[str, str]) -> str:
    keys = set(re.findall(r"\{\{(\w+)\}\}", template))
    missing = keys - set(labels)
    if missing:
        raise KeyError(f"labels missing: {sorted(missing)}")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: labels[m.group(1)], template)


def size(svg: str) -> tuple[float, float]:
    w, h = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups()
    return float(w), float(h)


def run(browser: str, args: list[str]) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars", f"--user-data-dir={prof}", *args]
        subprocess.run(cmd, check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def export(browser: str, svg: str, stem: Path, png_px: int | None = None) -> None:
    w, h = size(svg)
    body = re.sub(r'width="[\d.]+pt" height="[\d.]+pt"', f'width="{w}pt" height="{h}pt" style="display:block"', svg, count=1)
    page = f"<!doctype html><meta charset='utf-8'><style>@page{{size:{w}pt {h}pt;margin:0}}html,body{{margin:0;padding:0;background:#fff}}</style>{body}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        html = Path(tmp) / "page.html"
        html.write_text(page, encoding="utf-8")
        pdf = Path(tmp) / "page.pdf"
        run(browser, ["--no-pdf-header-footer", f"--print-to-pdf={pdf}", html.as_uri()])
        shutil.copyfile(pdf, stem.with_suffix(".pdf"))
        if png_px:
            px = png_px
            body2 = re.sub(r'width="[\d.]+pt" height="[\d.]+pt"', f'width="{px}px" height="{px}px" style="display:block"', svg, count=1)
            html.write_text(f"<!doctype html><meta charset='utf-8'><style>html,body{{margin:0;padding:0;background:#fff}}</style>{body2}", encoding="utf-8")
            png = Path(tmp) / "page.png"
            run(browser, [f"--window-size={px},{px}", "--force-device-scale-factor=1", f"--screenshot={png}", html.as_uri()])
            with Image.open(png) as im:  # the journal asks for 1200 x 1200 pixels at 300 dpi
                im.convert("RGB").save(stem.with_suffix(".png"), dpi=(300, 300))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default=next((b for b in BROWSERS if Path(b).exists()), None))
    ap.add_argument("--only", nargs="*", default=None)
    a = ap.parse_args()
    labels = json.loads((SRC / "labels.json").read_text(encoding="utf-8"))
    for tpl in sorted(SRC.glob("*.template.svg")):
        name = tpl.name.removesuffix(".template.svg")
        if a.only and name not in a.only:
            continue
        for lang in ("en", "zh"):
            svg = fill(tpl.read_text(encoding="utf-8"), labels[lang])
            stem = OUT / lang / name
            stem.parent.mkdir(parents=True, exist_ok=True)
            stem.with_suffix(".svg").write_text(svg, encoding="utf-8", newline="\n")
            if a.browser:
                export(a.browser, svg, stem, png_px=1200 if name == "GraphicalAbstract" else None)
            print("saved", lang, name)


if __name__ == "__main__":
    main()
