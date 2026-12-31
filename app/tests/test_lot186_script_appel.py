"""Lot 186 (31/12, validé par Thérèse) — script d'appel des commerciaux d'Immo100 réécrit : « l'annuaire des agences
immobilières de proximité » partout, présentation courte qui finit par une question ouverte, conclusion en deux répliques."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_script_coherent():
    sa = (ROOT / "static/superadmin/index.html").read_text(encoding="utf-8")
    script = sa.split("const CALL_SCRIPT_STEPS")[1].split("function callObjectionsHtml")[0]
    assert "Je suis bien à l'agence ${esc(c.agency.name)} ?".lower() in script.lower()
    assert "l'annuaire des agences immobilières de proximité" in script
    assert "agences de quartier" not in script and "agences immobilières de ${" not in script
    assert "Votre fiche est déjà en ligne chez Immo100, mais elle ne montre que les informations publiques" in script
    assert 'return t + " Qu\'en pensez-vous ?";' in script
    assert "rien à perdre" not in script and "on le fait maintenant ?" not in script
    assert "Si c'est oui" in script and "Si l'agence hésite" in script and "Merci, et bonne journée." in script
    assert 'callAnswers.where === "portails"' in script and 'callAnswers.where === "bouche"' in script
    lines = " ".join(l for l in script.split("\n") if "call-line" in l or l.strip().startswith(("let t", "t +=", "if (")))
    for banned in ("la première", "aucune", "agent commercial"):
        assert banned not in lines.lower(), banned
