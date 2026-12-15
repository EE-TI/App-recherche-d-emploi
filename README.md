# App de recherche d'emploi

Application web qui part d'un CV (PDF, Word, texte ou photo) pour trouver des offres d'emploi
selon vos critères : titre, expérience, région, compétences, salaire, temps plein ou partiel,
présentiel, hybride ou télétravail.

## Fonctionnement

1. Vous déposez votre CV. Il est lu en mémoire et n'est pas conservé.
2. Claude en extrait un profil (titres visés, compétences, années d'expérience, région),
   sans garder le nom, le courriel, le téléphone ni l'adresse.
3. Vous vérifiez et ajustez les critères proposés.
4. L'application interroge les sources d'offres, filtre selon vos critères stricts
   (salaire, horaire, mode de travail) et classe les offres par score de correspondance.
5. Vous gardez les offres intéressantes dans **Mes offres** et suivez chaque candidature
   (à postuler, postulé, entrevue, refus, offre reçue) avec vos notes.

Le profil, les critères et les offres gardées sont mémorisés sur l'ordinateur
(`%APPDATA%\RechercheEmploi` sous Windows). Le bouton « Effacer mon profil » de l'onglet
Paramètres les supprime.

## Sources d'offres

| Source | État |
|---|---|
| Adzuna (API officielle, Canada) | Branchée |
| Guichet-Emplois (gouvernement du Canada) | À venir |

Indeed, LinkedIn et Glassdoor interdisent la collecte automatisée : ils ne sont pas moissonnés.

## Version en ligne (aucune installation)

Chacun ouvre l'application dans son navigateur à partir d'un lien, crée son compte et retrouve
ses données. Les clés Claude et Adzuna sont celles du service : les personnes n'en ont pas besoin.
Les données sont hébergées à Toronto (Fly.io, région `yyz`).

Mise en ligne, une seule fois :
1. Créez un compte sur https://fly.io (carte de crédit demandée ; quelques dollars par mois).
2. Installez `flyctl`, puis dans le dossier du dépôt :
   ```
   fly launch --no-deploy --copy-config --name <nom-choisi> --region yyz
   fly volumes create donnees --region yyz --size 1
   fly secrets set ANTHROPIC_API_KEY=... ADZUNA_APP_ID=... ADZUNA_APP_KEY=...
   fly secrets set RECHERCHE_EMPLOI_CODE_INVITATION=<code à remettre aux membres>
   fly deploy
   ```
3. Le service est alors sur `https://<nom-choisi>.fly.dev`.

Pour les mises à jour depuis GitHub : ajoutez la variable de dépôt `FLY_APP` (le nom choisi) et le
secret `FLY_API_TOKEN` (`fly tokens create deploy`), puis lancez l'action **Déployer la version en ligne**.

Réglages (variables d'environnement) :

| Variable | Rôle |
|---|---|
| `RECHERCHE_EMPLOI_MODE=en_ligne` | Active les comptes (déjà défini dans l'image) |
| `RECHERCHE_EMPLOI_CODE_INVITATION` | Code exigé à l'inscription ; vide = inscription libre |
| `RECHERCHE_EMPLOI_LIMITE_CV` | Analyses de CV par personne et par jour (10 par défaut), pour contenir le coût de l'API Claude |

Avant l'ouverture aux membres : compléter la page `app/static/confidentialite.html`
(personne responsable) et réaliser l'EFVP, puisque le CV est envoyé à une API hors Québec.

## Installer sur Windows

1. Dans l'onglet **Releases** du dépôt (ou l'onglet **Actions**, artefact `installateur-windows`),
   téléchargez `RechercheEmploi-Installateur-x.y.z.exe`.
2. Lancez-le. Aucun droit d'administrateur n'est nécessaire. Windows peut afficher
   « Windows a protégé votre ordinateur » parce que l'installateur n'est pas signé :
   cliquez sur **Informations complémentaires**, puis **Exécuter quand même**.
3. Ouvrez **Recherche d'emploi** depuis le Bureau. L'application s'ouvre dans sa propre fenêtre.
4. Au premier lancement, l'onglet **Paramètres** s'ouvre : collez vos clés Claude et Adzuna,
   puis **Enregistrer**. Elles sont gardées dans le Gestionnaire d'identification de Windows,
   jamais dans un fichier ni dans le dépôt.

Pour publier une nouvelle version de l'installateur : créez une étiquette `v2.0.0` (par exemple)
sur `main`. GitHub Actions construit l'installateur et l'attache à la version.

## Lancer depuis le code source

Il faut Python 3.11 ou plus récent (https://www.python.org/downloads/, cochez « Add Python to PATH »
sous Windows) et deux clés :
- **Claude** : créez une clé sur https://console.anthropic.com/ (section API Keys).
- **Adzuna** : inscription gratuite sur https://developer.adzuna.com/ pour obtenir `app_id` et `app_key`.

1. Téléchargez le dépôt (bouton vert **Code**, puis **Download ZIP**) et décompressez-le.
2. **Windows** : double-cliquez sur `lancer.bat`. **macOS ou Linux** : lancez `./lancer.sh`.
3. L'application s'ouvre sur http://localhost:8000. Saisissez vos clés dans l'onglet **Paramètres**
   (ou dans le fichier `.env` créé au premier lancement), puis déposez un CV et cherchez.

Le fichier `.env` reste sur votre poste : il est exclu du dépôt, qui est public.
Une clé définie dans `.env` a priorité sur celle de l'onglet Paramètres.
Si une clé manque, un avertissement s'affiche en haut de la page.

## Tests

```bash
pytest
```

## Structure

```
app/
  main.py         routes web (CV, recherche, profil, offres gardées, paramètres)
  settings.py     clés API (coffre-fort Windows ou .env) et dossier de données
  storage.py      comptes, profil, critères et offres gardées (SQLite)
  auth.py         comptes et sessions de la version en ligne
  cv_parser.py    lecture du CV selon son format
  ai.py           extraction du profil par Claude
  matching.py     filtres et score de correspondance
  models.py       profil, critères, offres
  sources/        connecteurs d'offres (Adzuna)
  static/         interface web
tests/
recherche_emploi.py   lanceur de bureau (fenêtre de l'application)
packaging/            construction PyInstaller et installateur Inno Setup
.github/workflows/    installateur Windows, image et déploiement en ligne
Dockerfile, fly.toml  version en ligne
```

## Vie privée (Loi 25)

Le CV contient des renseignements personnels. Ce prototype ne l'enregistre pas et retire les
coordonnées du profil. Avant une mise en service, prévoir le consentement explicite, un
hébergement au Canada et une évaluation des facteurs relatifs à la vie privée (EFVP), puisque
le CV est traité par une API d'IA hors Québec.
