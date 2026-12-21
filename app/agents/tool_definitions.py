"""
Définitions des outils exposés au LLM (section 14-19).
Format compatible avec l'API Anthropic Messages (tool use).
"""

TOOL_DEFINITIONS = [
    {
        "name": "search_products",
        "description": (
            "Recherche des produits dans le catalogue de l'entreprise. "
            "Retourne uniquement des produits réels avec leur prix et stock actuels. "
            "N'invente jamais un produit qui n'apparaît pas dans le résultat."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Terme de recherche (nom du produit)"},
                "category": {"type": "string", "description": "Nom de catégorie, optionnel"},
                "min_price": {"type": "number", "description": "Prix minimum, optionnel"},
                "max_price": {"type": "number", "description": "Prix maximum (budget du client), optionnel"},
                "size": {"type": "string", "description": "Taille ou pointure du client (ex. 'M', '42') : seuls les "
                                                          "articles disponibles dans cette taille sont renvoyés"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_stock",
        "description": "Vérifie le stock RÉEL d'un produit précis par son identifiant. Jamais à deviner.",
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "string", "description": "UUID du produit"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "get_product_price",
        "description": "Retourne le prix RÉEL et actuel d'un produit. Source de vérité unique pour le prix (section 16).",
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "string", "description": "UUID du produit"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "recommend_products",
        "description": (
            "Recommande jusqu'à 3 produits selon le besoin exprimé, un budget et/ou une catégorie. "
            "Basé uniquement sur les produits réellement disponibles en catalogue (section 17)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_need": {"type": "string", "description": "Besoin exprimé par le client, en quelques mots"},
                "budget": {"type": "number", "description": "Budget maximum, optionnel"},
                "category": {"type": "string", "description": "Catégorie ciblée, optionnel"},
            },
            "required": ["customer_need"],
        },
    },
    {
        "name": "handoff_to_human",
        "description": (
            "Transfère la conversation à un vendeur humain (section 19). À utiliser pour : demande "
            "complexe, client mécontent, négociation hors de tes limites, remboursement, problème de "
            "paiement, stock incohérent. Uniquement si le DERNIER message du client le justifie — "
            "jamais pour une demande ancienne de l'historique, ni en réponse à une simple salutation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Motif du transfert"}},
            "required": ["reason"],
        },
    },
    {
        "name": "get_frequently_bought_together",
        "description": (
            "Retourne jusqu'à 3 produits fréquemment achetés avec le produit donné, calculés "
            "à partir des vraies commandes passées (pas une configuration manuelle, contrairement "
            "à suggest_complementary_products). Utile quand aucune liaison n'a été configurée "
            "par l'entreprise, ou pour renforcer une suggestion avec des données de vente réelles."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "string", "description": "UUID du produit"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "suggest_complementary_products",
        "description": (
            "Suggère jusqu'à 2 produits complémentaires configurés par l'entreprise pour un produit "
            "donné (section 22, upselling). À utiliser une fois que le client a montré un intérêt "
            "clair pour un produit ou vient de le commander — jamais plus de 1 à 2 propositions, "
            "jamais de manière insistante. S'il n'y a aucun complémentaire configuré, ne rien proposer."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "string", "description": "UUID du produit principal"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "record_marketing_consent",
        "description": (
            "Enregistre la réponse d'un client à une question de consentement marketing que "
            "TU viens de lui poser explicitement (ex. « Acceptez-vous de recevoir nos offres "
            "et promotions ? »). N'appelle cet outil qu'après avoir reçu une réponse claire "
            "(oui/non) — jamais en devinant, jamais sans avoir explicitement posé la question."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"accepted": {"type": "boolean", "description": "True si le client a accepté, False s'il a refusé"}},
            "required": ["accepted"],
        },
    },
    {
        # Lot 34 — email du client final (rappel de rendez-vous, récapitulatif de commande, offres).
        "name": "record_customer_email",
        "description": (
            "Enregistre l'adresse email que le client vient de te donner. N'appelle cet outil que si le "
            "client a lui-même écrit son adresse ; jamais une adresse devinée ou complétée par toi."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"email": {"type": "string", "description": "Adresse email exacte écrite par le client"}},
            "required": ["email"],
        },
    },
    {
        "name": "share_payment_link",
        "description": (
            "Renvoie le lien de paiement de l'entreprise (Wave, Orange Money, etc.), si "
            "elle en a configuré un. N'utilise cet outil QUE si le client demande "
            "explicitement comment payer — jamais de façon proactive."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "update_customer_profile",
        "description": (
            "Retient ce que le client vient de DIRE sur lui-même ou son besoin, pour mieux le servir la prochaine "
            "fois (lot 86) : prénom, ville, quartier, adresse de livraison, rayon (homme, femme, enfant), taille, "
            "pointure, couleurs ou matières aimées, occasion de l'achat, marque, budget, moyen de paiement. Appelle "
            "cet outil dès qu'une information nouvelle et concrète apparaît — jamais à chaque message, jamais une "
            "supposition (ne devine jamais le sexe ni la taille). Ne fournis que les champs dits par le client."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "first_name": {"type": "string", "description": "Prénom du client"},
                "city": {"type": "string", "description": "Ville du client"},
                "district": {"type": "string", "description": "Quartier ou commune (ex. 'Cocody Riviera 3')"},
                "delivery_address": {"type": "string", "description": "Adresse de livraison donnée par le client"},
                "need": {"type": "string", "description": "Ce que le client recherche (ex. 'robe de soirée')"},
                "section": {"type": "string", "description": "Rayon demandé : homme, femme, enfant, mixte"},
                "clothing_size": {"type": "string", "description": "Taille de vêtement dite par le client (ex. 'M', '42')"},
                "shoe_size": {"type": "string", "description": "Pointure dite par le client (ex. '39')"},
                "colors": {"type": "string", "description": "Couleurs que le client aime ou demande"},
                "materials": {"type": "string", "description": "Matières que le client aime (ex. 'coton, lin')"},
                "occasions": {"type": "string", "description": "Occasion de l'achat (ex. 'mariage', 'travail')"},
                "brand": {"type": "string", "description": "Marque préférée"},
                "budget_max": {"type": "number", "description": "Budget maximum mentionné"},
                "payment": {"type": "string", "description": "Moyen de paiement préféré (ex. 'Wave', 'espèces')"},
            },
            "required": [],
        },
    },
    {
        "name": "check_order_status",
        "description": (
            "Renvoie le statut réel d'une commande du client (paiement, livraison, articles). "
            "Sans order_id, renvoie la commande la plus récente de ce client dans cette "
            "conversation. Utilise TOUJOURS cet outil quand un client demande où en est sa "
            "commande — ne réponds jamais de mémoire ni en devinant."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "string", "description": "UUID de la commande, optionnel"}},
            "required": [],
        },
    },
    {
        "name": "negotiate_price",
        "description": (
            "Négocie le prix d'un produit avec le client (section 52). Appelle cet outil dès "
            "qu'un client propose un prix inférieur au catalogue. Ne baisse JAMAIS le prix "
            "toi-même dans ta réponse — utilise toujours cet outil, qui applique les règles "
            "de l'entreprise et calcule un plancher réel. Si la décision est COUNTER, propose "
            "exactement le proposed_price renvoyé, jamais un autre chiffre. Si ESCALATE_HUMAN, "
            "informe le client qu'un conseiller va reprendre la main."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "UUID du produit"},
                "customer_offer": {"type": "number", "description": "Prix proposé par le client"},
            },
            "required": ["product_id", "customer_offer"],
        },
    },
    {
        "name": "create_order",
        "description": (
            "Crée réellement une commande. N'appelle CET OUTIL QU'APRÈS que le client a confirmé "
            "explicitement (section 18) — jamais avant, jamais sur une simple hésitation. Le stock "
            "et les prix sont revérifiés en base au moment de l'appel : si le stock a changé depuis "
            "la dernière recherche, la commande peut être refusée, informe-en le client."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": "Articles commandés",
                    "items": {
                        "type": "object",
                        "properties": {
                            "product_id": {"type": "string", "description": "UUID du produit"},
                            "quantity": {"type": "integer", "description": "Quantité, minimum 1"},
                        },
                        "required": ["product_id", "quantity"],
                    },
                },
                "delivery_address": {"type": "string", "description": "Adresse de livraison, si fournie"},
                "payment_method": {"type": "string", "description": "Moyen de paiement mentionné par le client"},
            },
            "required": ["items"],
        },
    },
    {
        # Lot 24 — concession automobile uniquement (retiré à l'IA en boutique en ligne).
        "name": "request_appointment",
        "description": (
            "Enregistre un rendez-vous à la concession (essai, visite ou estimation de reprise). Avec slot "
            "(un créneau renvoyé par get_available_slots et choisi par le client) : le rendez-vous est "
            "confirmé immédiatement et le client reçoit automatiquement une confirmation. Sans slot (pas de "
            "créneaux en ligne) : la demande est transmise à un conseiller, qui confirmera ; tu ne confirmes "
            "alors JAMAIS toi-même une date ou une heure."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["ESSAI", "VISITE", "ESTIMATION_REPRISE"],
                    "description": "Type de rendez-vous",
                },
                "slot": {
                    "type": "string",
                    "description": "Créneau choisi par le client, valeur « slot » exacte renvoyée par get_available_slots (ex. 2026-10-03T10:00)",
                },
                "availability": {
                    "type": "string",
                    "description": "Sans slot : disponibilités données par le client, avec ses mots (ex. « samedi matin »)",
                },
                "product_id": {"type": "string", "description": "UUID du véhicule concerné, s'il est au catalogue"},
                "vehicle": {"type": "string", "description": "Véhicule tel que le client le désigne, sinon"},
                "need": {"type": "string", "description": "Besoin ou usage exprimé par le client (ex. « voiture familiale »), s'il l'a dit"},
                "budget": {"type": "string", "description": "Budget donné par le client, avec ses mots, s'il l'a dit"},
                "trade_in": {
                    "type": "string",
                    "description": "Véhicule à reprendre : marque, modèle, année, kilométrage, tel que le client l'a décrit",
                },
                "financing_interest": {
                    "type": "boolean",
                    "description": "true si le client s'intéresse à un financement ou à un paiement en plusieurs fois, false s'il a dit non ; omettre si le sujet n'a pas été abordé",
                },
                "notes": {"type": "string", "description": "Autre information utile au conseiller"},
            },
            "required": ["kind"],
        },
    },
    {
        # Lot 79 — agence immobilière : fiche projet (achat, location, vente ou gestion de son bien).
        "name": "update_property_project",
        "description": (
            "Enregistre dans la fiche du client ce qu'il vient de dire sur SON projet immobilier : acheter (ACHAT), louer "
            "(LOCATION), vendre son bien (VENTE) ou le faire louer / gérer (GESTION). Un appel par projet ; un client qui "
            "vend pour acheter a deux projets. Appelle-le dès qu'une information NOUVELLE et concrète apparaît, sans rien "
            "deviner : n'envoie que les champs que le client a réellement donnés. L'outil te dit quoi faire ensuite."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "enum": ["ACHAT", "LOCATION", "VENTE", "GESTION"],
                            "description": "Le projet dont parle le client"},
                "property_type": {"type": "string", "enum": ["APPARTEMENT", "MAISON", "TERRAIN", "LOCAL", "PARKING", "AUTRE"],
                                  "description": "Type de bien cherché (achat, location) ou possédé (vente, gestion)"},
                "zone": {"type": "string", "description": "Achat, location : ville ou quartiers souhaités, avec ses mots"},
                "budget": {"type": "string", "description": "Achat : budget ; location : loyer maximal — avec ses mots"},
                "timeline": {"type": "string", "enum": ["MOINS_1_MOIS", "UN_A_3_MOIS", "PLUS_3_MOIS", "NE_SAIT_PAS"],
                             "description": "Quand il veut acheter, louer, vendre ou mettre en location"},
                "rooms_min": {"type": "integer", "description": "Achat, location : nombre de pièces minimal (T3 = 3)"},
                "surface_min": {"type": "integer", "description": "Achat, location : surface minimale en m²"},
                "financing": {"type": "string", "enum": ["ACCORD_BANCAIRE", "EN_COURS", "COMPTANT", "A_DEFINIR"],
                              "description": "Achat : accord bancaire obtenu, en cours, comptant ou à définir"},
                "must_sell": {"type": "boolean", "description": "Achat : true s'il doit vendre son bien actuel avant d'acheter"},
                "furnished": {"type": "string", "enum": ["MEUBLE", "VIDE", "INDIFFERENT"], "description": "Location : meublé ou vide"},
                "guarantor": {"type": "string", "enum": ["GARANT", "VISALE", "AUCUN"],
                              "description": "Location : garant, garantie Visale ou aucun — seulement s'il en a parlé"},
                "move_in": {"type": "string", "description": "Location : date d'entrée souhaitée, avec ses mots"},
                "address": {"type": "string", "description": "Vente, gestion : adresse ou secteur de SON bien"},
                "surface": {"type": "integer", "description": "Vente, gestion : surface de son bien en m²"},
                "rooms": {"type": "integer", "description": "Vente, gestion : nombre de pièces de son bien"},
                "occupancy": {"type": "string", "enum": ["LIBRE", "LOUE", "OCCUPE_PROPRIETAIRE"],
                              "description": "Vente, gestion : bien libre, loué ou occupé par le propriétaire"},
                "dpe": {"type": "string", "enum": list("ABCDEFG"),
                        "description": "Vente, gestion : classe DPE de son bien, seulement s'il la connaît"},
                "motivation": {"type": "string",
                               "enum": ["MUTATION", "FAMILLE", "SEPARATION", "SUCCESSION", "RETRAITE", "INVESTISSEMENT",
                                        "AUTRE", "NON_DIT"],
                               "description": "Vente : pourquoi il vend, avec ses mots ramenés à une valeur ; NON_DIT s'il "
                                              "préfère ne pas le dire (ne repose jamais la question)"},
                "criteria": {"type": "string", "description": "Autres critères importants, avec ses mots (jardin, calme…)"},
            },
            "required": ["project"],
        },
    },
    {
        # Lot 43 — fiche prospect (concession) : remplie au fil de la conversation, avec ou sans rendez-vous.
        "name": "update_prospect_profile",
        "description": (
            "Enregistre dans la fiche du prospect ce qu'il vient de dire sur son projet d'achat. Appelle-le dès "
            "qu'une information NOUVELLE et concrète apparaît, sans rien deviner ni compléter. N'envoie que les "
            "champs que le client a réellement donnés. Ne remplace pas request_appointment."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "need": {"type": "string", "description": "Type de véhicule et usage, avec ses mots (ex. « SUV familial pour la ville »)"},
                "condition": {"type": "string", "enum": ["NEUF", "OCCASION", "INDIFFERENT"],
                              "description": "Neuf ou occasion, si le client l'a dit"},
                "budget": {"type": "string", "description": "Budget, avec ses mots (ex. « 15 à 20 millions »)"},
                "payment": {"type": "string", "enum": ["COMPTANT", "FINANCEMENT", "A_DEFINIR"],
                            "description": "Paiement comptant ou financement, si le client l'a dit"},
                "timeline": {"type": "string", "enum": ["MOINS_1_MOIS", "UN_A_3_MOIS", "PLUS_3_MOIS", "NE_SAIT_PAS"],
                             "description": "Quand il compte acheter : sous 1 mois, dans 1 à 3 mois, plus de 3 mois, ou il ne sait pas"},
                "trade_in": {"type": "string", "description": "Véhicule à reprendre : marque, modèle, année, kilométrage"},
            },
        },
    },
    {
        # Lot 35 — concession : le prospect retrouve, déplace ou annule SON rendez-vous.
        "name": "get_my_appointments",
        "description": "Liste les rendez-vous à venir de CE client (identifiant, type, véhicule, date). À appeler dès qu'il parle de déplacer, annuler ou vérifier son rendez-vous.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "reschedule_my_appointment",
        "description": (
            "Déplace un rendez-vous du client vers un nouveau créneau libre qu'il a choisi (valeur « slot » exacte "
            "renvoyée par get_available_slots). Le client reçoit automatiquement une confirmation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "appointment_id": {"type": "string", "description": "Identifiant renvoyé par get_my_appointments"},
                "slot": {"type": "string", "description": "Nouveau créneau choisi par le client (ex. 2026-10-03T10:00)"},
            },
            "required": ["appointment_id", "slot"],
        },
    },
    {
        "name": "cancel_my_appointment",
        "description": (
            "Annule un rendez-vous du client. Seulement s'il a clairement demandé l'annulation (pas s'il veut juste "
            "changer de date : propose alors un autre créneau). Le client reçoit automatiquement une confirmation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"appointment_id": {"type": "string", "description": "Identifiant renvoyé par get_my_appointments"}},
            "required": ["appointment_id"],
        },
    },
    {
        # Lot 29 — concession : créneaux libres calculés par le code.
        "name": "get_available_slots",
        "description": (
            "Donne les créneaux de rendez-vous réellement libres à la concession dans les 7 prochains jours "
            "(heure locale). À appeler dès que le client accepte de venir, avant de proposer une date. Si le "
            "client a donné un jour ou un moment de la journée, passe-les. Ne propose JAMAIS un créneau qui "
            "ne vient pas de cet outil."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preferred_date": {"type": "string", "description": "Jour souhaité par le client, au format AAAA-MM-JJ (utilise la date du jour renvoyée par l'outil pour calculer « samedi », « demain »…)"},
                "part_of_day": {"type": "string", "enum": ["MATIN", "APRES_MIDI", "SOIR"], "description": "Moment souhaité, s'il l'a dit"},
            },
            "required": [],
        },
    },
    {
        # Lot 53 — courtier / agent d'assurance : demande de cotation remplie au fil de la conversation.
        "name": "update_insurance_request",
        "description": (
            "Enregistre ce que le client vient de dire sur son besoin d'assurance, pour UNE branche. Appelle-le dès "
            "qu'une information NOUVELLE et concrète apparaît, sans rien deviner ni compléter, et n'envoie que les "
            "champs réellement donnés. Le résultat dit ce qu'il manque encore (pose une ou deux questions à la "
            "fois), qu'il faut demander l'accord du client pour transmettre sa demande, ou qu'elle vient d'être "
            "transmise au cabinet."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "branch": {"type": "string", "enum": ["AUTO", "MOTO", "SANTE", "HABITATION", "VOYAGE", "VIE_PREVOYANCE",
                                                      "SCOLAIRE", "RC_PRO", "FLOTTE", "MULTIRISQUE_PRO", "MARCHANDISES", "AUTRE"],
                           "description": "Branche d'assurance concernée"},
                "client_type": {"type": "string", "enum": ["PARTICULIER", "ENTREPRISE"],
                                "description": "Particulier ou entreprise, si c'est clair"},
                "company_name": {"type": "string", "description": "Nom de l'entreprise"},
                "vehicle": {"type": "string", "description": "Marque et modèle du véhicule"},
                "vehicle_year": {"type": "integer", "description": "Année du véhicule"},
                "vehicle_value": {"type": "string", "description": "Valeur du véhicule, avec les mots du client"},
                "vehicles_count": {"type": "integer", "description": "Nombre de véhicules (flotte)"},
                "usage": {"type": "string", "description": "Usage : privé, professionnel, taxi, transport…"},
                "coverage": {"type": "string", "description": "Couverture souhaitée, avec les mots du client (tiers, tous risques…)"},
                "persons_count": {"type": "integer", "description": "Nombre de personnes à assurer"},
                "ages": {"type": "string", "description": "Âges des personnes à assurer"},
                "occupancy": {"type": "string", "description": "Propriétaire ou locataire"},
                "housing_type": {"type": "string", "description": "Type de logement : appartement, maison, villa…"},
                "destination": {"type": "string", "description": "Pays de destination du voyage"},
                "travel_dates": {"type": "string", "description": "Dates ou durée du voyage"},
                "objective": {"type": "string", "description": "Objectif : épargne, retraite, études, obsèques, protection des proches"},
                "age": {"type": "integer", "description": "Âge du client"},
                "children_count": {"type": "integer", "description": "Nombre d'enfants à assurer"},
                "activity": {"type": "string", "description": "Activité de l'entreprise"},
                "employees": {"type": "integer", "description": "Nombre de salariés"},
                "premises": {"type": "string", "description": "Locaux à assurer : type et ville"},
                "goods": {"type": "string", "description": "Marchandises transportées"},
                "route": {"type": "string", "description": "Trajet et mode de transport"},
                "description": {"type": "string", "description": "Besoin décrit par le client (branche AUTRE)"},
                "current_insurer": {"type": "string", "description": "Assureur actuel, s'il en a un"},
                "current_expiry": {"type": "string", "description": (
                    "Date d'échéance de son contrat actuel, au format AAAA-MM-JJ, calculée avec le CALENDRIER si "
                    "le client dit « fin du mois » ou « dans deux semaines » ; jamais devinée")},
                "current_term": {"type": "string", "enum": ["MENSUEL", "TRIMESTRIEL", "SEMESTRIEL", "ANNUEL"],
                                 "description": "Durée de son contrat actuel, s'il la donne"},
                "risk_country": {"type": "string", "description": (
                    "Pays où se trouve ce qu'il faut assurer (véhicule, logement, entreprise, marchandises), si le "
                    "client le dit")},
                "budget": {"type": "string", "description": "Budget que le client envisage, avec ses mots (ne le répète jamais)"},
                "payment_wish": {"type": "string", "description": "Ce que le client souhaite pour le paiement, avec ses mots"},
                "consent": {"type": "boolean", "description": (
                    "true SEULEMENT si le client vient d'accepter clairement que sa demande et ses informations "
                    "soient transmises au conseiller du cabinet")},
            },
            "required": ["branch"],
        },
    },
    {
        # Lot 26c — envoyer la vraie photo d'un produit (boutique en ligne et concession).
        "name": "send_product_images",
        "description": (
            "Montre au client, sur WhatsApp, jusqu'à 10 produits du catalogue en CARTES : la vraie photo, le nom, "
            "un détail utile et un bouton « Ça m'intéresse » (lot 76). À utiliser dès que tu présentes des produits "
            "(« vous avez des robes ? ») ou quand le client demande une photo. Les cartes partent juste après ta "
            "réponse : ta réponse est alors une courte phrase d'introduction, sans lister les produits ni leurs prix. "
            "Ne dis jamais que tu ne peux pas envoyer de photo avant d'avoir essayé : si un produit n'en a pas, "
            "l'outil te le dit (cite-le alors simplement dans ta réponse)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "product_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "UUID des produits (10 maximum), tels que renvoyés par search_products",
                },
            },
            "required": ["product_ids"],
        },
    },
    {
        # Lot 137 — éditeur de logiciel seulement : le lien d'essai PERSONNEL du client (suivi).
        "name": "send_trial_link",
        "description": (
            "Donne le lien personnel du client pour s'inscrire à l'essai gratuit du logiciel. À utiliser quand le "
            "client veut essayer ou s'inscrire. Recopie le lien renvoyé tel quel dans ta réponse, jamais un autre. "
            "S'il n'y a pas de lien d'essai, l'outil le dit : propose alors une démonstration."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]
