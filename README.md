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

## Sources d'offres

| Source | État |
|---|---|
| Adzuna (API officielle, Canada) | Branchée |
| Guichet-Emplois (gouvernement du Canada) | À venir |

Indeed, LinkedIn et Glassdoor interdisent la collecte automatisée : ils ne sont pas moissonnés.

## Tester la v1

Il faut Python 3.11 ou plus récent (https://www.python.org/downloads/, cochez « Add Python to PATH »
sous Windows) et deux clés :
- **Claude** : créez une clé sur https://console.anthropic.com/ (section API Keys).
- **Adzuna** : inscription gratuite sur https://developer.adzuna.com/ pour obtenir `app_id` et `app_key`.

1. Téléchargez le dépôt (bouton vert **Code**, puis **Download ZIP**) et décompressez-le.
2. **Windows** : double-cliquez sur `lancer.bat`. **macOS ou Linux** : lancez `./lancer.sh`.
3. Au premier lancement, un fichier `.env` est créé. Collez-y vos clés, enregistrez, puis relancez.
4. L'application s'ouvre sur http://localhost:8000. Déposez un CV, ajustez les critères, cherchez.

Le fichier `.env` reste sur votre poste : il est exclu du dépôt, qui est public.
Si une clé manque, un avertissement s'affiche en haut de la page.

## Tests

```bash
pytest
```

## Structure

```
app/
  main.py         routes web (/api/cv, /api/search) et page d'accueil
  cv_parser.py    lecture du CV selon son format
  ai.py           extraction du profil par Claude
  matching.py     filtres et score de correspondance
  models.py       profil, critères, offres
  sources/        connecteurs d'offres (Adzuna)
  static/         interface web
tests/
```

## Vie privée (Loi 25)

Le CV contient des renseignements personnels. Ce prototype ne l'enregistre pas et retire les
coordonnées du profil. Avant une mise en service, prévoir le consentement explicite, un
hébergement au Canada et une évaluation des facteurs relatifs à la vie privée (EFVP), puisque
le CV est traité par une API d'IA hors Québec.
