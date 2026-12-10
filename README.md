# FEC SCAN PRO — Audit automatisé des Fichiers des Écritures Comptables

Application web destinée aux cabinets d'expertise comptable : elle analyse le Fichier des Écritures Comptables (FEC, format DGFiP) d'un client, détecte les anomalies comptables et fiscales, et organise leur revue jusqu'au rapport final.

Projet annuel de certification Bachelor 3 Intelligence Artificielle & Data.

- **URL publique :** https://fecscan.fr
- **Code source :** https://github.com/Romain-Y/FEC_SCAN_PRO

---

## 1. Fonctionnalités

### Analyse du FEC
- Lecture automatique de l'encodage (UTF-8, Windows-1252) et du séparateur (tabulation, `|`, `;`, `,`).
- Montants au format français ou anglais, variante officielle `Montant` / `Sens`.
- Contrôle des **18 colonnes** obligatoires, de l'**équilibre débit / crédit** et de la lisibilité des dates et montants.
- **Exercice** : dates saisies, sinon date de clôture lue dans le nom officiel du fichier (`SIRENFECAAAAMMJJ.txt`), sinon déduite des écritures (exercices décalés compris).
- Environ 6 secondes pour un FEC de 300 000 lignes.

### 15 contrôles, chacun avec son explication et une recommandation

| Gravité | Contrôle |
|---|---|
| Critique | Écriture déséquilibrée · Compte d'attente (471-475) non soldé · Caisse négative |
| Haute | Date absente ou illisible · Écriture hors exercice · Doublon suspect · Charge à risque fiscal (amende, pénalité…) |
| Moyenne | Achat sans TVA déductible · Numérotation discontinue · Pièce postérieure à l'écriture · Opération un dimanche ou un jour férié · Montant rond · Libellé vague · Fournisseur débiteur · Client créditeur |

Conclusion de l'audit : **Conforme**, **Anomalies à examiner** ou **Non conforme** (structure invalide, déséquilibre ou anomalie critique).

### Revue par l'expert-comptable
- Statut par anomalie : à revoir, justifiée, à corriger, corrigée, avec commentaire.
- Revue groupée par contrôle (« tout marquer justifié »), avancement de la revue.
- Filtres par gravité, contrôle et statut, recherche, tri.
- Rapports **PDF** et **Excel** incluant la revue et les commentaires.
- Historique des audits par client, suppression d'un audit.
- FEC fictif de démonstration téléchargeable depuis l'application.

### Écritures de correction, à importer dans le logiciel comptable
Le FEC n'est jamais modifié : une anomalie se corrige par une nouvelle écriture. L'application en propose pour les cas qui s'y prêtent :

| Anomalie | Écriture proposée |
|---|---|
| Doublon (écriture strictement identique) | Contrepassation de la copie |
| Compte d'attente non soldé | Reclassement du solde ; compte définitif à compléter par le comptable |
| Fournisseur débiteur / client créditeur | Reclassement en 409 (acompte versé) / 419 (acompte reçu) |
| Achat sans TVA déductible | Récupération de la TVA (hypothèse TTC à 20 %, à ajuster) |

Les comptes sont repris du plan du client lorsqu'ils y existent. Le comptable modifie librement chaque écriture (comptes, auxiliaires, libellés, montants, date), puis la **valide** ou la **rejette** ; une écriture n'est validable que si elle est complète et équilibrée.
Les écritures validées s'exportent dans le journal choisi (`OD` par défaut) :
- **FEC** (`.txt`, 18 colonnes, tabulation) : importable dans la plupart des logiciels (Sage, Cegid, ACD, EBP, Quadra, Pennylane, MyUnisoft…) ;
- **CSV** (`;`, compatible Excel) : pour les imports paramétrables.

Après import, un nouvel export du FEC depuis le logiciel permet de relancer l'audit pour vérifier les corrections.

### Envoi direct dans Pennylane
Pour les dossiers tenus sur Pennylane, les écritures validées sont créées directement dans la comptabilité du client (API Pennylane v2), sans fichier intermédiaire :
1. **Jeton** : dans Pennylane, *Paramètres du cabinet › Jetons API › Générer un jeton*, avec les droits `journals:readonly`, `ledger_accounts:all` et `ledger_entries:all`. Un jeton propre à une société fonctionne aussi. Le jeton est conservé **chiffré** et n'est plus jamais affiché.
2. **Société** : avec un jeton cabinet, l'identifiant de la société dans Pennylane (mémorisé pour le dossier).
3. **Correspondance** : l'application cherche chaque compte dans le plan Pennylane du client (numéro identique ou équivalent, tiers retrouvé par son nom) et ne présélectionne que les correspondances sûres ; le comptable choisit les autres (par exemple entre deux variantes de TVA). Un compte général absent peut être créé ; un tiers (401/411) jamais, pour ne pas créer de fournisseur ou de client par erreur.
4. **Envoi** dans le journal choisi (OD proposé), pièce `FECSCAN-<audit>-<écriture>`. Chaque écriture n'est envoyée qu'une fois et n'est plus modifiable ensuite dans FEC SCAN PRO.

---

## 2. Architecture

| Couche | Technologies |
|---|---|
| Frontend | React 19, Vite, Tailwind CSS 4, Recharts |
| API | Python 3.10+, Django 5.2 LTS ou 6, Django REST Framework, JWT (SimpleJWT) |
| Moteur d'audit | Pandas |
| Base de données | PostgreSQL 16 (SQLite possible en développement) |
| Rapports | XlsxWriter, ReportLab |
| Production | Docker Compose, gunicorn, nginx |

```
backend/
  core/settings.py       configuration (lue depuis les variables d'environnement)
  api/audit_logic.py     moteur d'audit : lecture du FEC, exercice, 15 contrôles
  api/pennylane.py       connecteur Pennylane (jeton chiffré, correspondance des comptes, envoi)
  api/corrections.py     propositions d'écritures de correction, fichiers d'import FEC / CSV
  api/demo.py            génération du FEC de démonstration
  api/exports.py         rapports PDF et Excel
  api/views.py           routes de l'API
  api/models.py          DossierClient, AuditFEC, Anomalie, EcritureCorrection, ConnexionPennylane
  api/tests/             tests automatisés
frontend/src/
  api.js                 client HTTP (jetons, renouvellement de session, téléchargements)
  pages/                 Nouvel audit, Audit, Historique
  components/ui.jsx      composants d'interface
docker-compose.yml       PostgreSQL + backend + frontend
DEPLOIEMENT.md           mise en production sur fecscan.fr
docs/RGPD.md             données personnelles, modèles de mentions légales
```

---

## 3. Démarrage rapide avec Docker

```bash
git clone https://github.com/Romain-Y/FEC_SCAN_PRO.git
cd FEC_SCAN_PRO
cp .env.example .env    # renseigner DJANGO_SECRET_KEY et POSTGRES_PASSWORD
                        # pour un essai local en HTTP : DJANGO_SECURE_SSL_REDIRECT=False
docker compose up -d --build
```

L'application est disponible sur http://localhost:8080. Pour la mise en ligne avec HTTPS, voir [DEPLOIEMENT.md](DEPLOIEMENT.md).

---

## 4. Installation pour le développement

Prérequis : Python 3.10+, Node.js 20+, PostgreSQL 14+ (facultatif : SQLite est utilisé si `POSTGRES_DB` n'est pas défini).

### Backend

```bash
cd backend
python -m venv venv
# Windows : venv\Scripts\activate
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # DJANGO_DEBUG=True ; laisser POSTGRES_DB vide pour SQLite
python manage.py migrate
python manage.py createsuperuser   # facultatif : accès à /admin
python manage.py runserver
```

### Frontend (second terminal)

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

L'application est disponible sur http://localhost:5173.

### Tests

```bash
cd backend && python manage.py test api      # 82 tests : contrôles, formats, exercice, corrections, Pennylane (serveur simulé), API
cd frontend && npm run lint && npm run build
```

Les mêmes vérifications tournent automatiquement sur GitHub à chaque push (`.github/workflows/ci.yml`), avec PostgreSQL.

---

## 5. Variables d'environnement

| Variable | Rôle |
|---|---|
| `DJANGO_DEBUG` | `True` en développement, `False` en production |
| `DJANGO_SECRET_KEY` | clé secrète Django (obligatoire si `DJANGO_DEBUG=False`) |
| `DJANGO_ALLOWED_HOSTS` | domaines servis, ex. `fecscan.fr` |
| `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS` | origines autorisées (avec `https://`) |
| `DJANGO_SECURE_SSL_REDIRECT` | redirection HTTPS en production (`True` par défaut) |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | connexion PostgreSQL |
| `FEC_MAX_UPLOAD_MB` | taille maximale d'un FEC (50 Mo par défaut) |
| `JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS` | durée de vie des jetons de connexion |
| `FEC_ENCRYPTION_KEY` | clé de chiffrement des jetons Pennylane (à défaut, dérivée de `DJANGO_SECRET_KEY` : changer l'une ou l'autre oblige à ressaisir les jetons) |
| `PENNYLANE_API_URL` | adresse de l'API Pennylane (par défaut `https://app.pennylane.com/api/external/v2`) |
| `VITE_API_URL` (frontend) | URL de l'API (`/api` en production) |

---

## 6. API

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/test/` | contrôle de santé (public) |
| POST | `/api/register/` · `/api/token/` · `/api/token/refresh/` | inscription, connexion, renouvellement (publics, limités) |
| GET | `/api/moi/` · `/api/regles/` | utilisateur connecté, catalogue des contrôles |
| POST | `/api/upload/` | analyse d'un FEC (`fichier_fec`, `nom_client`, `siren`, `date_debut`, `date_fin`) |
| GET | `/api/historique/` · `/api/dossiers/` | audits et dossiers clients du comptable |
| GET, DELETE | `/api/audits/<id>/` | détail (anomalies et corrections proposées) ou suppression d'un audit |
| POST | `/api/audits/<id>/revue/` | revue groupée (`statut_revue` + `ids` ou `regle`) |
| GET | `/api/audits/<id>/export/pdf/` · `/excel/` | rapports |
| PATCH | `/api/anomalies/<id>/` | statut de revue et commentaire d'une anomalie |
| PATCH | `/api/corrections/<id>/` | modifier, valider (`statut: VALIDEE`), rejeter ou rouvrir une écriture de correction |
| GET | `/api/audits/<id>/corrections/export/fec/` · `/csv/` | écritures validées à importer (`?journal=OD`) |
| GET, PUT, DELETE | `/api/pennylane/connexion/` | jeton Pennylane du comptable (`jeton`), jamais renvoyé |
| POST | `/api/audits/<id>/pennylane/preparer/` | journaux et correspondance proposée des comptes (`company_id`) |
| POST | `/api/audits/<id>/pennylane/envoyer/` | création des écritures validées (`company_id`, `journal_id`, `comptes`) |
| GET | `/api/demo/fec/` | FEC fictif de démonstration |

Toutes les routes, sauf les routes publiques, exigent un jeton JWT. Chaque comptable n'accède qu'à ses propres dossiers.

---

## 7. Sécurité et données

- Aucun secret dans le code : configuration par variables d'environnement.
- Limitation des tentatives de connexion / inscription et du nombre d'analyses.
- Contrôle de l'extension, de la taille et du SIREN (clé de Luhn).
- En production : HTTPS forcé, HSTS, cookies sécurisés, en-têtes de sécurité nginx.
- **Les fichiers FEC ne sont pas conservés** : seules les anomalies détectées sont enregistrées.
- Points RGPD à compléter avant une ouverture au public : voir [docs/RGPD.md](docs/RGPD.md).
