"""The two manuscripts agree with the result files and with each other (task S5.3)."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.v2.paper import check_manuscript, claims, paper_data

ROOT = Path(__file__).resolve().parents[1]


def test_manuscripts_pass_all_checks(capsys) -> None:
    code = check_manuscript.main([])
    assert code == 0, capsys.readouterr().out


def test_number_table_is_current() -> None:
    """The committed table of numbers is what the result files give today."""
    saved = json.loads((ROOT / "results_summary/S5.3/paper_numbers.json").read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(paper_data.build()))


def test_wrong_number_is_noticed() -> None:
    """A changed number in the text no longer matches its claim."""
    claim = next(c for c in claims.CLAIMS if c["id"] == "R2-2")
    text = check_manuscript.compact(check_manuscript.MAIN["en"].read_text(encoding="utf-8"), "en")
    snippet = check_manuscript.compact(claims.fill(claim, "en"), "en")
    assert snippet in text
    assert snippet not in text.replace("13%--36%", "13%--37%")
