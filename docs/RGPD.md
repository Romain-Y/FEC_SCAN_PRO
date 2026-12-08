# Données personnelles et obligations légales — à compléter

> Ce document est une **base de travail**, pas un avis juridique. Faites-le relire avant la mise en ligne
> publique (CNIL : https://www.cnil.fr, modèles et guides pour les petites structures).
> Les passages entre crochets `[…]` sont à remplir.

## 1. Données traitées par FEC SCAN PRO

| Donnée | Origine | Conservation actuelle |
|---|---|---|
| Identifiant, e-mail, mot de passe (haché) des comptables | inscription | jusqu'à suppression du compte |
| Nom et SIREN des clients audités | saisie / nom du fichier | tant que des audits existent pour ce client |
| Fichier FEC complet | envoi par le comptable | **non conservé** : analysé en mémoire puis abandonné |
| Lignes d'écritures en anomalie (date, compte, libellé, montants…) | moteur d'audit | jusqu'à suppression de l'audit |
| Commentaires de revue | saisie du comptable | jusqu'à suppression de l'audit |
| Écritures de correction (comptes, tiers, libellés, montants) | moteur d'audit / comptable | jusqu'à suppression de l'audit |
| Jeton d'API Pennylane du comptable | saisie du comptable | **chiffré**, jusqu'à sa suppression par le comptable |
| Identifiant de la société dans Pennylane | saisie du comptable | avec le dossier client |

Les libellés d'écritures et les comptes auxiliaires peuvent contenir des noms de personnes physiques
(clients, fournisseurs, salariés) : ce sont des données personnelles au sens du RGPD.

## 2. Rôles

- Le **cabinet d'expertise comptable** qui utilise l'outil est **responsable de traitement** pour les données
  de ses clients.
- L'éditeur de FEC SCAN PRO est **sous-traitant** (article 28 du RGPD) : il traite ces données uniquement
  pour fournir le service. Un contrat de sous-traitance (DPA) doit être signé avec chaque cabinet client.
- L'hébergeur (`[nom de l'hébergeur]`) est un sous-traitant ultérieur.
- **Pennylane** : à la demande du comptable, les écritures validées sont transmises au logiciel Pennylane qu'utilise déjà
  le cabinet. Pennylane agit pour le compte du cabinet (contrat entre le cabinet et Pennylane) ; FEC SCAN PRO
  n'y envoie que les écritures explicitement validées et envoyées par le comptable.

## 3. Mesures déjà en place dans l'application

- Accès par compte individuel, mots de passe hachés (PBKDF2) et règles de robustesse.
- Chaque comptable ne voit que ses propres dossiers et audits.
- Limitation des tentatives de connexion.
- HTTPS obligatoire en production (HSTS), cookies sécurisés.
- Le fichier FEC n'est jamais enregistré sur le disque ni en base.
- Suppression d'un audit (et de ses anomalies) depuis l'interface.
- Jetons Pennylane chiffrés en base (Fernet), jamais réaffichés ni journalisés ; suppression possible à tout moment.

## 4. Points restant à traiter

- [ ] **Durée de conservation** : fixer une durée (par exemple `[X]` ans après l'audit) et mettre en place la
      suppression automatique des audits plus anciens.
- [ ] **Suppression de compte** à la demande de l'utilisateur (aujourd'hui : via l'administration Django).
- [ ] **Registre des traitements** (modèle CNIL).
- [ ] **Contrat de sous-traitance** type pour les cabinets clients.
- [ ] Hébergement dans l'Union européenne, sauvegardes chiffrées.

---

## Modèle — Mentions légales

**Éditeur du site** : `[Nom / raison sociale]`, `[statut juridique]`, `[adresse]`, `[SIREN]`,
contact : `[adresse e-mail]`. Directeur de la publication : `[nom]`.

**Hébergeur** : `[nom]`, `[adresse]`, `[téléphone]`.

## Modèle — Politique de confidentialité (résumé)

FEC SCAN PRO permet aux cabinets d'expertise comptable d'analyser les Fichiers des Écritures Comptables
de leurs clients. Nous traitons les données d'identification des utilisateurs (identifiant, e-mail) pour
gérer leur compte, et les anomalies détectées dans les FEC pour fournir le service d'audit. Le fichier FEC
lui-même n'est pas conservé.

Base légale : exécution du contrat avec le cabinet utilisateur.
Durée de conservation : `[à définir]`.
Destinataires : le cabinet utilisateur uniquement ; hébergeur `[nom]`.
Vos droits (accès, rectification, effacement, limitation, opposition, portabilité) s'exercent auprès de
`[adresse e-mail]`. Vous pouvez saisir la CNIL (www.cnil.fr).
