# Mise en production de FEC SCAN PRO

Ce guide met l'application en ligne sur un serveur Linux (VPS) avec Docker, derrière le nom de domaine `fecscan.fr` et un certificat HTTPS.

Architecture déployée :

```
Internet ──HTTPS──> Caddy (certificat automatique) ──> frontend (nginx : React + proxy /api)
                                                            └──> backend (Django + gunicorn) ──> db (PostgreSQL)
```

---

## 1. Prérequis

- Un serveur Linux (Ubuntu 22.04 ou 24.04 recommandé), 2 Go de RAM minimum : OVH, Scaleway, Hetzner, IONOS…
  Pour des données comptables de clients, choisissez un hébergement situé dans l'Union européenne.
- Le nom de domaine `fecscan.fr`, avec accès à sa zone DNS.
- Un accès SSH au serveur.

## 2. DNS

Dans l'interface de votre registrar, créez deux enregistrements pointant vers l'adresse IP du serveur :

| Type | Nom | Valeur |
|---|---|---|
| A | `@` | IP du serveur |
| A | `www` | IP du serveur |

La propagation prend de quelques minutes à quelques heures.

## 3. Installation de Docker sur le serveur

```bash
ssh utilisateur@IP_DU_SERVEUR
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # puis se déconnecter / reconnecter
```

## 4. Récupération du projet et configuration

```bash
git clone https://github.com/Romain-Y/FEC_SCAN_PRO.git
cd FEC_SCAN_PRO
cp .env.example .env
nano .env
```

Dans `.env`, renseignez au minimum :

- `DJANGO_SECRET_KEY` : générez-la avec
  `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
- `POSTGRES_PASSWORD` : un mot de passe long et unique (même commande).
- `FEC_ENCRYPTION_KEY` : clé de chiffrement des jetons Pennylane (même commande). Conservez-la avec vos
  sauvegardes : si elle change, les comptables devront ressaisir leur jeton Pennylane.
- Vérifiez `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` et `CORS_ALLOWED_ORIGINS` (vos domaines).

Le fichier `.env` ne doit jamais être commité ni partagé.

## 5. Démarrage de l'application

```bash
docker compose up -d --build
docker compose ps          # les trois services doivent être « Up »
curl http://localhost:8080/api/test/
```

Les migrations de la base sont appliquées automatiquement au démarrage du backend.

Créez le compte administrateur (accès à `https://fecscan.fr/admin/`) :

```bash
docker compose exec backend python manage.py createsuperuser
```

## 6. HTTPS avec Caddy

Caddy obtient et renouvelle seul le certificat Let's Encrypt.

```bash
sudo apt install -y caddy
sudo nano /etc/caddy/Caddyfile
```

Contenu du `Caddyfile` :

```
fecscan.fr, www.fecscan.fr {
    reverse_proxy localhost:8080
    request_body {
        max_size 60MB
    }
}
```

```bash
sudo systemctl reload caddy
```

Ouvrez `https://fecscan.fr` : la page de connexion doit s'afficher avec le cadenas HTTPS.

Pare-feu : n'ouvrez que SSH, HTTP et HTTPS.

```bash
sudo ufw allow OpenSSH && sudo ufw allow 80 && sudo ufw allow 443 && sudo ufw enable
```

## 7. Mise à jour de l'application

```bash
cd FEC_SCAN_PRO
git pull
docker compose up -d --build
```

## 8. Sauvegardes de la base

Sauvegarde manuelle :

```bash
docker compose exec -T db pg_dump -U fec fec_db | gzip > sauvegarde_$(date +%F).sql.gz
```

Sauvegarde automatique chaque nuit à 2 h (`crontab -e`) :

```
0 2 * * * cd /home/utilisateur/FEC_SCAN_PRO && docker compose exec -T db pg_dump -U fec fec_db | gzip > /home/utilisateur/sauvegardes/fec_$(date +\%F).sql.gz
```

Copiez régulièrement les sauvegardes hors du serveur (stockage objet, autre machine).

Restauration :

```bash
gunzip -c sauvegarde_AAAA-MM-JJ.sql.gz | docker compose exec -T db psql -U fec fec_db
```

## 9. Reprise d'une base existante

Si une base PostgreSQL contient déjà des audits (ancienne version), sauvegardez-la (`pg_dump`), puis
restaurez-la dans le conteneur `db` avant de démarrer le backend : les migrations la mettent à niveau
(chaque dossier client est rattaché au comptable qui l'a audité).

## 10. Vérifications après mise en ligne

- [ ] `https://fecscan.fr` s'affiche en HTTPS, `http://` redirige vers `https://`
- [ ] Création d'un compte, connexion, analyse du FEC de démonstration
- [ ] Export PDF et Excel
- [ ] `https://fecscan.fr/admin/` accessible avec le compte administrateur
- [ ] Sauvegarde nocturne en place et testée une fois en restauration
- [ ] Mentions légales et politique de confidentialité complétées (voir `docs/RGPD.md`)

## Dépannage

| Symptôme | Piste |
|---|---|
| `Bad Request (400)` sur toutes les pages | domaine absent de `DJANGO_ALLOWED_HOSTS` |
| Erreur CSRF dans l'administration | domaine absent de `CSRF_TRUSTED_ORIGINS` (avec `https://`) |
| Redirections en boucle | `DJANGO_SECURE_SSL_REDIRECT=True` sans en-tête `X-Forwarded-Proto` : vérifier le proxy HTTPS |
| `413 Request Entity Too Large` | augmenter `max_size` (Caddy) et `client_max_body_size` (`frontend/nginx.conf`) |
| Le backend redémarre en boucle | `docker compose logs backend` (souvent `DJANGO_SECRET_KEY` ou mot de passe PostgreSQL manquant) |
