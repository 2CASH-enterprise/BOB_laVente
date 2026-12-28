# Message à CallBoxAI : contrat Bob ↔ CallBoxAI, version 1.1

Bonjour,

Le contrat passe en version 1.1 (fichier `docs/callboxai/bob-callboxai-openapi-v1.yaml` du dépôt de Bob, `version: 1.1.0`). Rien de ce qui marche aujourd'hui ne change. Il y a deux choses à faire chez toi et trois informations.

## À faire

1. **Ajouter `GET /sante`** (sous `/api/bob`, donc `https://api.callbox-ai.com/api/bob/sante`).
   - Signature voix-v1 vérifiée comme pour les autres adresses, avec un corps vide.
   - Réponse 200 `{"ok": true, "version": "1.1"}`, 401 si la signature est refusée.
   - Elle ne renvoie aucune donnée d'agence et ne change rien. Elle sert au bouton « Tester la liaison » du Super Admin de Bob.
2. **Vérifier la signature du webhook de fin d'appel de Retell** (`webhooks.py`, le « TODO » qui reste). Il faut le faire avant de brancher le premier vrai numéro : sans cette vérification, n'importe qui pourrait envoyer un faux appel.

## Pour information

- **Voix** : Retell avec la ligne OVH en SIP, pour la mise en service. La voix « tout Mistral » est abandonnée, parce que sa téléphonie est réservée aux contrats entreprise et ne permet pas de transférer vers un conseiller.
- **`client_connu`** : `/voix/contexte` peut renvoyer `client_connu: true` quand l'appelant a déjà échangé avec l'agence (sur WhatsApp ou lors d'un appel précédent). Dans ce cas, l'agent ne redemande pas tout le projet. Il ne lit jamais à l'appelant ce qui est noté.
- **Agence « téléphone seul »** : une agence peut avoir Bob au téléphone sans Bob sur WhatsApp. `whatsapp_texte` est alors `null`, et l'agent ne donne pas de numéro WhatsApp (la règle 6 ne s'applique pas).

## Ce que Bob voit maintenant

Le Super Admin de Bob affiche les 200 derniers échanges avec CallBoxAI, dans les deux sens. Le journal ne garde que la date, le sens, l'adresse (avec les identifiants masqués), le code, la durée et la cause en clair. Il ne contient jamais de contenu, de numéro ni de secret. Quand Bob refuse une signature, il note la raison : secret absent, version, horodatage, horloge décalée ou signature fausse. Si tu as une erreur 401, dis-le-moi et je te donnerai la cause.

Merci,
Noé — AgenC'AI
