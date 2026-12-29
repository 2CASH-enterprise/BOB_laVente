"""
Lot 173 b (29/12) — « Signalement introuvable » en validant une adresse e-mail dans Immo100 · Annuaire : le lot 169 avait
ajouté une seconde fonction immoDecide (décision DSA) qui masquait celle des adresses. Même défaut trouvé dans le tableau
de bord (todoAction de l'accueil masquée par celle de l'assistant ; deux copyText). Une page ne doit jamais déclarer deux
fois la même fonction : la dernière gagne en silence.
"""
import re
from collections import Counter
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
PAGES = sorted(p for p in STATIC.rglob("*.html"))


def _functions(html: str) -> list[str]:
    js = "\n".join(re.findall(r"<script(?![^>]*src)[^>]*>(.*?)</script>", html, re.S))
    return re.findall(r"^\s*(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(", js, re.M)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(STATIC)))
def test_no_function_declared_twice(page):
    twice = [n for n, c in Counter(_functions(page.read_text())).items() if c > 1]
    assert twice == [], f"{page.name} : {twice}"


def test_email_validation_and_dsa_decision_are_two_functions():
    sa = (STATIC / "superadmin/index.html").read_text()
    assert "async function immoDecide(id, action) {" in sa and "async function immoReportDecide(id) {" in sa
    assert 'onclick="immoReportDecide(${jsArg(x.id)})">Enregistrer la décision</button>' in sa
    assert "onclick=\"immoDecide(${jsArg(a.id)}, 'validate')\">Valider</button>" in sa


def test_dashboard_todo_and_copy():
    dash = (STATIC / "dashboard/index.html").read_text()
    assert "function todoAction(item) {" in dash and "function asTodoAction(mission, appointmentId) {" in dash
    assert 'onclick="asTodoAction(${jsArg(i.mission)}' in dash
    assert dash.count("function copyText(") == 1 and "`${done} copié.`" in dash
