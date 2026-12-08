# FEC SCAN PRO — Audit automatisé des Fichiers des Écritures Comptables

Application web (Django REST + React) qui analyse un Fichier des Écritures Comptables (FEC, format DGFiP) et détecte les anomalies comptables et fiscales.

Projet annuel de certification Bachelor 3 Intelligence Artificielle & Data.

- **URL publique :** https://fecscan.fr
- **Code source :** https://github.com/Romain-Y/FEC_SCAN_PRO

---

## 1. Architecture

| Couche | Technologies |
|---|---|
| Frontend | React 19, Vite, Tailwind CSS, Recharts |
| API | Python 3.12+, Django 6, Django REST Framework, JWT (SimpleJWT) |
| Moteur d'audit | Pandas |
| Base de données | PostgreSQL 14+ (SQLite possible en développement) |
| Rapports | Excel (XlsxWriter), PDF (ReportLab) |

```
backend/
  core/          configuration Django (settings lus depuis les variables d'environnement)
  api/
    audit_logic.py   moteur d'audit (chargement du FEC + règles)
    views.py         routes de l'API
    models.py        DossierClient, AuditFEC, Anomalie
    tests/           tests automatisés
frontend/
  src/api.js     client HTTP (URL de l'API, jetons, renouvellement de session)
  src/App.jsx    application
  src/Login.jsx  connexion / inscription
```

---

## 2. Prérequis

- Python 3.12 ou supérieur
- Node.js 20 ou supérieur
- PostgreSQL 14 ou supérieur (facultatif en local : SQLite est utilisé si `POSTGRES_DB` n'est pas défini)

---

## 3. Installation en local

```bash
git clone https://github.com/Romain-Y/FEC_SCAN_PRO.git
cd FEC_SCAN_PRO
```

### Base de données (PostgreSQL)

```bash
psql -U postgres -c "CREATE DATABASE fec_db;"
```

Les tables sont créées par les migrations Django (étape suivante), aucun script SQL n'est nécessaire.

### Backend

```bash
cd backend
python -m venv venv
# Windows : venv\Scripts\activate
# Linux / macOS :
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # puis renseigner DJANGO_SECRET_KEY et POSTGRES_PASSWORD
python manage.py migrate
python manage.py createsuperuser   # facultatif : accès à /admin
python manage.py runserver
```

L'API est disponible sur http://127.0.0.1:8000/api/.

### Frontend (second terminal)

```bash
cd frontend
cp .env.example .env.local    # URL de l'API
npm install
npm run dev
```

L'application est disponible sur http://localhost:5173.

### Tests

```bash
cd backend && python manage.py test api
cd frontend && npm run lint && npm run build
```

---

## 4. Variables d'environnement

Toutes les valeurs sensibles sont lues dans `backend/.env` (jamais commité). Voir `backend/.env.example`.

| Variable | Rôle |
|---|---|
| `DJANGO_DEBUG` | `True` en développement, `False` en production |
| `DJANGO_SECRET_KEY` | clé secrète Django (obligatoire si `DJANGO_DEBUG=False`) |
| `DJANGO_ALLOWED_HOSTS` | noms de domaine servis, ex. `fecscan.fr` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | connexion PostgreSQL |
| `CORS_ALLOWED_ORIGINS` | URL du frontend autorisées à appeler l'API |
| `FEC_MAX_UPLOAD_MB` | taille maximale d'un FEC (50 Mo par défaut) |
| `JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS` | durée de vie des jetons de connexion |

Côté frontend : `VITE_API_URL` (voir `frontend/.env.example`).

---

## 5. API

| Méthode | Route | Accès | Rôle |
|---|---|---|---|
| GET | `/api/test/` | public | contrôle de santé |
| POST | `/api/register/` | public, limité | création d'un compte comptable |
| POST | `/api/token/` | public, limité | connexion (jetons JWT) |
| POST | `/api/token/refresh/` | public | renouvellement du jeton |
| POST | `/api/upload/` | connecté | analyse d'un FEC et enregistrement de l'audit |
| GET | `/api/historique/` | connecté | audits du comptable connecté |
| POST | `/api/export/excel/` | connecté | rapport Excel |
| POST | `/api/export/pdf/` | connecté | rapport PDF |

---

## 6. Fonctionnalités

### Contrôles d'intégrité
- Lecture automatique du séparateur (tabulation, `;`, `|`, `,`) et de l'encodage.
- Présence des colonnes principales du format DGFiP.
- Équilibre global débit / crédit.

### Règles d'audit
| Règle | Gravité |
|---|---|
| Compte d'attente 471 non soldé | Critique |
| Solde de caisse (53) négatif | Critique |
| Doublons suspects (même date, compte, montant, libellé) | Haute |
| Libellés à risque fiscal (amende, pénalité, majoration…) | Haute |
| Écritures hors de l'exercice | Haute |
| Écritures de charges ou d'immobilisations passées un dimanche | Moyenne |
| Montants ronds sur des charges ≥ 500 € | Moyenne |
| Fournisseurs (401) au solde débiteur | Moyenne |
| Clients (411) au solde créditeur | Moyenne |

### Application
- Comptes comptables avec connexion sécurisée (JWT, renouvellement automatique de la session).
- Dossiers clients identifiés par SIREN (contrôle de validité) et propres à chaque comptable.
- Tableau de bord : synthèse, graphique par gravité, filtres, pagination.
- Historique des audits.
- Exports Excel et PDF.

---

## 7. Sécurité

- Aucun secret dans le code : configuration par variables d'environnement.
- Toutes les routes exigent une connexion, sauf santé, inscription et connexion.
- Limitation des tentatives de connexion / inscription et du nombre d'analyses.
- Chaque comptable ne voit que ses propres dossiers et audits.
- Contrôle de l'extension et de la taille des fichiers envoyés.
- En production (`DJANGO_DEBUG=False`) : HTTPS forcé, HSTS, cookies sécurisés.
- Les fichiers FEC ne sont pas conservés : seules les anomalies détectées sont enregistrées.
