"""Serveur Pennylane simulé (API v2) pour les tests : jeton cabinet, X-Company-Id, pagination par curseur,
filtres sur les numéros de compte, contrôle d'équilibre des écritures.

Lancement manuel (tests de l'interface) : python -m api.tests.faux_pennylane 8765
"""

import json
import sys
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

JETON = "jeton-cabinet-de-test-0001"
SOCIETE = "4242"
PREFIXE = "/api/external/v2"


def donnees_initiales():
    return {
        "journaux": [
            {"id": 1, "code": "HA", "label": "Achats", "type": "purchase"},
            {"id": 2, "code": "VT", "label": "Ventes", "type": "sale"},
            {"id": 3, "code": "BQ", "label": "Banque", "type": "bank"},
            {"id": 4, "code": "OD", "label": "Opérations diverses", "type": "misc"},
        ],
        "comptes": [
            {"id": 10, "number": "601000", "label": "Achats de matières premières", "vat_rate": "any"},
            {"id": 11, "number": "445660", "label": "TVA déductible sur ABS", "vat_rate": "any"},
            {"id": 12, "number": "471000", "label": "Compte d'attente", "vat_rate": "any"},
            {"id": 13, "number": "613200", "label": "Locations immobilières", "vat_rate": "FR_200"},
            {"id": 14, "number": "613200", "label": "Locations immobilières (exonéré)", "vat_rate": "exempt"},
            {"id": 30, "number": "401MINO", "label": "Minoterie du Nord", "vat_rate": "any"},
            {"id": 31, "number": "401TILL", "label": "SCI Les Tilleuls", "vat_rate": "any"},
            {"id": 40, "number": "411HOTEL", "label": "Hôtel du Parc", "vat_rate": "any"},
            {"id": 41, "number": "411BOUL", "label": "Boulangerie Martin", "vat_rate": "any"},
        ],
        "ecritures": [],
        "requetes": [],
    }


class Gestionnaire(BaseHTTPRequestHandler):
    etat = None  # partagé par le serveur
    TAILLE_PAGE_JOURNAUX = 3  # pour exercer la pagination

    def log_message(self, *args):
        pass

    def _repondre(self, code, corps):
        contenu = json.dumps(corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def _autoriser(self):
        if self.headers.get("Authorization") != f"Bearer {JETON}":
            self._repondre(401, {"error": "The access token is invalid", "status": 401})
            return False
        societe = self.headers.get("X-Company-Id")
        if not societe:
            self._repondre(400, {"error": "X-Company-Id header is required with a firm token", "status": 400})
            return False
        if societe != SOCIETE:
            self._repondre(404, {"error": "Not Found", "status": 404})
            return False
        return True

    def _compte(self, item):
        return {**item, "country_alpha2": "FR", "enabled": True, "type": "custom", "letterable": False,
                "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}

    def do_GET(self):
        url = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.etat["requetes"].append(("GET", url.path, params))
        if not self._autoriser():
            return
        if url.path == f"{PREFIXE}/journals":
            debut = int(params.get("cursor", 0))
            items = self.etat["journaux"][debut:debut + self.TAILLE_PAGE_JOURNAUX]
            suite = debut + self.TAILLE_PAGE_JOURNAUX
            plus = suite < len(self.etat["journaux"])
            return self._repondre(200, {"items": items, "has_more": plus, "next_cursor": str(suite) if plus else None})
        if url.path == f"{PREFIXE}/ledger_accounts":
            filtres = json.loads(params.get("filter", "[]"))
            items = self.etat["comptes"]
            for f in filtres:
                if f["operator"] == "eq":
                    items = [c for c in items if c["number"] == f["value"]]
                elif f["operator"] == "start_with":
                    items = [c for c in items if c["number"].startswith(f["value"])]
            return self._repondre(200, {"items": [self._compte(c) for c in items], "has_more": False, "next_cursor": None})
        self._repondre(404, {"error": "Not Found", "status": 404})

    def do_POST(self):
        url = urlparse(self.path)
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        self.etat["requetes"].append(("POST", url.path, corps))
        if not self._autoriser():
            return
        if url.path == f"{PREFIXE}/ledger_accounts":
            compte = {"id": 100 + len(self.etat["comptes"]), "number": corps["number"], "label": corps["label"], "vat_rate": "any"}
            self.etat["comptes"].append(compte)
            return self._repondre(201, self._compte(compte))
        if url.path == f"{PREFIXE}/ledger_entries":
            ids_comptes = {c["id"] for c in self.etat["comptes"]}
            if corps.get("journal_id") not in {j["id"] for j in self.etat["journaux"]}:
                return self._repondre(404, {"error": "Journal not found", "status": 404})
            lignes = corps.get("ledger_entry_lines") or []
            if any(l["ledger_account_id"] not in ids_comptes for l in lignes):
                return self._repondre(404, {"error": "Ledger account not found", "status": 404})
            if any(not isinstance(l["debit"], str) or not isinstance(l["credit"], str) for l in lignes):
                return self._repondre(400, {"message": "debit and credit must be strings", "code": "ValidateError"})
            if sum(Decimal(l["debit"]) for l in lignes) != sum(Decimal(l["credit"]) for l in lignes):
                return self._repondre(422, {"error": "Entry lines are not balanced", "status": 422})
            ecriture = {"id": 5000 + len(self.etat["ecritures"]), **corps}
            self.etat["ecritures"].append(ecriture)
            return self._repondre(201, {"id": ecriture["id"], "label": corps["label"], "piece_number": corps.get("piece_number"),
                                        "date": corps["date"], "journal": {"id": corps["journal_id"]}})
        self._repondre(404, {"error": "Not Found", "status": 404})


def demarrer(port=0):
    """Démarre le serveur dans un fil d'exécution ; renvoie (serveur, état, url de base)."""
    etat = donnees_initiales()
    gestionnaire = type("G", (Gestionnaire,), {"etat": etat})
    serveur = ThreadingHTTPServer(("127.0.0.1", port), gestionnaire)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    return serveur, etat, f"http://127.0.0.1:{serveur.server_address[1]}{PREFIXE}"


if __name__ == "__main__":
    serveur, _, url = demarrer(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"Pennylane simulé : {url} (jeton {JETON}, société {SOCIETE})", flush=True)
    threading.Event().wait()
