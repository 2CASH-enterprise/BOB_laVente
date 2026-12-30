"""
Configuration centrale de l'application.
Toutes les valeurs sensibles viennent de variables d'environnement (jamais en dur),
conformément à la section 32 du cahier des charges (secrets dans variables d'environnement).
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # App
    app_name: str = "Bob - Agent vendeur IA"
    environment: str = "development"  # development | staging | production
    # Lot 82 — page Facebook de Bob, proposée en fin de démo et dans les emails de prospection (vide : rien n'est affiché).
    facebook_page_url: str = "https://www.facebook.com/share/1KPHXStciM/"
    public_base_url: str = "https://agenc-ai.com/bob"  # préfixe absolu — nécessaire pour les URLs d'images envoyées via WhatsApp

    # SMTP — envoi des codes de double authentification (section 2FA). Si non configuré,
    # le code est journalisé côté serveur (utile en développement), jamais bloquant.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = "no-reply@agenc-ai.com"
    smtp_from_name: str = "Bob AI"  # nom affiché pour les emails transactionnels (2FA, mot de passe)
    smtp_use_tls: bool = True
    # Lot 62 — emails de PROSPECTION : un compte d'envoi séparé (Gmail + mot de passe d'application), pour
    # que les réactions des prospects ne touchent jamais les emails de Bob aux boutiques. Vide = pas d'envoi.
    prospect_smtp_host: str = "smtp.gmail.com"
    prospect_smtp_port: int = 587
    prospect_smtp_username: str = ""   # l'adresse Gmail de prospection
    prospect_smtp_password: str = ""   # mot de passe d'application (jamais le vrai mot de passe)
    prospect_imap_host: str = "imap.gmail.com"
    prospect_from_name: str = "Bob de AgenC'AI"
    prospect_copy_to: str = ""         # copie des réponses des prospects (adresse habituelle)
    # Lot 83 — boîte Gmail DÉDIÉE aux demandes des agences (portails, formulaires) : reçues sur
    # LEADS_SMTP_USERNAME avec « +code » de l'agence, réponses envoyées au nom de l'agence. Mot de passe d'application.
    leads_smtp_username: str = ""
    leads_smtp_password: str = ""
    # Lot 87 — retouche des photos. Clés jamais affichées ni journalisées ; vides = fond blanc par notre serveur
    # seulement, et pas de photo portée.
    photoroom_api_key: str = ""
    fashn_api_key: str = ""
    photo_model_path: str = "/opt/models/isnet-general-use.onnx"
    # Lot 89 — connecteur Naomy. Secret de plateforme partagé avec Naomy (même valeur dans /opt/naomy/.env) : il signe
    # seulement l'appairage. Vide = connexion à Naomy « bientôt disponible ». Adresse des événements contrôlée
    # (domaine ET chemin : Bob et Naomy partagent agenc-ai.com). Numéro central de Naomy pour les rappels par e-mail.
    naomy_platform_secret: str = ""
    naomy_allowed_host: str = "agenc-ai.com"
    naomy_allowed_path: str = "/naomy/api/bob/"
    naomy_base_url: str = "https://agenc-ai.com/naomy"
    # Lot 180 — pages de liaison Meta de Naomy servies sous immo100.fr (nginx les relaie) : seule autre adresse acceptée
    # pour la page d'accord d'une agence Immo100. Vide = seulement naomy_base_url.
    naomy_immo100_liaison_url: str = "https://immo100.fr/communication/"
    # Lot 152 — contrat « Espace » v1 (Naomy dans l'espace Immo100). Éteint tant que Naomy n'a pas ouvert ses routes.
    naomy_espace_enabled: bool = False
    naomy_whatsapp_number: str = ""
    # Lot 130 b — numéro AgenC'AI par pays pour les liens de prospection (« PAYS=+numéro », séparés par des virgules) ;
    # pays absent : naomy_whatsapp_number (+33). Le +225 est servi par Naomy depuis son lot 9g (24/11).
    naomy_whatsapp_numbers: str = "CI=+2250509777333"
    # Lot 139 — formations AgenC'AI : adresse qui reçoit les inscriptions et les demandes de plaquette ; numéro et
    # opérateur Mobile Money de la masterclass (vides : « instructions de paiement envoyées sous 24 h »).
    formations_notify_email: str = "contact@agenc-ai.com"
    formations_momo_number: str = ""
    formations_momo_operator: str = ""
    # Lot 140 — Immo100, l'annuaire des agences immobilières (agenc-ai.com/immo100/). Clé de l'API Sirene de l'Insee
    # (portail des API de l'Insee, gratuite) et clé de l'API Brave Search (recherche du site de chaque agence, 5 $ de
    # crédit offert par mois). Clé vide : l'étape correspondante ne tourne pas. Plafond de recherches par mois, pour
    # rester dans le crédit offert.
    immo100_insee_api_key: str = ""
    immo100_insee_base_url: str = "https://api.insee.fr/api-sirene/3.11"
    immo100_brave_api_key: str = ""
    immo100_brave_base_url: str = "https://api.search.brave.com/res/v1/web/search"
    immo100_search_monthly_cap: int = 1300  # lot 156 : relevé (décision du 25/12, 1 à 2 $ par mois)
    immo100_contacts_batch: int = 150
    immo100_notify_email: str = "contact@agenc-ai.com"
    # Lot 178 — cloisonnement : adresse de contact affichée côté Immo100 (pages, e-mails, mentions) et adresse
    # d'expédition des e-mails habillés Immo100. Vides : contact@agenc-ai.com et SMTP_FROM_EMAIL (comme avant).
    # IMMO100_FROM_EMAIL ne se remplit qu'une fois le domaine immo100.fr autorisé chez le service d'envoi (SPF, DKIM).
    immo100_contact_email: str = ""
    immo100_from_email: str = ""
    # Lot 158 — réseaux sociaux d'Immo100 (liens « Suivre Immo100 ») ; vide = lien caché.
    immo100_facebook_url: str = "https://www.facebook.com/share/1CHpQM4Roh/"
    immo100_call_phone: str = ""  # lot 163 : numéro Immo100 affiché (ligne OVH), signé dans l'e-mail après un appel
    # Lot 170 — « Bob au téléphone » (contrat Bob ↔ CallBoxAI v1) : secret partagé « voix-v1 » (vide = coupé) et API.
    bob_callbox_secret: str = ""
    callbox_api_url: str = "https://api.callbox-ai.com/api/bob"
    phone_minutes_cap: int = 300  # plafond provisoire par agence et par mois (fixé avec les prix)
    immo100_instagram_url: str = ""
    # Lot 140 b — domaine propre d'Immo100 (ex. https://immo100.fr). Vide : pages sous agenc-ai.com/immo100/. Rempli :
    # pages à la racine du domaine, formulaires sous /api/, et toute page demandée par une autre adresse est
    # redirigée (301) vers la même page du domaine.
    immo100_site_url: str = ""
    # Lot 120 — console Super Admin de Naomy (interrupteur « Bob / Naomy ») ; vide = {naomy_base_url}/superadmin/.
    naomy_console_url: str = ""
    # Lot 121 — « Rencontrer Naomy » ouvre WhatsApp avec le code de liaison déjà écrit (à allumer quand Naomy sait le
    # lire) ; éteint : le lien habituel vers la page de Naomy.
    naomy_pairing_whatsapp: bool = False
    # Lot 92 — « Bob, votre assistant » sur le numéro AgenC'AI : interrupteur général (éteint par défaut). Chaque
    # boutique a aussi le sien, dans la carte « Naomy ». L'envoi passe par Naomy (même domaine, chemin de Naomy).
    assistant_enabled: bool = False
    # Lot 117 — cartes en image et menu en liste (contrat 1.3.3) : vide = éteint, « on » = toutes, sinon des identifiants
    # de boutiques séparés par des virgules (essai).
    assistant_cards: str = ""
    # Lot 129 b/c — liens envoyés en bouton « Ouvrir … » (contrat 1.7.1, champ `lien`, livré par Naomy le 23/11).
    # Vide = éteint (adresse dans le texte) ; « on » = toutes les boutiques ; sinon identifiants séparés par des virgules.
    assistant_link_buttons: str = ""
    # Lot 135 — relais SMS (API SMS d'Orange) quand WhatsApp est impossible (fenêtre fermée, envoi refusé) :
    # vide = éteint, « on » = toutes les boutiques, sinon identifiants de boutiques séparés par des virgules (essai).
    sms_relay: str = ""
    orange_sms_client_id: str = ""
    orange_sms_client_secret: str = ""
    # Pays ouverts et numéro d'envoi Orange de chacun (« CI=2250000,CM=2370000 »).
    orange_sms_senders: str = "CI=2250000,CM=2370000"
    # Nom d'expéditeur validé par Orange (ex. « AgenCAI ») ; vide = expéditeur par défaut d'Orange.
    orange_sms_sender_name: str = ""
    sms_monthly_cap_per_shop: int = 100   # gratuit pendant le pilote (décision du 09/12) : plafond par boutique et par mois
    sms_monthly_cap_total: int = 2000     # plafond de toute la plateforme par mois
    # Lot 94 — parcours à boutons des boutiques : interrupteur général (allumé), en plus de celui de chaque boutique.
    guided_flow_enabled: bool = True
    debug: bool = False
    # Lot 73 : politique de sécurité des contenus (CSP). False = « Report-Only » (signale sans bloquer, une semaine),
    # True = appliquée (bloque). Les signalements arrivent dans le Monitoring.
    csp_enforce: bool = False

    # Database
    database_url: str = "postgresql+asyncpg://bob:bob@localhost:5432/bob"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Security
    secret_key: str  # obligatoire, jamais de valeur par défaut en dur
    access_token_expire_minutes: int = 60
    # Lot 70 — code à 6 chiffres par email à chaque connexion Super Admin. SUPERADMIN_MFA=false (puis redémarrer)
    # seulement en dépannage, si les emails ne partent plus.
    superadmin_mfa: bool = True
    algorithm: str = "HS256"
    # Lot 30 — clé de chiffrement des jetons en base (Fernet). Facultative : sans elle, une clé est
    # dérivée de SECRET_KEY. Si elle est ajoutée plus tard, les jetons déjà chiffrés restent lisibles.
    token_encryption_key: str | None = None
    # Lot 37b — notifications sur l'appareil du commerçant (clés VAPID, générées une fois avec
    # « python -m app.scripts.generate_vapid_keys »). Vides : pas de notification, la pastille
    # reste à jour quand Bob est ouvert.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""  # « mailto:… » ; à défaut, l'adresse d'envoi des emails

    # WhatsApp (section 59)
    whatsapp_app_id: str = ""
    whatsapp_app_secret: str = ""
    # Lot 70 — sans WHATSAPP_APP_SECRET, les messages reçus de Meta sont REFUSÉS (signature impossible à vérifier).
    # Mettre WHATSAPP_REQUIRE_SIGNATURE=false seulement en développement local.
    whatsapp_require_signature: bool = True
    whatsapp_webhook_verify_token: str = ""
    whatsapp_graph_api_version: str = "v25.0"
    # Lot 21 — configuration Facebook Login for Business dédiée au catalogue (catalog_management).
    meta_catalog_login_config_id: str = ""
    whatsapp_login_config_id: str = ""  # section 59.6 — config "Facebook Login for Business"

    # Commission B2B (section 53) — bornes strictes, jamais dépassées côté code
    commission_floor_pct: float = 0.0
    commission_ceiling_pct: float = 10.0

    # Négociation B2C par défaut (section 52) — surchargée par tenant en base
    default_max_discount_pct: float = 10.0
    default_max_negotiation_rounds: int = 3

    # Agent IA (section 13, 20) — moteur LLM
    llm_provider: str = "anthropic"  # "anthropic" ou "mistral"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    mistral_api_key: str = ""
    mistral_key_expires: str = ""  # lot 143 : AAAA-MM-JJ, rappel 14 puis 3 jours avant (veilleur)
    watchdog_enabled: bool = True  # lot 143 : veilleur dans l'API (tâches automatiques, clé de l'IA)
    mistral_model: str = "mistral-large-latest"
    # Classificateur de messages (phase 1) : petit modèle rapide, appel séparé, jamais bloquant.
    mistral_classifier_model: str = "mistral-small-latest"
    # Lot 81 — ventes réelles DVF (data.gouv.fr, licence ouverte) : un fichier par année et par département,
    # {dvf_base_url}/{année}/departements/{département}.csv.gz
    dvf_base_url: str = "https://files.data.gouv.fr/geo-dvf/latest/csv"
    classifier_timeout_seconds: float = 5.0
    max_tool_iterations: int = 5
    # Nouveaux essais du modèle principal sur erreur passagère (secondes d'attente avant chacun).
    llm_retry_delays: list[float] = [1.0, 3.0]
    # Lot 50 — alerte au Super Admin quand le coût IA estimé d'une boutique dépasse ce montant ($/mois).
    llm_monthly_alert_usd: float = 20.0
    # Lot 67 — monitoring technique : file d'attente des erreurs (« redis » en production, « memory » pour les tests)
    # et seuil d'un pic (occurrences d'une même erreur en une heure) qui déclenche un email aux Super Admins.
    monitoring_queue: str = "redis"
    monitoring_spike_per_hour: int = 20


@lru_cache
def get_settings() -> Settings:
    return Settings()
