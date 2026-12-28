# Alerte mandats

Vérifie deux fois par jour le calendrier FFTA et envoie une notification sur votre téléphone pour chaque nouveau mandat.

## Installation
1. Installez l'application **ntfy** (Android ou iPhone) et abonnez-vous à un sujet au nom difficile à deviner, par exemple `mandats-` suivi de chiffres au hasard.
2. Sur github.com, créez un dépôt et déposez-y le contenu de ce dossier, en conservant `.github/workflows/alerte.yml`.
3. Dans Settings > Secrets and variables > Actions, créez le secret `NTFY_TOPIC` avec le nom de votre sujet.
4. Onglet Actions > Alerte mandats > Run workflow. Vous devez recevoir « Alerte mandats activée ».

## L'application sur l'iPhone
1. Sur GitHub : Settings > Pages > « Deploy from a branch », branche `main`, dossier `/docs` (avec un compte gratuit, le dépôt doit être public).
2. Ouvrez dans Safari l'adresse affichée par GitHub.
3. Touchez Partager puis « Sur l'écran d'accueil ».

La liste apparaît après un premier lancement réussi dans l'onglet Actions. Les notifications arrivent par l'application ntfy.

## Sources
FFTA, Inscript'Arc, comité de l'Essonne, comités de la Manche et du Calvados, comité régional de Normandie. Le comité régional couvre toute la Normandie, sans filtre par département.

Pour ajouter un comité, ajoutez une ligne dans `sources.json`. La page doit contenir un tableau avec des colonnes « Date », « Nom de l'épreuve » et un lien « Mandat » ou « Invitation ». Les adresses « calendrier hivernal » seront à remplacer à chaque saison.

Une même compétition peut apparaître deux fois si deux sites publient des fichiers différents.

## Réglages
Dans `alerte.yml` : `DEPARTEMENTS` (par défaut Île-de-France, Manche, Calvados, Orne), `PRIORITE` (départements affichés en premier, avec notification prioritaire) et `DISCIPLINES`.

## Essai sur votre ordinateur
    pip install requests beautifulsoup4
    python alerte.py
Sans `NTFY_TOPIC`, les messages s'affichent dans le terminal.
