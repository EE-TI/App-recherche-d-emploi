# Mettre l'application en ligne sur Azure (gratuit)

Plan gratuit **F1** d'Azure App Service, région **Canada Central** (Toronto).
Aucun serveur à gérer, HTTPS inclus. Limites du plan gratuit : 60 minutes de calcul
par jour et mise en veille après 20 minutes sans visite (la première page met alors
quelques secondes à s'afficher).

Compter environ 30 minutes la première fois.

## 1. Créer le compte Azure

1. Allez sur https://azure.microsoft.com/fr-ca/free/ et cliquez sur **Commencer gratuitement**.
2. Connectez-vous avec un compte Microsoft (ou créez-en un).
3. Une carte de crédit est demandée pour vérifier votre identité. Le plan F1 est gratuit :
   rien n'est facturé tant que vous n'en changez pas.

## 2. Créer l'application web

1. Dans le portail https://portal.azure.com, cliquez sur **Créer une ressource**, puis **Application web**.
2. Remplissez :
   - **Groupe de ressources** : *Créer nouveau*, par exemple `recherche-emploi`.
   - **Nom** : un nom unique, par exemple `recherche-emploi-ccmm`. Ce sera l'adresse
     `https://<nom>.azurewebsites.net` (Azure peut y ajouter un suffixe).
   - **Publier** : Code.
   - **Pile d'exécution** : Python 3.12.
   - **Système d'exploitation** : Linux.
   - **Région** : Canada Central.
   - **Plan de tarification** : choisissez **Gratuit F1**.
3. Cliquez sur **Vérifier + créer**, puis **Créer**. Attendez la fin, puis **Accéder à la ressource**.

## 3. Régler l'application

Dans le menu de gauche de l'application :

1. **Paramètres > Variables d'environnement**, onglet *Paramètres de l'application*.
   Ajoutez chaque ligne avec **+ Ajouter**, puis **Appliquer** :

   | Nom | Valeur |
   |---|---|
   | `RECHERCHE_EMPLOI_MODE` | `en_ligne` |
   | `RECHERCHE_EMPLOI_DATA` | `/home/donnees` |
   | `RECHERCHE_EMPLOI_CODE_INVITATION` | le code à remettre aux membres |
   | `ANTHROPIC_API_KEY` | votre clé Claude |
   | `ADZUNA_APP_ID` | votre identifiant Adzuna |
   | `ADZUNA_APP_KEY` | votre clé Adzuna |
   | `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |

2. **Paramètres > Configuration**, onglet *Paramètres généraux* :
   - **Commande de démarrage** :
     `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*`
   - **Informations d'identification de publication de l'authentification de base SCM** : Activé.
   - Cliquez sur **Enregistrer**.

3. **Vue d'ensemble** : cliquez sur **Télécharger le profil de publication**. Gardez ce fichier
   en lieu sûr : il donne le droit de déployer. Ne le mettez jamais dans le dépôt.

## 4. Relier GitHub

Dans le dépôt GitHub, **Settings > Secrets and variables > Actions** :

1. Onglet **Secrets**, **New repository secret** : nom `AZURE_WEBAPP_PUBLISH_PROFILE`,
   valeur : tout le contenu du fichier téléchargé à l'étape 3.3.
2. Onglet **Variables**, **New repository variable** : nom `AZURE_WEBAPP_NAME`,
   valeur : le nom de l'application (étape 2).

Vous pouvez ensuite supprimer le fichier du profil de publication de votre ordinateur.

## 5. Déployer

1. Onglet **Actions** du dépôt, **Déployer sur Azure**, **Run workflow** (branche `main`).
2. Quand c'est vert, ouvrez `https://<nom>.azurewebsites.net`. Le premier démarrage peut
   prendre une à deux minutes.

Pour chaque nouvelle version : refaites seulement l'étape 5.
