#!/usr/bin/env python3
"""Checks for the manuscript in English and Chinese (task S5.3).

    python scripts/v2/paper/check_manuscript.py            # all checks, exit code 1 on failure
    python scripts/v2/paper/check_manuscript.py --report   # also print the readability table

1. Every claim of ``claims.py`` is recomputed from the data table and must occur word for word in both versions.
2. Journal limits: title, summary, keywords, highlights, headings of the methods, no internal codes.
3. Supplement items are cited in ascending order, exist, and are all cited.
4. Citation keys exist in ``references.bib``.
5. Both versions have the same paragraphs, and each pair carries the same numbers, citations and cross-references.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.v2.paper import claims as C  # noqa: E402

PAPER = ROOT / "paper" / "iscience"
MAIN = {"en": PAPER / "main.tex", "zh": PAPER / "main_zh.tex"}
SUPP = {"en": PAPER / "supplement.tex", "zh": PAPER / "supplement_zh.tex"}
HIGH = {"en": PAPER / "highlights.txt", "zh": PAPER / "highlights_zh.txt"}

# Internal names of the project that a reader cannot know, and claims the evidence does not carry.
FORBIDDEN = [
    r"\bF[0-6][ab]?\b(?!\w)", r"F6\\?_M3", r"\bLayer[ ~][AB]\b", r"\bS\d\.\d[a-c]?\b", r"\bGate\b", r"viol\\?_", r"results\\?_summary", r"src/", r"scripts/", r"\.py\b",
    r"\bTMYx?\\?_", r"\bnovel", r"\bfirst time\b", r"\bunprecedented\b", r"\bguarantee", r"\bprove[sd]?\b(?! optim)", r"\bstate-of-the-art\b", r"首次", r"首创", r"硬约束", r"保证安全", r"速率上限",
]
FORBIDDEN_OK = [r"proven maxima", r"proven optimum"]


def strip_comments(t: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", t)


def body(t: str) -> str:
    return strip_comments(t).split(r"\begin{document}", 1)[1].split(r"\bibliography{", 1)[0]


def expand(t: str) -> str:
    """Replace the small set of macros by readable text."""
    t = re.sub(r"\\fig\[([A-Z])\]\{(\d)\}", r"Figure \2\1", t)
    t = re.sub(r"\\fig\{(\d)\}", r"Figure \1", t)
    t = re.sub(r"\\tab\{(\d)\}", r"Table \1", t)
    t = t.replace(r"\degC{}", " °C").replace(r"\degC", " °C").replace(r"\kwh{}", "kWh/m2").replace(r"\kwh", "kWh/m2")
    return t


def plain(t: str, keep_cites: bool = False) -> str:
    t = expand(t)
    if not keep_cites:
        t = re.sub(r"\\cite\{[^}]*\}", "", t)
    t = re.sub(r"\\begin\{equation\*\}.*?\\end\{equation\*\}", " ", t, flags=re.S)
    t = re.sub(r"\\(?:input|includegraphics|hypertarget|setlength|vspace|url)(?:\[[^\]]*\])?\{[^}]*\}(?:\{[^}]*\})?", " ", t)
    t = re.sub(r"\\(?:textbf|textit|emph|todo)\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"\\(?:begin|end)\{[^}]*\}|\\item|\\clearpage|\\noindent|\\maketitle", " ", t)
    t = t.replace(r"\%", "%").replace(r"\,", " ").replace("~", " ").replace(r"\'i", "í").replace("$-$", "-")
    t = re.sub(r"\$\\pm\$?", "±", t)
    t = re.sub(r"[ \t\n]+", " ", t)
    return t.strip()


def compact(t: str, lang: str) -> str:
    """Readable text for the comparison with the claims; Chinese text without spaces next to Chinese characters."""
    t = plain(t)
    if lang == "zh":
        t = re.sub(r"Figure (S?\d)", r"图 \1", re.sub(r"Table (S?\d)", r"表 \1", t))
        t = re.sub(r"\s*([\u3000-\u303f\u4e00-\u9fff\uff00-\uffef])\s*", r"\1", t)
    return t


def sections(t: str) -> list[tuple[str, str]]:
    """[(heading path, latex text)] in document order."""
    out, cur, pos = [], "FRONT", 0
    top = ""
    for m in re.finditer(r"\\(section|subsection|subsubsection)\*\{((?:[^{}]|\{[^{}]*\})*)\}", t):
        out.append((cur, t[pos:m.start()]))
        cur = m.group(2)
        if m.group(1) == "section":
            top = cur
        else:
            cur = f"{top} / {cur}"
        pos = m.end()
    out.append((cur, t[pos:]))
    return out


def paragraphs(sec: str) -> list[str]:
    sec = re.sub(r"\\item\b", "\n\n\\\\item", sec)
    # Equations belong to the paragraph around them.
    sec = re.sub(r"\n\s*\n(?=\\begin\{equation)", "\n", sec)
    return [p for p in (q.strip() for q in re.split(r"\n\s*\n", sec)) if p and plain(p, True) not in ("", "[2pt]")]


NUM = re.compile(r"(?<![A-Za-z\d.])[-−]?\d[\d,]*(?:\.\d+)?")


def numbers(p: str) -> list[str]:
    t = plain(p)
    t = re.sub(r"\\hyperlink\{\w+\}", "", t)
    t = t.replace("--", " ").replace("–", " ").replace("−", "-").replace("$", "")
    t = re.sub(r"(?:Figures?|Tables?|图|表)\s*S?\d+[A-Z]?(?:\s*(?:and|和|、|--|至| )\s*S\d+)*", " ", t)
    t = re.sub(r"SSP\d-\d\.\d|CMIP6|EN \d+|62\.1|Guideline 14|准则 14|A1", " ", t)
    # The two languages count large numbers in different units.
    t = re.sub(r"(\d+(?:\.\d+)?) million", lambda m: f"{float(m.group(1)) * 1e6:.0f}", t)
    t = re.sub(r"(\d+(?:\.\d+)?) ?万", lambda m: f"{float(m.group(1)) * 1e4:.0f}", t)
    return sorted(x.replace(",", "").lstrip("+") for x in NUM.findall(t))


def refs(p: str) -> list[str]:
    t = plain(p)
    got = []
    for kind, tail in re.findall(r"(Figures?|Tables?|图|表)\s*(S?\d+[A-Z]?(?:\s*(?:and|和|、|--|至)\s*S?\d+[A-Z]?)*)", t):
        k = "F" if kind.startswith(("Fig", "图")) else "T"
        ends = re.findall(r"S?\d+[A-Z]?|--|至", tail)
        got += [k + e for e in ends if e not in ("--", "至")]
    return sorted(got)


def cites(p: str) -> list[str]:
    return sorted(k.strip() for c in re.findall(r"\\cite\{([^}]*)\}", p) for k in c.split(","))


def split_sentences(p: str) -> list[str]:
    t = plain(p)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", t)
    return [x for x in parts if len(x.split()) > 2]


def readability(lang_en: str) -> list[str]:
    rows = []
    total = 0
    for name, sec in sections(body(lang_en)):
        if name == "FRONT" or "resources table" in name:
            continue
        L, w, n = [], 0, 0
        for p in paragraphs(sec):
            S = split_sentences(p)
            L += [len(s.split()) for s in S]
            q = plain(p)
            w += len(q.split())
            n += len(NUM.findall(re.sub(r"(?:Figures?|Tables?) S?\d+\w?", " ", q)))
        total += w
        if L:
            rows.append(f"{name[:70]:70s} {w:5d} {statistics.mean(L):6.1f} {max(L):4d} {sum(x > 35 for x in L) / len(L):5.0%} {100 * n / max(w, 1):6.1f}")
    rows.append(f"{'TOTAL':70s} {total:5d}")
    return [f"{'section':70s} {'words':>5s} {'mean':>6s} {'max':>4s} {'>35w':>5s} {'n/100':>6s}"] + rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--langs", nargs="+", default=["en", "zh"])
    a = ap.parse_args(argv)
    bad: list[str] = []
    src = {k: v.read_text(encoding="utf-8") for k, v in MAIN.items() if k in a.langs and v.exists()}
    supp = {k: v.read_text(encoding="utf-8") for k, v in SUPP.items() if k in a.langs and v.exists()}
    for k in a.langs:
        for group in (MAIN, SUPP, HIGH):
            if not group[k].exists():
                bad.append(f"missing {group[k].name}")
    tables = {k: {p.stem: p.read_text(encoding="utf-8") for p in (PAPER / "tables" / k).glob("*.tex")} for k in a.langs}

    # 1. Claims.
    n_ok = 0
    for c in C.CLAIMS:
        for lang in src:
            txt = compact(src[lang], lang)
            snip = compact(C.fill(c, lang), lang)
            hit = txt.count(snip)
            want = c.get("count", 1)
            if hit < want:
                bad.append(f"claim {c['id']} not found in {lang}: {snip}")
            else:
                n_ok += 1

    # 2. Journal limits and wording.
    en = src.get("en")
    if en:
        title = re.search(r"\\title\{(.*?)\}", en).group(1)
        if len(title) > 145:
            bad.append(f"title has {len(title)} characters")
        secs = dict(sections(body(en)))
        words = len(plain(secs["SUMMARY"]).split())
        if words > 150:
            bad.append(f"summary has {words} words")
        if len(plain(secs["KEYWORDS"]).split(",")) > 10:
            bad.append("more than 10 keywords")
        for name in secs:
            if name.startswith("STAR METHODS / ") and len(name.split(" / ")[1]) >= 45:
                bad.append(f"methods heading too long: {name}")
        tot = sum(len(plain(s).split()) for n, s in sections(body(en)) if n != "FRONT")
        if tot > 8000:
            bad.append(f"{tot} words in total")
    if HIGH["en"].exists():
        hl = [x.strip() for x in HIGH["en"].read_text(encoding="utf-8").splitlines() if x.strip()]
        if not 3 <= len(hl) <= 4 or any(len(x) > 85 for x in hl):
            bad.append(f"highlights: {[len(x) for x in hl]}")
    for lang in src:
        blob = strip_comments(src[lang]) + strip_comments(supp.get(lang, "")) + "".join(strip_comments(v) for v in tables[lang].values())
        blob += HIGH[lang].read_text(encoding="utf-8") if HIGH[lang].exists() else ""
        blob = re.sub(r"\\(?:cite|input|includegraphics|url|bibliography)(?:\[[^\]]*\])?\{[^}]*\}", "", blob)
        for ok in FORBIDDEN_OK:
            blob = re.sub(ok, "", blob)
        for pat in FORBIDDEN:
            for m in re.finditer(pat, blob):
                bad.append(f"{lang}: wording '{blob[max(0, m.start() - 25):m.end() + 15]}'".replace("\n", " "))

    # 3. Supplement items.
    for lang in src:
        t = plain(body(src[lang]).split("MAIN FIGURE TITLES")[0].split("主图标题")[0])
        t += " " + " ".join(plain(s) for n, s in sections(body(src[lang])) if n.startswith(("STAR", "STAR 方法")))
        seen: dict[str, list[int]] = {"F": [], "T": []}
        for kind, tail in re.findall(r"(Figures?|Tables?|图|表)\s*((?:S\d+)(?:\s*(?:and|和|、|--)\s*S\d+)*)", t):
            if "--" in tail:
                continue
            for x in re.findall(r"S(\d+)", tail):
                k = "F" if kind.startswith(("Fig", "图")) else "T"
                if int(x) not in seen[k]:
                    seen[k].append(int(x))
        for k, v in seen.items():
            if v != sorted(v):
                bad.append(f"{lang}: supplement {k} first cited in the order {v}")
        n_tab = len([s for s in tables[lang] if s.startswith("TableS")])
        if sorted(seen["T"]) != list(range(1, n_tab + 1)):
            bad.append(f"{lang}: supplement tables cited {seen['T']}, files {n_tab}")
        if lang in supp:
            for i in range(1, n_tab + 1):
                if f"TableS{i}.tex" not in supp[lang]:
                    bad.append(f"{lang}: TableS{i} not in the supplement")
            nf = len(re.findall(r"\\includegraphics", supp[lang]))
            if sorted(seen["F"]) != list(range(1, nf + 1)):
                bad.append(f"{lang}: supplement figures cited {seen['F']}, present {nf}")

    # 4. Citations.
    bib = set(re.findall(r"@\w+\{([^,\s]+),", (PAPER / "references.bib").read_text(encoding="utf-8")))
    for lang in src:
        used = set(cites(src[lang])) | {k for v in tables[lang].values() for k in cites(v)}
        for k in sorted(used - bib):
            bad.append(f"{lang}: citation key {k} not in references.bib")

    # 5. Both versions side by side.
    n_par = 0
    if "en" in src and "zh" in src:
        A, B = sections(body(src["en"])), sections(body(src["zh"]))
        if len(A) != len(B):
            bad.append(f"sections: en {len(A)}, zh {len(B)}")
        for (na, sa), (nb, sb) in zip(A, B):
            pa, pb = paragraphs(sa), paragraphs(sb)
            if len(pa) != len(pb):
                bad.append(f"paragraphs differ in '{na}' / '{nb}': {len(pa)} and {len(pb)}")
                continue
            for i, (x, y) in enumerate(zip(pa, pb), 1):
                n_par += 1
                for what, fn in (("numbers", numbers), ("references", refs), ("citations", cites)):
                    u, v = fn(x), fn(y)
                    if u != v:
                        only_a = [q for q in u if u.count(q) > v.count(q)]
                        only_b = [q for q in v if v.count(q) > u.count(q)]
                        bad.append(f"{what} differ in '{na}' paragraph {i}: only en {sorted(set(only_a))}, only zh {sorted(set(only_b))}")
    if a.report and en:
        print("\n".join(readability(en)))
    print(f"claims checked: {n_ok}; paragraph pairs compared: {n_par}; problems: {len(bad)}")
    for b in bad:
        print(" -", b)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
