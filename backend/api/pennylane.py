"""Connecteur Pennylane : envoi des écritures de correction validées via l'API v2.

Documentation : https://pennylane.readme.io (API Company v2).
- Un jeton « cabinet » (Paramètres du cabinet > Jetons API) donne accès à toutes les sociétés
  du cabinet : chaque requête précise alors la société dans l'en-tête X-Company-Id.
- Un jeton « société » est lié à une seule société : l'identifiant de société est inutile.
Droits nécessaires : journals:readonly, ledger_accounts:all (ou :readonly sans création de compte),
ledger_entries:all.
"""

import base64
import hashlib
import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

logger = logging.getLogger(__name__)

DELAI = 20  # secondes par requête
LIMITE_COMPTES = 1000


class ErreurPennylane(Exception):
    """Erreur présentable au comptable."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------
# Chiffrement du jeton
# --------------------------------------------------------------------------

def _fernet():
    secret = getattr(settings, "FEC_ENCRYPTION_KEY", "") or settings.SECRET_KEY
    cle = hashlib.sha256(f"pennylane:{secret}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(cle))


def chiffrer(jeton):
    return _fernet().encrypt(jeton.encode()).decode()


def dechiffrer(valeur):
    try:
        return _fernet().decrypt(valeur.encode()).decode()
    except InvalidToken:
        raise ErreurPennylane("Le jeton Pennylane enregistré n'est plus lisible (clé du serveur modifiée) : saisissez-le à nouveau.")


# --------------------------------------------------------------------------
# Client HTTP
# --------------------------------------------------------------------------

def _message_api(corps):
    try:
        donnees = json.loads(corps)
    except (ValueError, TypeError):
        return ""
    if isinstance(donnees, dict):
        return str(donnees.get("error") or donnees.get("message") or "")[:300]
    return ""


class ClientPennylane:
    def __init__(self, jeton, company_id=""):
        self.jeton = jeton
        self.company_id = str(company_id or "").strip()
        self.base = settings.PENNYLANE_API_URL.rstrip("/")

    def _requete(self, methode, chemin, params=None, corps=None, essai=0):
        url = f"{self.base}{chemin}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        entetes = {"Authorization": f"Bearer {self.jeton}", "Accept": "application/json"}
        if self.company_id:
            entetes["X-Company-Id"] = self.company_id
        donnees = None
        if corps is not None:
            donnees = json.dumps(corps).encode()
            entetes["Content-Type"] = "application/json"
        requete = urllib.request.Request(url, data=donnees, headers=entetes, method=methode)
        try:
            with urllib.request.urlopen(requete, timeout=DELAI) as reponse:
                contenu = reponse.read()
                return json.loads(contenu) if contenu else {}
        except urllib.error.HTTPError as e:
            corps_erreur = e.read().decode("utf-8", "replace")
            if e.code == 429 and essai < 2:
                attente = min(float(e.headers.get("Retry-After") or 2), 10)
                time.sleep(attente)
                return self._requete(methode, chemin, params, corps, essai + 1)
            raise ErreurPennylane(self._traduire(e.code, _message_api(corps_erreur)), e.code)
        except (urllib.error.URLError, TimeoutError) as e:
            logger.warning("Pennylane injoignable : %s", e)
            raise ErreurPennylane("Pennylane est injoignable pour le moment. Réessayez dans quelques minutes.")

    def _traduire(self, code, detail):
        if code == 401:
            return "Jeton Pennylane invalide ou expiré : générez-en un nouveau dans Pennylane."
        if code == 403:
            return ("Le jeton Pennylane n'a pas les droits nécessaires (journals:readonly, ledger_accounts:all, "
                    f"ledger_entries:all).{' Détail : ' + detail if detail else ''}")
        if code == 404 and self.company_id:
            return f"Société introuvable dans Pennylane (ID {self.company_id}) ou non gérée par votre cabinet."
        if code == 400 and not self.company_id and "compan" in detail.lower():
            return "Avec un jeton cabinet, indiquez l'identifiant de la société dans Pennylane."
        message = {400: "Requête refusée par Pennylane", 404: "Élément introuvable dans Pennylane",
                   422: "Écriture refusée par Pennylane"}.get(code, f"Erreur Pennylane ({code})")
        return f"{message}{' : ' + detail if detail else '.'}"

    def _liste(self, chemin, params=None, maximum=5000):
        params = dict(params or {})
        elements, curseur = [], None
        while True:
            if curseur:
                params["cursor"] = curseur
            page = self._requete("GET", chemin, params)
            elements.extend(page.get("items") or [])
            curseur = page.get("next_cursor")
            if not page.get("has_more") or not curseur or len(elements) >= maximum:
                return elements

    def journaux(self):
        return self._liste("/journals", {"limit": 100, "sort": "id"})

    def comptes(self, operateur, valeur):
        filtre = json.dumps([{"field": "number", "operator": operateur, "value": valeur}])
        return self._liste("/ledger_accounts", {"limit": LIMITE_COMPTES, "filter": filtre}, maximum=LIMITE_COMPTES)

    def creer_compte(self, numero, libelle):
        return self._requete("POST", "/ledger_accounts", corps={"number": numero, "label": libelle or numero})

    def creer_ecriture(self, corps):
        return self._requete("POST", "/ledger_entries", corps=corps)


# --------------------------------------------------------------------------
# Correspondance des comptes
# --------------------------------------------------------------------------

def _simplifier(texte):
    texte = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


def cle_compte(ligne):
    return f"{ligne['compte']}|{ligne.get('aux_num') or ''}"


def comptes_a_rapprocher(corrections):
    """Comptes distincts (compte général + auxiliaire) utilisés par les écritures à envoyer."""
    vus = {}
    for c in corrections:
        for l in c.lignes:
            vus.setdefault(cle_compte(l), {
                "cle": cle_compte(l), "compte": l["compte"], "compte_lib": l.get("compte_lib", ""),
                "aux_num": l.get("aux_num", ""), "aux_lib": l.get("aux_lib", ""),
            })
    return list(vus.values())


def _candidat(item):
    return {"id": item["id"], "numero": item.get("number", ""), "libelle": item.get("label", ""),
            "tva": item.get("vat_rate", ""), "actif": item.get("enabled", True)}


def rapprocher(client, compte):
    """Cherche dans le plan Pennylane les comptes correspondant à une ligne d'écriture.

    Renvoie (candidats, id suggéré ou None). Une suggestion n'est faite que lorsqu'elle est sûre :
    numéro identique (ou auxiliaire identique / libellé du tiers identique pour un compte de tiers).
    """
    numero, aux = compte["compte"], compte["aux_num"]
    racine = numero[:3]
    trouves = {}

    def ajouter(items):
        for it in items:
            trouves[it["id"]] = it

    if aux:
        ajouter(client.comptes("eq", aux))
        ajouter(client.comptes("start_with", racine))
    else:
        ajouter(client.comptes("eq", numero))
        prefixe = numero.rstrip("0")
        ajouter(client.comptes("start_with", prefixe if len(prefixe) >= 3 else racine))

    cible_num = numero.rstrip("0")
    cible_lib = _simplifier(compte["aux_lib"] if aux else compte["compte_lib"])

    def score(it):
        num = it.get("number", "")
        lib = _simplifier(it.get("label", ""))
        s = 0
        if aux and num == aux:
            s += 100
        if aux and cible_lib and lib and (cible_lib == lib or cible_lib in lib or lib in cible_lib):
            s += 60
        if not aux and num == numero:
            s += 100
        if not aux and num.rstrip("0") == cible_num:
            s += 80
        if it.get("vat_rate") in ("any", None, ""):
            s += 5
        if it.get("enabled", True):
            s += 2
        return s

    classes = sorted(trouves.values(), key=lambda it: (-score(it), it.get("number", "")))
    meilleurs = [it for it in classes if score(it) >= 60]
    suggere = None
    if meilleurs:
        haut = score(meilleurs[0])
        ex_aequo = [it for it in meilleurs if score(it) == haut]
        if len(ex_aequo) == 1:
            suggere = ex_aequo[0]["id"]
    return [_candidat(it) for it in classes[:50]], suggere


def peut_creer(compte):
    """Pennylane crée un fournisseur ou un client derrière tout compte 401/411 : on ne le fait pas automatiquement."""
    return not compte["aux_num"] and not compte["compte"].startswith(("401", "411"))


# --------------------------------------------------------------------------
# Écriture au format de l'API
# --------------------------------------------------------------------------

def _montant(v):
    return f"{float(v):.2f}"


def corps_ecriture(correction, journal_id, correspondance):
    return {
        "date": correction.date_ecriture.isoformat(),
        "label": correction.libelle[:255],
        "journal_id": int(journal_id),
        "piece_number": f"FECSCAN-{correction.audit_id}-{correction.id}",
        "ledger_entry_lines": [
            {
                "debit": _montant(l["debit"]),
                "credit": _montant(l["credit"]),
                "ledger_account_id": int(correspondance[cle_compte(l)]),
                "label": (l.get("libelle") or correction.libelle)[:255],
            }
            for l in correction.lignes
        ],
    }
