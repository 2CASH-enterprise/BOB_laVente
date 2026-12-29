"""
Client d'appel à la WhatsApp Cloud API (section 5.1).
Isolé dans un module dédié pour rester facilement testable (mock) sans réseau réel.
"""
import hashlib
import hmac
import logging

import httpx

from app.integrations.whatsapp.formatting import to_whatsapp

from app.core.config import get_settings
from app.services import monitoring  # lot 67

settings = get_settings()

GRAPH_BASE_URL = "https://graph.facebook.com"


class MetaOAuthClient:
    """
    Section 59.6 — échange réel du code Embedded Signup contre un token, puis abonnement
    de l'app au WABA du client (section 59.5, condition pour recevoir ses webhooks).
    Isolé en classe pour rester mockable en test, même principe que les autres clients.
    """

    def __init__(self, app_id: str, app_secret: str, api_version: str | None = None):
        self.app_id = app_id
        self.app_secret = app_secret
        self.api_version = api_version or settings.whatsapp_graph_api_version

    async def exchange_code_for_token(self, code: str) -> str:
        """
        La configuration Facebook Login for Business en variation « WhatsApp Embedded
        Signup » ne délivre que des System User Access Tokens (longue durée) — un seul
        échange suffit, pas de rafraîchissement supplémentaire nécessaire.

        Lot 21 : le secret de l'app voyage dans l'adresse de cette requête (exigence Meta) ;
        une erreur est donc toujours relancée en MetaGraphError, sans l'adresse.
        """
        url = f"{GRAPH_BASE_URL}/{self.api_version}/oauth/access_token"
        params = {"client_id": self.app_id, "client_secret": self.app_secret, "code": code}
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params=params)
            _raise_for_meta(response)
            return response.json()["access_token"]

    async def subscribe_app_to_waba(self, waba_id: str, access_token: str) -> None:
        url = f"{GRAPH_BASE_URL}/{self.api_version}/{waba_id}/subscribed_apps"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, headers={"Authorization": f"Bearer {access_token}"})
            _raise_for_meta(response)

    async def list_phone_numbers(self, waba_id: str, access_token: str) -> list[dict]:
        """Lot 52 — numéros du compte WhatsApp (le parcours coexistence ne renvoie parfois que le compte)."""
        url = f"{GRAPH_BASE_URL}/{self.api_version}/{waba_id}/phone_numbers"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params={"fields": "id,display_phone_number,verified_name"},
                                        headers={"Authorization": f"Bearer {access_token}"})
            _raise_for_meta(response)
            return response.json().get("data") or []

    async def phone_number_info(self, phone_number_id: str, access_token: str) -> dict:
        """Lot 73 d — numéro affiché, nom vérifié et statut du nom chez Meta (jeton dans l'en-tête)."""
        url = f"{GRAPH_BASE_URL}/{self.api_version}/{phone_number_id}"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params={"fields": "display_phone_number,verified_name,name_status"},
                                        headers={"Authorization": f"Bearer {access_token}"})
            _raise_for_meta(response)
            return response.json() or {}

    async def profile_picture_url(self, phone_number_id: str, access_token: str) -> str | None:
        """Lot 73 e — adresse (temporaire) de la photo de profil WhatsApp Business ; None s'il n'y en a pas."""
        url = f"{GRAPH_BASE_URL}/{self.api_version}/{phone_number_id}/whatsapp_business_profile"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params={"fields": "profile_picture_url"},
                                        headers={"Authorization": f"Bearer {access_token}"})
            _raise_for_meta(response)
            data = (response.json() or {}).get("data") or [{}]
            return (data[0] or {}).get("profile_picture_url") or None

    async def download_image(self, url: str, max_bytes: int) -> tuple[bytes, str] | None:
        """Lot 73 e — télécharge l'image depuis les serveurs de Meta seulement (jamais une autre adresse)."""
        from urllib.parse import urlparse

        parsed = urlparse(url or "")
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host.endswith((".fbcdn.net", ".whatsapp.net", ".fbsbx.com")):
            return None
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return None
                kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                content = b""
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > max_bytes:
                        return None
                return content, kind

    async def request_smb_sync(self, phone_number_id: str, sync_type: str, access_token: str) -> dict:
        """
        Lot 52 — coexistence : demande à Meta d'envoyer les contacts (`smb_app_state_sync`) ou l'historique
        (`history`) du téléphone, dans les 24 h qui suivent la connexion. La réponse arrive par webhook.
        """
        url = f"{GRAPH_BASE_URL}/{self.api_version}/{phone_number_id}/smb_app_data"
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json={"messaging_product": "whatsapp", "sync_type": sync_type},
                                         headers={"Authorization": f"Bearer {access_token}"})
            _raise_for_meta(response)
            return response.json()


class MetaTemplatesClient:
    """
    Lot 68 — modèles de message du compte WhatsApp Business (WABA) d'une boutique : liste et création.
    Le jeton reste dans l'en-tête, jamais dans l'adresse ; une erreur est relancée sans l'adresse.
    """

    def __init__(self, waba_id: str, token: str, api_version: str | None = None):
        self.token = token
        self.url = f"{GRAPH_BASE_URL}/{api_version or settings.whatsapp_graph_api_version}/{waba_id}/message_templates"

    async def list_templates(self) -> list[dict]:
        params = {"fields": "id,name,language,status,category,rejected_reason", "limit": 200}
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(self.url, params=params, headers={"Authorization": f"Bearer {self.token}"})
            _raise_for_meta(response)
            return (response.json() or {}).get("data") or []

    async def create_template(self, payload: dict) -> dict:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(self.url, json=payload, headers={"Authorization": f"Bearer {self.token}"})
            _raise_for_meta(response)
            return response.json() or {}


class MetaGraphError(Exception):
    """Refus de Meta, décrit SANS l'adresse de la requête (qui peut contenir un secret)."""


def _raise_for_meta(response) -> None:
    if response.is_error:
        raise MetaGraphError(f"Meta a répondu {response.status_code} ({describe_meta_error(response)})")


def verify_whatsapp_signature(app_secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    """
    Section 32 — validation des webhooks. Meta signe chaque requête avec
    X-Hub-Signature-256: sha256=<HMAC-SHA256(app_secret, corps brut)>.
    Une signature absente ou invalide doit être rejetée, jamais tolérée silencieusement.
    """
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)


logger = logging.getLogger(__name__)


class WhatsAppSendError(Exception):
    """Refus de Meta, avec le code et la raison lisibles (ex. 131030 destinataire non autorisé)."""

    def __init__(self, status_code: int, details: str):
        self.status_code = status_code
        self.details = details
        super().__init__(f"HTTP {status_code} — {details}")


def describe_meta_error(response) -> str:
    """Extrait code, sous-code et message de l'erreur Meta ; jamais d'en-tête ni de jeton."""
    try:
        error = (response.json() or {}).get("error") or {}
    except Exception:  # noqa: BLE001 — réponse non JSON
        return (response.text or "")[:300] or "réponse vide"
    parts = []
    if error.get("code") is not None:
        parts.append(f"code {error['code']}")
    if error.get("error_subcode") is not None:
        parts.append(f"sous-code {error['error_subcode']}")
    message = error.get("message") or ""
    detail = (error.get("error_data") or {}).get("details") or ""
    text = " — ".join(p for p in (message, detail) if p)
    return (", ".join(parts) + (f" : {text}" if text else "")) or "erreur sans détail"


class WhatsAppClient:
    def __init__(self, phone_number_id: str, system_user_token: str):
        self.phone_number_id = phone_number_id
        self.token = system_user_token
        self.base_url = f"{GRAPH_BASE_URL}/{settings.whatsapp_graph_api_version}/{phone_number_id}"

    async def send_text_message(self, to: str, body: str) -> dict:
        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": to_whatsapp(body)},  # lot 31 : **gras** Markdown → *gras* WhatsApp
        }
        return await self._post("/messages", payload)

    async def send_image_message(self, to: str, link: str, caption: str | None = None) -> dict:
        """Lot 26c — photo d'un produit, par son adresse publique (https)."""
        image = {"link": link}
        if caption:
            image["caption"] = to_whatsapp(caption)[:1024]
        payload = {"messaging_product": "whatsapp", "to": to, "type": "image", "image": image}
        return await self._post("/messages", payload)

    async def send_product_card(self, to: str, link: str, body: str, button_id: str, button_title: str) -> dict:
        """Lot 76 — un produit : photo, texte court et bouton de réponse rapide (« Ça m'intéresse »)."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "button", "header": {"type": "image", "image": {"link": link}},
                                   "body": {"text": to_whatsapp(body)[:1024]},
                                   "action": {"buttons": [{"type": "reply",
                                                           "reply": {"id": button_id[:256], "title": button_title[:20]}}]}}}
        return await self._post("/messages", payload)

    async def send_product_carousel(self, to: str, body: str, cards: list[dict]) -> dict:
        """Lot 76 — 2 à 10 produits en cartes qui défilent : photo, texte (160 car.) et bouton par carte."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "carousel", "body": {"text": to_whatsapp(body)[:1024]}, "action": {"cards": [
                       {"card_index": i, "type": "cta_url",  # valeur de l'exemple « quick reply » de la documentation Meta
                        "header": {"type": "image", "image": {"link": card["link"]}},
                        "body": {"text": to_whatsapp(card["body"])[:160]},
                        "action": {"buttons": [{"type": "quick_reply", "quick_reply": {"id": bid[:256], "title": title[:20]}}
                                               for bid, title in (card.get("buttons")
                                                                  or [(card["button_id"], card["button_title"])])[:2]]}}
                       for i, card in enumerate(cards[:10])]}}}
        return await self._post("/messages", payload)

    async def upload_media(self, content: bytes, mime_type: str = "image/png", filename: str = "recu.png") -> str:
        """Lot 112 — dépose une image chez WhatsApp et renvoie son identifiant. Pas d'adresse publique : un reçu porte
        le nom et l'adresse du client, il ne doit jamais être lisible par un lien."""
        headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(f"{self.base_url}/media", headers=headers,
                                         data={"messaging_product": "whatsapp", "type": mime_type},
                                         files={"file": (filename, content, mime_type)})
        if response.is_error:
            details = describe_meta_error(response)
            logger.warning("Meta a refusé le dépôt d'une image (numéro %s, HTTP %s) : %s",
                           self.phone_number_id, response.status_code, details)
            raise WhatsAppSendError(response.status_code, details)
        media_id = (response.json() or {}).get("id")
        if not media_id:
            raise WhatsAppSendError(response.status_code, "identifiant d'image absent")
        return str(media_id)

    async def send_image_by_id(self, to: str, media_id: str, caption: str | None = None) -> dict:
        """Lot 112 — une image déposée (upload_media), sans adresse publique."""
        image = {"id": media_id}
        if caption:
            image["caption"] = to_whatsapp(caption)[:1024]
        return await self._post("/messages", {"messaging_product": "whatsapp", "to": to, "type": "image", "image": image})

    async def send_buttons(self, to: str, body: str, buttons: list[tuple[str, str]], image_link: str | None = None,
                           image_id: str | None = None) -> dict:
        """Lot 94 — un message avec 1 à 3 boutons de réponse (20 caractères), photo en tête si donnée."""
        interactive = {"type": "button", "body": {"text": to_whatsapp(body)[:1024]},
                       "action": {"buttons": [{"type": "reply", "reply": {"id": bid[:256], "title": title[:20]}}
                                              for bid, title in buttons[:3]]}}
        if image_id:  # lot 112 : image déposée (reçu), sans adresse publique
            interactive["header"] = {"type": "image", "image": {"id": image_id}}
        elif image_link:
            interactive["header"] = {"type": "image", "image": {"link": image_link}}
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": interactive}
        return await self._post("/messages", payload)

    async def send_flow(self, to: str, body: str, flow_id: str, flow_token: str, cta: str, screen: str, data: dict) -> dict:
        """Lot 114 — un formulaire WhatsApp (Flow) publié, ouvert sur son premier écran avec ses données."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "flow", "body": {"text": to_whatsapp(body)[:1024]},
                                   "action": {"name": "flow", "parameters": {
                                       "flow_message_version": "3", "flow_token": flow_token, "flow_id": flow_id,
                                       "flow_cta": cta[:20], "flow_action": "navigate",
                                       "flow_action_payload": {"screen": screen, "data": data}}}}}
        return await self._post("/messages", payload)

    async def send_cta_url(self, to: str, body: str, display_text: str, url: str) -> dict:
        """Lot 116 — un bouton-lien sous le message (20 caractères), qui ouvre une adresse https."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "cta_url", "body": {"text": to_whatsapp(body)[:1024]},
                                   "action": {"name": "cta_url", "parameters": {"display_text": display_text[:20], "url": url}}}}
        return await self._post("/messages", payload)

    async def send_location_request(self, to: str, body: str) -> dict:
        """Lot 113 — le bouton natif « Envoyer la position » (réponse : un message de type location)."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "location_request_message", "body": {"text": to_whatsapp(body)[:1024]},
                                   "action": {"name": "send_location"}}}
        return await self._post("/messages", payload)

    async def send_list(self, to: str, body: str, button: str, rows: list[tuple[str, str, str | None]],
                        section: str | None = None) -> dict:
        """Lot 94 — une liste (10 lignes au plus : titre 24, description 72 caractères) ouverte par un bouton (20)."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
                   "interactive": {"type": "list", "body": {"text": to_whatsapp(body)[:1024]},
                                   "action": {"button": button[:20], "sections": [{
                                       "title": (section or button)[:24],
                                       "rows": [{"id": rid[:200], "title": title[:24], **({"description": desc[:72]} if desc else {})}
                                                for rid, title, desc in rows[:10]]}]}}}
        return await self._post("/messages", payload)

    async def send_template_message(self, to: str, template_name: str, language: str = "fr",
                                    components: list | None = None) -> dict:
        template = {"name": template_name, "language": {"code": language}}
        if components:
            template["components"] = components  # lot 68 : valeurs du texte et du bouton
        payload = {"messaging_product": "whatsapp", "to": to, "type": "template", "template": template}
        return await self._post("/messages", payload)

    async def _post(self, path: str, payload: dict) -> dict:
        if str(payload.get("to") or "").startswith("site:"):
            # Lot 174 — visiteur de la fenêtre du site sans numéro : jamais rien sur WhatsApp (verrou unique).
            raise WhatsAppSendError(400, "client de la fenêtre du site, sans numéro WhatsApp")
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(f"{self.base_url}{path}", json=payload, headers=headers)
            if response.is_error:
                details = describe_meta_error(response)
                # Le jeton n'apparaît jamais : ni dans le message, ni dans l'URL (il est dans l'en-tête).
                logger.warning(
                    "Meta a refusé l'envoi WhatsApp (numéro %s, HTTP %s) : %s",
                    self.phone_number_id, response.status_code, details,
                )
                raise WhatsAppSendError(response.status_code, details)
            monitoring.mark("whatsapp_ok")  # lot 67 : état du service
            return response.json()


def _interactive_replies(msg: dict) -> list[dict]:
    """button_reply, list_reply… (et toute autre forme {id, title} que Meta enverrait pour un carrousel)."""
    interactive = msg.get("interactive") or {}
    ordered = [interactive.get("button_reply"), interactive.get("list_reply")] + list(interactive.values())
    return [r for r in ordered if isinstance(r, dict) and ("id" in r or "title" in r)]


def _reply_title(msg: dict) -> str | None:
    """Lot 76 — le texte du bouton touché par le client (avant : message vide pour Bob)."""
    for reply in _interactive_replies(msg):
        if reply.get("title"):
            return reply["title"]
    button = msg.get("button") or {}  # bouton de réponse rapide d'un modèle
    return button.get("text") or None


def _reply_id(msg: dict) -> str | None:
    for reply in _interactive_replies(msg):
        if reply.get("id"):
            return str(reply["id"])
    return (msg.get("button") or {}).get("payload") or None


def _flow_reply(msg: dict) -> dict | None:
    import json

    reply = ((msg.get("interactive") or {}).get("nfm_reply") or {}) if msg.get("type") == "interactive" else {}
    raw = reply.get("response_json")
    if not raw:
        return None
    try:
        answer = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return answer if isinstance(answer, dict) else None


def _location(msg: dict) -> dict | None:
    if msg.get("type") != "location":
        return None
    loc = msg.get("location") or {}
    if loc.get("latitude") is None or loc.get("longitude") is None:
        return None
    return {"lat": loc["latitude"], "lng": loc["longitude"], "name": (loc.get("name") or "")[:150] or None,
            "address": (loc.get("address") or "")[:300] or None}


def parse_whatsapp_message(payload: dict) -> dict | None:
    """
    Extrait le premier message entrant d'un payload de webhook Meta.
    Retourne None si le payload est un accusé de statut (delivered/read) plutôt qu'un message.
    """
    try:
        entry = payload["entry"][0]
        change = entry["changes"][0]
        value = change["value"]
        phone_number_id = value["metadata"]["phone_number_id"]

        messages = value.get("messages")
        if not messages:
            return None  # ex. accusé de statut, pas un message entrant

        msg = messages[0]
        return {
            "phone_number_id": phone_number_id,
            "from": msg["from"],
            "wa_message_id": msg["id"],
            "type": msg.get("type", "text"),
            "text": msg.get("text", {}).get("body") or _reply_title(msg),
            # Lot 76 — réponse à un bouton (carte produit, modèle) : identifiant du bouton, pour retrouver le produit.
            "reply_id": _reply_id(msg),
            "timestamp": msg.get("timestamp"),
            # Lot 28 — publicité / publication Meta « clic vers WhatsApp » (brut, nettoyé plus loin).
            "referral": msg.get("referral"),
            # Lot 113 — position partagée (bouton « Envoyer la position » ou trombone) : coordonnées, nom, adresse.
            "location": _location(msg),
            # Lot 114 — réponse d'un formulaire WhatsApp (nfm_reply) : ses champs, avec le flow_token.
            "flow_reply": _flow_reply(msg),
        }
    except (KeyError, IndexError, TypeError):
        return None
