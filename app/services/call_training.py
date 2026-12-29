"""
Lot 176 (29/12, maquette « Lot W » validée par Thérèse) — mode entraînement de « Immo100 · Appels » : Bob joue un
gérant d'agence (agence fictive), puis fait un retour sur l'appel. Rien n'est enregistré : ni file, ni chiffres, ni
historique ; le texte n'est envoyé qu'au modèle d'IA, le temps de la réponse.
"""
import json
import re

PERSONAS = {
    "PRESSE": ("Gérant pressé", "Tu es pressé : tu réponds en une phrase, tu demandes vite « c'est pour quoi ? », tu raccroches "
               "poliment si on ne va pas à l'essentiel en 30 secondes."),
    "SCEPTIQUE": ("Gérant sceptique", "Tu es sceptique : « on est déjà sur SeLoger », « encore un annuaire », « c'est quoi le "
                  "piège ? ». Tu te laisses convaincre seulement par des arguments précis et honnêtes."),
    "FILTRE": ("Assistante qui filtre", "Tu es l'assistante de l'agence : tu filtres les appels commerciaux, tu proposes de "
               "transmettre un message ou de recevoir un e-mail, et tu ne passes le gérant qu'à un appel clair et poli."),
    "IA": ("Gérant curieux de l'IA", "Tu es intéressé mais prudent : tu poses des questions sur l'IA (« mes clients vont-ils le "
           "savoir ? », « elle va dire des bêtises ? ») et sur ce qui est gratuit ou payant."),
}
MAX_TURNS, MAX_CHARS = 30, 600
ROLE = ("Tu joues, pour l'entraînement d'un commercial d'Immo100 (l'annuaire des agences immobilières), le rôle suivant, "
        "au téléphone, dans une agence immobilière fictive : « Agence des Pentes », Lyon 1er. {persona} Réponds en français, "
        "comme à l'oral : une à trois phrases courtes, sans mise en forme. Ne sors jamais du rôle, ne donne aucun conseil. "
        "Si le commercial dit au revoir ou si tu raccroches, termine par « (raccroche) ».")
COACH = ("Tu es un formateur en prospection téléphonique B2B. Voici un appel d'entraînement d'un commercial d'Immo100 vers une "
         "agence immobilière. Évalue-le sur ces points : présentation (nom, Immo100, origine du numéro) ; permission demandée ; "
         "question posée avant de présenter ; présentation centrée sur ce que l'agence gagne ; objection traitée brièvement ; "
         "conclusion avec une action (lien, rappel) ; aucune promesse chiffrée, aucun prix, aucun chiffre inventé ; refus "
         "respecté sans insister. Réponds seulement en JSON : {\"points\": [{\"label\": \"…\", \"ok\": true|false}], "
         "\"conseil\": \"une ou deux phrases concrètes\"}. Libellés courts, en français, au plus 6 points.")


def _transcript(messages: list[dict]) -> str:
    who = {"me": "Commercial", "them": "Agence"}
    return "\n".join(f"{who.get(m.get('role'), 'Commercial')} : {str(m.get('text') or '')[:MAX_CHARS]}" for m in messages[-MAX_TURNS:])


def _text(response: dict) -> str:
    return "".join(b.get("text", "") for b in (response or {}).get("content", []) if b.get("type") == "text").strip()


def check(persona: str, messages: list[dict]) -> None:
    if persona not in PERSONAS:
        raise ValueError("Choisissez un interlocuteur.")
    if len(messages) > MAX_TURNS:
        raise ValueError("L'appel d'entraînement est trop long : terminez-le et voyez le retour.")


async def reply(llm, persona: str, messages: list[dict]) -> str:
    check(persona, messages)
    history = [{"role": "user" if m.get("role") == "me" else "assistant", "content": str(m.get("text") or "")[:MAX_CHARS]}
               for m in messages[-MAX_TURNS:] if str(m.get("text") or "").strip()]
    if not history or history[0]["role"] != "user":
        history.insert(0, {"role": "user", "content": "(le téléphone sonne)"})
    merged = []
    for m in history:  # deux messages de suite du même côté : fusionnés (exigence des modèles)
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n" + m["content"]
        else:
            merged.append(dict(m))
    if merged[-1]["role"] != "user":
        merged.append({"role": "user", "content": "(silence)"})
    out = _text(await llm.create_message(system=ROLE.format(persona=PERSONAS[persona][1]), messages=merged, tools=[],
                                         max_tokens=200))
    return out[:MAX_CHARS] or "Allô ?"


async def feedback(llm, persona: str, messages: list[dict]) -> dict:
    check(persona, messages)
    if not any(m.get("role") == "me" for m in messages):
        raise ValueError("Dites d'abord quelque chose à votre interlocuteur.")
    raw = _text(await llm.create_message(system=COACH, messages=[{"role": "user", "content": _transcript(messages)}],
                                         tools=[], max_tokens=500))
    match = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        data = {}
    points = [{"label": str(p.get("label", ""))[:90], "ok": bool(p.get("ok"))}
              for p in (data.get("points") or []) if isinstance(p, dict) and p.get("label")][:6]
    advice = str(data.get("conseil") or "").strip()[:400]
    if not points and not advice:
        advice = "Retour indisponible pour cet appel : réessayez."
    return {"points": points, "advice": advice}
