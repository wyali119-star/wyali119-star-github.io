# CONFIANCE EN DIEU - Gestion des commissions de colis

## Démarrage rapide (Windows)
```powershell
# Dans le dossier du projet
powershell -ExecutionPolicy Bypass -File .\run.ps1
```
Le script va:
- Créer `.env` (depuis `env.example`) et l'ouvrir dans Notepad
- Créer/activer l'environnement virtuel
- Installer les dépendances
- Lancer l'application

Ensuite ouvrez: `http://127.0.0.1:5000`

## Configuration via .env
- Copiez `env.example` en `.env` si non fait par le script
- Remplissez `SECRET_KEY` et éventuellement `DATABASE_URL` (PostgreSQL)

## Déploiement par Internet
- Définissez `SECRET_KEY` et `DATABASE_URL`
- Démarrage: `gunicorn app:app --workers 2 --timeout 120`
- Configurez un Postgres managé (Render/Railway) et les variables d’environnement

## Prérequis
- Python 3.10+
- PowerShell

## Installation (Windows PowerShell)
```powershell
cd C:\Users\HP\Desktop\aliwy
python -m venv .venv
. .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Ouvrez: `http://127.0.0.1:5000`

## Base de données
Par défaut SQLite (`data.db`). Pour PostgreSQL, définissez `DATABASE_URL`:
- `postgresql+psycopg://user:password@host:5432/database_name`

## Première utilisation
1. « Inscription »: le premier compte devient admin automatiquement
2. « Utilisateurs » (admin) pour gérer les rôles

## Fonctionnalités
- Création de commission (N° de suivi auto)
- Filtres (dates, N° véhicule, N° suivi) et recherche
- Reçu imprimable
- Paramètres compagnie
- Authentification (inscription/connexion/déconnexion)
- Rôles admin/agent
- Export Excel selon filtres
- PostgreSQL via SQLAlchemy (fallback SQLite)

# Déploiement sur Firebase Hosting (avec Cloud Run)

Prérequis:
- Compte Google Cloud + Firebase
- gcloud SDK et Firebase CLI installés

Étapes:
1. Activer l'API Cloud Run
```bash
gcloud services enable run.googleapis.com
```
2. Construire et pousser l'image (Artifact Registry)
```bash
gcloud artifacts repositories create ced-repo --repository-format=docker --location=us --description="Repo CED" || true
gcloud auth configure-docker us-docker.pkg.dev
PROJECT_ID=$(gcloud config get-value project)
IMAGE=us-docker.pkg.dev/$PROJECT_ID/ced-repo/ced-app:latest
gcloud builds submit --tag $IMAGE .
```
3. Déployer Cloud Run
```bash
gcloud run deploy ced-app --image $IMAGE --platform managed --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars SECRET_KEY=change-me,DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME
```
4. Configurer Firebase Hosting
```bash
firebase init hosting  # choisissez votre projet
# Acceptez d'utiliser firebase.json existant
firebase deploy --only hosting
```
Le trafic sera redirigé vers votre service Cloud Run (`ced-app`).

Notes:
- Pour persistance fiable, utilisez PostgreSQL managé (Cloud SQL ou autre) et renseignez `DATABASE_URL`.
- Ajustez `region`/`serviceId` dans `firebase.json` si nécessaire.
