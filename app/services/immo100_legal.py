"""
Lot 157 — pages légales propres à Immo100 (textes relus et validés par Thérèse le 25/12/2026) :
immo100.fr/mentions-legales/, /cgu/ (particuliers + agences, règlement P2B) et /confidentialite/.

Les textes sont écrits ici en markdown simple (titres ###, listes « - », tableaux « | », **gras**, [lien](adresse)) et
mis en page par to_html : un seul endroit à relire. Le nom de l'éditeur n'apparaît que dans les mentions légales.
"""
import html
import re

from app.services import immo100

VERSION = "30 décembre 2026"  # lot 178 ; lot 182 : liste d'attente des agences (même jour)
DRAFT = "Projet en cours de relecture juridique."
PUBLISHER = "EI-N.BAKOUBA KALJOP"


def _links() -> dict:
    return {"{mentions}": immo100.url("mentions-legales/"), "{cgu}": immo100.url("cgu/"),
            "{confidentialite}": immo100.url("confidentialite/"), "{classement}": immo100.url("classement/"),
            "{cgu_agencai}": "https://agenc-ai.com/legal/cgu.html", "{signaler}": immo100.url("signaler/"),
            "{contact}": immo100.contact_email()}  # lot 178


MENTIONS = """### Éditeur
Le site immo100.fr, « Immo100, l'annuaire des agences immobilières », est édité par :
- **AgenC'AI** (nom commercial), {publisher}
- immatriculé au registre du commerce et des sociétés de Rennes sous le numéro 132 945 858
- adresse : 1 square du Poitou, 35000 Rennes, France
- téléphone : +33 7 44 17 74 30
- e-mail : [{contact}](mailto:{contact})

Directeur de la publication : N. BAKOUBA KALJOP.

### Hébergement
- Hetzner Online GmbH, Industriestr. 25, 91710 Gunzenhausen, Allemagne
- téléphone : +49 (0)9831 505-0
- site : www.hetzner.com

Les serveurs et la base de données sont hébergés dans l'Union européenne.

### Ce qu'est Immo100, et ce qu'il n'est pas
Immo100 est un annuaire des agences immobilières, avec un moteur de recherche des biens que les agences vérifiées y publient.

Immo100 n'est pas une agence immobilière :
- il n'exerce aucune activité réglementée par la loi n° 70-9 du 2 janvier 1970 (loi Hoguet) ;
- il ne reçoit aucun mandat, ne négocie aucune vente ni location et ne détient aucun fonds ;
- il ne perçoit aucune commission sur les transactions.

Les annonces sont publiées au nom et sous la responsabilité de chaque agence. Le mandat se signe entre le client et l'agence.

### Données publiques utilisées
- **Fiches des agences** : base Sirene de l'Insee, sous la Licence Ouverte 2.0 (Etalab). La date de mise à jour figure sur chaque fiche. Ne sont pas repris les entrepreneurs individuels ni les établissements dont la diffusion est restreinte (diffusion partielle).
- **Prix des quartiers** : base « Demandes de valeurs foncières » (DVF) de la DGFiP, sous la Licence Ouverte 2.0. Ce sont des prix médians de ventes passées et, dans le simulateur « À quel prix se vendent les biens comme le vôtre ? », la fourchette où se situe la moitié centrale de ces ventes (10 ventes au moins). Ce n'est pas une estimation d'un bien. Les ventes ne sont jamais affichées une par une.

### Intelligence artificielle
- La recherche « Que cherchez-vous ? » s'appuie sur un modèle d'intelligence artificielle (Mistral AI) pour lire votre demande.
- Pour une agence qui a activé Bob, l'assistant IA de l'agence (bouton « Discuter avec Bob » de sa fiche), les réponses sont produites automatiquement, au nom de cette agence, à partir des seules informations qu'elle a validées. Elles peuvent contenir des erreurs. Vous pouvez à tout moment demander à parler à une personne de l'agence.
- Aucun prix et aucune estimation ne sont donnés par l'IA.

### Propriété intellectuelle
- Le nom et le logo Immo100, les textes, la mise en page et le logiciel sont la propriété de leur auteur. Toute reproduction sans autorisation écrite préalable est interdite.
- Les logos, photos et textes des agences restent la propriété des agences.
- Les autres marques citées appartiennent à leurs titulaires respectifs.

### Point de contact (règlement européen sur les services numériques)
Les autorités des États membres, la Commission européenne et les utilisateurs du site peuvent joindre Immo100 directement à l'adresse [{contact}](mailto:{contact}), en français ou en anglais. Pour signaler un contenu illicite, utilisez de préférence la page [« Signaler un contenu »]({signaler}).

### Données personnelles et cookies
- Voir la [politique de confidentialité d'Immo100]({confidentialite}).
- Le site n'utilise ni cookie publicitaire, ni outil de mesure d'audience, ni pixel de réseau social. Ses polices de caractères sont hébergées sur nos serveurs : aucune donnée n'est envoyée à Google ou à un autre tiers. Il garde seulement ce qui est nécessaire à son fonctionnement, par exemple la connexion à l'espace agence.

### Droit applicable
Ce site et ses mentions légales sont soumis au droit français. Pour toute question : [{contact}](mailto:{contact})."""

CGU = """### 1. Objet
Ces conditions encadrent l'utilisation d'immo100.fr :
- par les particuliers qui cherchent une agence ou un bien (partie A) ;
- par les agences immobilières présentes dans l'annuaire (partie B).

L'éditeur d'Immo100 est identifié dans les [mentions légales]({mentions}). Utiliser le site vaut acceptation de ces conditions. Une agence les accepte expressément en revendiquant sa fiche.

### 2. Un service gratuit, sans intermédiation
- L'utilisation d'Immo100 est gratuite pour les particuliers.
- La présence d'une agence dans l'annuaire est gratuite, de même que la revendication et la tenue de sa fiche.
- Immo100 n'est pas une agence immobilière et n'intervient pas dans les transactions (voir les [mentions légales]({mentions})).

### Partie A — Particuliers
**A1. Recherche.** Les résultats ne montrent que les biens des agences vérifiées. Leur ordre suit les critères publiés sur la page [« Comment nous classons »]({classement}). Aucun emplacement n'est vendu. Si un emplacement payant existait un jour, il porterait la mention « Sponsorisé ».

**A2. Demandes à une agence.** Votre demande est transmise par e-mail à l'agence que vous choisissez, avec votre accord, pour qu'elle vous réponde directement. Dans certains cas, elle n'est pas transmise, et vous en êtes prévenu à l'écran :
- une agence qui n'a pas revendiqué sa fiche reçoit une seule demande gratuite par mois ;
- les demandes d'estimation ne vont qu'aux agences qui ont revendiqué leur fiche.

Immo100 ne garantit ni la réponse ni le délai de réponse de l'agence.

**A3. Demandes d'estimation.** Vous choisissez au plus 3 agences. L'estimation est faite par l'agence, pas par Immo100. Le prix médian DVF affiché sur les pages de quartier n'est pas une estimation. Le simulateur « À quel prix se vendent les biens comme le vôtre ? » donne un ordre de grandeur calculé à partir des ventes passées du quartier, sans tenir compte de l'état, de l'étage, de l'extérieur ou du DPE de votre bien : ce n'est pas une estimation, et Immo100 n'en garantit pas l'exactitude. Il est gratuit et ne demande aucune inscription.

**A4. Alertes « nouveaux biens ».** Elles sont envoyées par e-mail après confirmation de votre adresse, pendant 6 mois au plus. Chaque e-mail permet de les arrêter en un clic.

**A5. Informations publiées.** Les annonces, les prix, les honoraires et les diagnostics sont fournis par les agences, sous leur responsabilité. Les fiches non revendiquées reprennent les données publiques de la base Sirene. Signalez une erreur avec le lien présent sur chaque fiche, et un contenu illicite avec la page [« Signaler un contenu »]({signaler}) (voir la section 3 bis).

**A6. Ce qui est interdit :**
- envoyer de fausses demandes ;
- utiliser les coordonnées d'un tiers sans son accord ;
- collecter automatiquement le contenu du site (robots, aspiration) ;
- tenter de contourner les protections du site.

Immo100 peut refuser une demande qui ne respecte pas ces règles.

### Partie B — Agences immobilières
Cette partie applique notamment le règlement (UE) 2019/1150 sur les services d'intermédiation en ligne (règlement « P2B »).

**B1. Fiche non revendiquée.**
- Chaque agence dont l'activité principale est « agence immobilière » dans la base Sirene a une fiche, créée à partir des données publiques. Elle indique la source et la date de mise à jour.
- L'agence peut à tout moment faire corriger sa fiche, en demander le retrait ou refuser tout message d'Immo100, par le lien présent sur la fiche ou dans chaque message.
- Sans revendication, la fiche reçoit au plus une demande de particulier par mois, par e-mail, et aucune demande d'estimation.

**B2. Revendication et vérification.**
- La personne qui revendique la fiche déclare représenter l'agence.
- Immo100 vérifie cette déclaration, par un code envoyé à l'adresse publiée par l'agence ou par un justificatif (carte professionnelle, extrait K-bis). Les justificatifs sont effacés 30 jours après la décision.
- Immo100 peut refuser une revendication en indiquant le motif.

**B3. Fiche vérifiée.** Une fiche vérifiée :
- reçoit toutes les demandes des particuliers ;
- reçoit les demandes d'estimation ;
- affiche les informations et les biens ajoutés par l'agence.

L'agence ouvre en même temps un espace agence gratuit. Les services payants de cet espace (Bob, Naomy) sont régis par les [conditions générales d'utilisation d'AgenC'AI]({cgu_agencai}) et leurs annexes.

**B4. Engagements de l'agence.** L'agence :
- garantit l'exactitude des informations qu'elle publie (carte professionnelle, garant financier, horaires, barème, biens) et les tient à jour ;
- publie des annonces conformes à la réglementation : prix honoraires inclus, part des honoraires, diagnostic de performance énergétique, mentions des copropriétés et de l'encadrement des loyers, information sur les risques (Géorisques) ;
- ne publie que des biens qu'elle a le droit de proposer et retire ceux qui sont vendus ou loués ;
- traite les données des clients reçues par Immo100 en responsable de traitement, conformément au RGPD.

**B5. Classement.** Les principaux paramètres du classement des agences et des biens, et leur importance, sont décrits sur la page [« Comment nous classons »]({classement}).
- Aucun paramètre n'est payant.
- La réactivité de l'agence est prise en compte, avec un poids limité.
- Aucune agence ne reçoit de traitement différencié contre paiement.

**B6. Suspension et retrait d'une fiche.** Immo100 peut suspendre ou retirer une fiche vérifiée, ou certains de ses biens, dans les cas suivants :
- informations fausses ;
- annonces non conformes ou trompeuses ;
- biens qui ne sont plus disponibles ;
- usage frauduleux ;
- atteinte aux droits d'un tiers ;
- manquement grave à ces conditions.

L'agence reçoit un e-mail qui en indique les motifs, au plus tard au moment de la suspension. Le retrait définitif d'une fiche vérifiée est annoncé 30 jours à l'avance, sauf obligation légale, fraude ou manquements répétés. L'agence peut contester la décision en répondant à cet e-mail.

**B7. Données.**
- Immo100 garde les données nécessaires au service : fiches, demandes, consultations et scans comptés sans identifier les visiteurs.
- L'agence voit dans son espace les demandes et les chiffres qui la concernent.
- Immo100 ne vend aucune donnée et ne partage pas les données d'une agence avec une autre.

**B8. Messages d'Immo100 aux agences.** Pour inviter une agence à revendiquer sa fiche, Immo100 peut lui écrire :
- à l'adresse qu'elle publie, au plus 3 e-mails ;
- ou par courrier.

Une personne de l'équipe peut aussi l'appeler au numéro que l'agence publie, jamais par un appel automatique. Chaque message permet de ne plus en recevoir.

**B9. Réclamations.** Une agence peut adresser toute réclamation à [{contact}](mailto:{contact}). Immo100 y répond dans les meilleurs délais, en principe sous 15 jours ouvrés.

**B10. Modification des conditions.** Toute modification est annoncée par e-mail aux agences vérifiées au moins 15 jours avant d'entrer en vigueur. Une agence qui n'accepte pas la nouvelle version peut faire retirer sa fiche vérifiée avant cette date.

### 3. Disponibilité et responsabilité
- Immo100 fait ses meilleurs efforts pour que le site soit disponible, sans pouvoir le garantir en permanence.
- Immo100 n'est pas partie aux échanges ni aux contrats entre les particuliers et les agences.
- Immo100 n'est pas responsable du contenu publié par les agences, mais retire promptement tout contenu manifestement illicite qui lui est signalé.

### 3 bis. Signalement et modération des contenus
- **Ce qui peut être signalé.** Tout contenu publié sur Immo100 que vous estimez illicite : annonce trompeuse ou discriminatoire, photo ou texte copié sans droit, information fausse sur une agence, etc. Le signalement se fait sur la page [« Signaler un contenu »]({signaler}), accessible en bas de chaque page, ou depuis le lien de la fiche concernée.
- **Ce qu'il doit contenir.** L'adresse de la page, une explication de ce qui rend le contenu illicite, votre nom, votre adresse e-mail et une déclaration de bonne foi sur l'exactitude du signalement.
- **Ce qui se passe ensuite.** Vous recevez un accusé de réception par e-mail, avec une référence. Une personne de l'équipe Immo100 examine le signalement avec soin et objectivité, sans outil automatique, dans les meilleurs délais.
- **Les décisions possibles.** Le contenu peut être retiré, la fiche peut être corrigée, ou le signalement peut rester sans suite. L'auteur du signalement reçoit la décision et son motif par e-mail. Quand le contenu d'une agence vérifiée est retiré ou corrigé, l'agence reçoit un message qui précise le contenu visé, le motif, le fondement (la loi ou un article de ces conditions) et ses recours.
- **Recours.** L'auteur du signalement comme l'agence peuvent contester une décision en répondant à l'e-mail reçu : une autre personne de l'équipe la réexamine. Ils peuvent aussi saisir le juge compétent.
- **Abus.** Immo100 peut ne plus traiter les signalements d'une personne qui en envoie de manière répétée sans fondement.
- Immo100 ne fait aucune modération automatique des contenus et n'utilise aucun outil de détection automatique.

### 4. Droit applicable
Ces conditions sont soumises au droit français. En cas de litige, une solution amiable est recherchée en priorité, en écrivant à [{contact}](mailto:{contact})."""

PRIVACY = """### Qui est responsable
Responsable du traitement : l'éditeur d'Immo100 (identité dans les [mentions légales]({mentions})). Contact pour toute question ou demande : [{contact}](mailto:{contact}).

### Ce que nous traitons, pourquoi, sur quelle base, pour combien de temps
| Traitement et données | But | Base légale | Durée |
|---|---|---|---|
| **Demande à une agence** : projet, message, prénom (facultatif), e-mail ou téléphone, date de votre accord | Transmettre votre demande à l'agence choisie ; vous envoyer une confirmation | Votre consentement (case du formulaire) | 6 mois, puis effacée |
| **Demande d'estimation** : type de bien, quartier, surface, pièces, délai, message, prénom, e-mail ou téléphone, date de votre accord | La transmettre aux agences choisies (3 au plus) | Votre consentement | 6 mois, puis effacée |
| **« Discuter avec Bob »** (fiche ou site d'une agence qui l'a activé) : vos messages ; seulement si vous les donnez pour une visite ou un rappel, prénom, téléphone ou e-mail et date de votre accord | Répondre au nom de l'agence et lui transmettre la conversation | Votre demande, puis votre consentement (case du formulaire) | Traitée par l'agence, avec l'éditeur d'Immo100 comme sous-traitant ; conversation sans coordonnées ni rendez-vous effacée 30 jours après le dernier message |
| **« Être prévenue à l'ouverture »** (agence d'une commune pas encore dans l'annuaire, pages « Prix au m² ») : nom de l'agence, e-mail professionnel, commune | Prévenir l'agence le jour où sa ville ouvre sur Immo100 | Votre consentement (case du formulaire) | Éditeur d'Immo100 ; effacé 24 mois après l'inscription si la ville n'a pas ouvert, ou sur simple demande |
| **Simulateur de prix** : type de bien et surface | Afficher un ordre de grandeur | Aucune : le calcul se fait dans votre navigateur | Rien n'est transmis ni enregistré |
| **Recherche « Que cherchez-vous ? »** : le texte que vous écrivez | En tirer vos critères, par une lecture de Mistral AI | Intérêt légitime (répondre à votre recherche) | Non conservé (1 heure au plus en mémoire) |
| **Alerte « nouveaux biens »** : e-mail, critères, dates d'accord, de confirmation et d'envoi | Vous envoyer les nouveaux biens qui correspondent | Votre consentement (case cochée, puis lien de confirmation) | 6 mois au plus ; effacée tout de suite si vous l'arrêtez, après 7 jours si elle n'est pas confirmée |
| **Signalement, demande de retrait ou signalement de contenu illicite** : e-mail, message ; pour un contenu illicite, nom, page visée, déclaration de bonne foi et décision | Corriger ou retirer une fiche | Intérêt légitime | 12 mois après son traitement |
| **Revendication d'une fiche** : prénom, nom, fonction, e-mail professionnel, téléphone (facultatif), date d'accord, code (seule son empreinte est gardée) ou justificatif | Vérifier que vous représentez l'agence, ouvrir son espace | Intérêt légitime, puis exécution du contrat | Justificatif : 30 jours après la décision. Demande non terminée : 7 jours. Demande refusée : 12 mois. Demande acceptée : le temps de l'espace |
| **Fiches des agences** : données publiques Sirene ; puis informations ajoutées par l'agence vérifiée | Tenir l'annuaire | Intérêt légitime ; exécution du contrat pour la fiche vérifiée | Tant que l'agence figure dans Sirene ou garde sa fiche |
| **Contact des agences** : adresse e-mail publiée sur le site de l'agence (jamais devinée, vérifiée par l'équipe), site, historique des invitations (dates d'envoi, visites de la page personnalisée, lettre, appel) | Transmettre les demandes ; inviter l'agence à revendiquer sa fiche (au plus 3 e-mails, une lettre, un appel par une personne) | Intérêt légitime, avec opposition en un clic | 3 ans après le dernier échange ; l'opposition est gardée tant que nécessaire |
| **QR codes et consultations** : nombre de scans par jour et par QR, nombre de consultations d'une fiche, origine d'une demande ; aucune adresse IP ni aucun identifiant du visiteur | Montrer à l'agence ce qui lui amène des visiteurs | Intérêt légitime | Tant que l'agence garde sa fiche ; l'origine d'une demande est effacée avec la demande |

Les e-mails d'Immo100 ne contiennent aucun pixel de suivi.

### Qui reçoit vos données
- **L'agence que vous choisissez**, pour votre demande. Elle devient alors responsable de ce qu'elle en fait.
- **Nos prestataires** :

| Prestataire | Rôle |
|---|---|
| Hetzner Online (Allemagne) | Hébergement, dans l'Union européenne |
| Brevo (France) | Envoi des e-mails |
| Mistral AI (France) | Lecture de votre recherche |
| Brave Software (États-Unis) | Recherche du site des agences : seuls le nom et la ville de l'agence sont envoyés |
| Hostinger | Messagerie de {contact} |

Les transferts hors de l'Union européenne sont encadrés par les garanties du RGPD. Nous ne vendons aucune donnée et ne faisons pas de publicité ciblée.

### Cookies et stockage dans le navigateur
Immo100 n'utilise ni cookie publicitaire, ni outil de mesure d'audience, ni pixel de réseau social. Ses polices de caractères sont hébergées sur nos serveurs : aucune donnée n'est envoyée à Google ou à un autre tiers quand vous consultez le site. Nous gardons seulement ce qui est nécessaire au service ou que vous avez choisi :
- la connexion à l'espace agence (et, si vous cochez « Rester connecté », un cookie protégé valable 15 jours après votre dernière visite) ;
- vos préférences d'affichage dans l'espace agence, enregistrées dans votre navigateur ;
- si vous discutez avec Bob depuis la fiche d'une agence, un identifiant tiré au hasard, gardé dans l'onglet le temps de la visite (aucun cookie).

Ces éléments ne demandent pas votre accord. Vous pouvez les effacer à tout moment dans les réglages de votre navigateur.

### Vos droits
Vous pouvez à tout moment, en écrivant à [{contact}](mailto:{contact}) :
- accéder à vos données, les faire rectifier ou effacer ;
- vous opposer à un traitement, en limiter l'usage ou demander leur portabilité ;
- retirer votre consentement.

Vous pouvez aussi saisir la CNIL (www.cnil.fr).

**Pour une agence**, la fiche se corrige ou se retire par le lien « Signaler une erreur ou demander le retrait », et les messages s'arrêtent par le lien présent dans chacun."""


# --- Mise en page ----------------------------------------------------------------------------------------------------

_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _inline(text: str) -> str:
    out = html.escape(text, quote=False)
    out = _LINK.sub(lambda m: f'<a href="{m.group(2).replace(chr(34), "&quot;")}">{m.group(1)}</a>'
                    if m.group(2).startswith(("https://", "http://", "mailto:")) else m.group(1), out)
    return _BOLD.sub(r"<strong>\1</strong>", out)


def to_html(text: str) -> str:
    """Markdown simple → HTML : ### titre, paragraphes, listes « - », tableaux « | » (la 2e ligne = séparateur)."""
    for key, value in _links().items():
        text = text.replace(key, value)
    text = text.replace("{publisher}", PUBLISHER)
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line:
            i += 1
        elif line.startswith("### "):
            out.append(f'<h2 class="d">{_inline(line[4:])}</h2>')
            i += 1
        elif line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{_inline(lines[i][2:].strip())}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], [r for r in rows[2:]]
            out.append('<div class="legal-table"><table><thead><tr>' + "".join(f"<th>{_inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                                                         for r in body) + "</tbody></table></div>")
        else:
            out.append(f"<p>{_inline(line)}</p>")
            i += 1
    return "\n".join(out)


PAGES = {
    "mentions-legales": ("Mentions légales", "Mentions légales d'Immo100, l'annuaire des agences immobilières : éditeur, "
                         "hébergeur, données publiques utilisées.", MENTIONS, f"Dernière mise à jour : {VERSION}"),
    "cgu": ("Conditions générales d'utilisation", "Conditions d'utilisation d'Immo100 pour les particuliers et pour les "
            "agences immobilières.", CGU, f"Version du {VERSION}. {DRAFT}"),
    "confidentialite": ("Politique de confidentialité", "Comment Immo100 traite vos données : demandes, alertes, "
                        "revendication des fiches, contact des agences.", PRIVACY, f"Dernière mise à jour : {VERSION}. {DRAFT}"),
}


def page(slug: str) -> str:
    from app.services import immo100_pages as pages

    title, description, text, stamp = PAGES[slug]
    crumb_html, _ = pages.crumbs([("Immo100", immo100.url()), (title, None)])
    others = " · ".join(f'<a href="{html.escape(immo100.url(s + "/"))}">{html.escape(t)}</a>'
                        for s, (t, *_rest) in PAGES.items() if s != slug)
    body = (f'<div class="wrap">{pages.header()}<main id="contenu" class="page">{crumb_html}'
            f'<h1 class="d">{html.escape(title)}</h1><p class="note">{html.escape(stamp)}</p>'
            f'<div class="prose legal" style="margin-top:24px">{to_html(text)}</div>'
            f'<p class="note" style="margin-top:32px">Voir aussi : {others}</p></main></div>')
    return pages.layout(title=f"{title} · Immo100", description=description, canonical=immo100.url(f"{slug}/"), body=body)
