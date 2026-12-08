"""
Génération d'un FEC fictif de démonstration (exercice 2025).

L'entreprise, les tiers et le SIREN sont inventés. Le fichier contient des
écritures courantes (ventes, achats, banque, caisse) et, volontairement, au
moins un exemple de chaque anomalie détectée par le moteur d'audit. Il sert
aux tests automatisés et aux démonstrations.
"""
import random
from datetime import date, timedelta

from .audit_logic import COLONNES_DGFIP, jours_feries


def siren_fictif():
    """SIREN commençant par 99999999, complété par sa clé de Luhn."""
    base = "99999999"
    for cle in range(10):
        candidat = base + str(cle)
        total = 0
        for i, ch in enumerate(reversed(candidat)):
            n = int(ch) * (2 if i % 2 else 1)
            total += n - 9 if n > 9 else n
        if total % 10 == 0:
            return candidat
    raise AssertionError("clé introuvable")


SIREN_DEMO = siren_fictif()
NOM_FICHIER_DEMO = f"{SIREN_DEMO}FEC20251231.txt"

JOURNAUX = {
    "AN": "A-NOUVEAUX", "VT": "VENTES", "AC": "ACHATS",
    "BQ": "BANQUE", "CA": "CAISSE", "OD": "OPERATIONS DIVERSES",
}
COMPTES = {
    "101000": "Capital", "401000": "Fournisseurs", "411000": "Clients",
    "44566": "TVA déductible sur biens et services", "44571": "TVA collectée",
    "471000": "Compte d'attente", "512000": "Banque", "530000": "Caisse",
    "601000": "Achats de matières premières", "606100": "Fournitures non stockables",
    "613200": "Locations immobilières", "622600": "Honoraires", "625100": "Voyages et déplacements",
    "671200": "Pénalités et amendes", "706000": "Prestations de services",
    "218300": "Matériel de bureau",
}
FOURNISSEURS = [("F001", "MINOTERIE DU NORD"), ("F002", "BUREAU PLUS"), ("F003", "SCI LES TILLEULS"), ("F004", "CABINET CONSEIL EXPERT")]
CLIENTS = [("C001", "HOTEL DU PARC"), ("C002", "RESTAURANT LE MOULIN"), ("C003", "EPICERIE CENTRALE")]


def _jour_ouvre(d):
    while d.weekday() >= 5 or d in jours_feries(d.year):
        d += timedelta(days=1)
    return d


class _Journal:
    def __init__(self):
        self.ecritures = []  # (date, journal, [lignes])

    def ecriture(self, journal, jour, lignes, piece, date_piece=None):
        self.ecritures.append({"date": jour, "journal": journal, "lignes": lignes, "piece": piece, "date_piece": date_piece or jour})

    def exporter(self, sauts=()):
        self.ecritures.sort(key=lambda e: (e["journal"] != "AN", e["date"] if isinstance(e["date"], date) else date(2025, 6, 30)))
        sortie = ["\t".join(COLONNES_DGFIP)]
        numero = 0
        for e in self.ecritures:
            numero += 1
            while numero in sauts:
                numero += 1
            jour = e["date"].strftime("%Y%m%d") if isinstance(e["date"], date) else e["date"]
            for compte, aux, libelle, debit, credit in e["lignes"]:
                aux_num, aux_lib = aux if aux else ("", "")
                sortie.append("\t".join([
                    e["journal"], JOURNAUX[e["journal"]], str(numero), jour, compte, COMPTES[compte],
                    aux_num, aux_lib, e["piece"], e["date_piece"].strftime("%Y%m%d"), libelle,
                    f"{debit:.2f}".replace(".", ","), f"{credit:.2f}".replace(".", ","),
                    "", "", jour if len(jour) == 8 else "", "", "",
                ]))
        return ("\r\n".join(sortie) + "\r\n").encode("utf-8")


def generer_fec_demo(graine=2025):
    rnd = random.Random(graine)
    j = _Journal()

    # À-nouveaux
    j.ecriture("AN", date(2025, 1, 1), [
        ("512000", None, "Reprise solde banque", 18_500.00, 0),
        ("530000", None, "Reprise solde caisse", 300.00, 0),
        ("101000", None, "Capital social", 0, 18_800.00),
    ], "AN2025")

    # Activité courante : ventes, achats et règlements chaque mois.
    for mois in range(1, 13):
        for n, (code, nom) in enumerate(CLIENTS):
            ht = round(rnd.uniform(800, 4500), 2) + 0.37
            tva = round(ht * 0.20, 2)
            jour = _jour_ouvre(date(2025, mois, 3 + 6 * n))
            piece = f"FV{mois:02d}{n + 1:02d}"
            j.ecriture("VT", jour, [
                ("411000", (code, nom), f"Facture {piece} {nom}", ht + tva, 0),
                ("706000", None, f"Facture {piece} {nom}", 0, ht),
                ("44571", None, f"TVA facture {piece}", 0, tva),
            ], piece)
            reglement = _jour_ouvre(jour + timedelta(days=20))
            if reglement.year == 2025:
                j.ecriture("BQ", reglement, [
                    ("512000", None, f"Règlement {nom} {piece}", ht + tva, 0),
                    ("411000", (code, nom), f"Règlement {nom} {piece}", 0, ht + tva),
                ], f"RC{piece}")

        for n, (code, nom, compte, libelle) in enumerate([
            ("F001", "MINOTERIE DU NORD", "601000", "Farine et matières premières"),
            ("F002", "BUREAU PLUS", "606100", "Fournitures de bureau"),
        ]):
            ht = round(rnd.uniform(300, 1800), 2) + 0.41
            tva = round(ht * 0.20, 2)
            jour = _jour_ouvre(date(2025, mois, 5 + 7 * n))
            piece = f"FA{mois:02d}{n + 1:02d}"
            j.ecriture("AC", jour, [
                (compte, None, f"{libelle} {nom}", ht, 0),
                ("44566", None, f"TVA {piece}", tva, 0),
                ("401000", (code, nom), f"{libelle} {nom}", 0, ht + tva),
            ], piece)
            paiement = _jour_ouvre(jour + timedelta(days=15))
            if paiement.year == 2025:
                j.ecriture("BQ", paiement, [
                    ("401000", (code, nom), f"Paiement {nom} {piece}", ht + tva, 0),
                    ("512000", None, f"Paiement {nom} {piece}", 0, ht + tva),
                ], f"VR{piece}")

        recette = round(rnd.uniform(150, 400), 2) + 0.15
        j.ecriture("CA", _jour_ouvre(date(2025, mois, 25)), [
            ("530000", None, "Recettes comptoir", recette, 0),
            ("706000", None, "Recettes comptoir", 0, round(recette / 1.2, 2)),
            ("44571", None, "TVA recettes comptoir", 0, round(recette - recette / 1.2, 2)),
        ], f"Z{mois:02d}")

    # ---------------- Anomalies volontaires ----------------
    sci = ("F003", "SCI LES TILLEULS")
    cabinet = ("F004", "CABINET CONSEIL EXPERT")
    minoterie = ("F001", "MINOTERIE DU NORD")
    hotel = ("C001", "HOTEL DU PARC")

    # Écriture déséquilibrée (TVA saisie avec une erreur de 1 €).
    j.ecriture("AC", date(2025, 3, 18), [
        ("606100", None, "Fournitures atelier BUREAU PLUS", 250.00, 0),
        ("44566", None, "TVA FA0399", 50.00, 0),
        ("401000", ("F002", "BUREAU PLUS"), "Fournitures atelier BUREAU PLUS", 0, 299.00),
    ], "FA0399")

    # Compte d'attente jamais soldé.
    j.ecriture("BQ", date(2025, 9, 9), [
        ("471000", None, "Virement reçu non identifié", 0, 640.00),
        ("512000", None, "Virement reçu non identifié", 640.00, 0),
    ], "VRNI0909")

    # Caisse négative : retrait d'espèces supérieur au solde.
    j.ecriture("CA", date(2025, 2, 11), [
        ("625100", None, "Frais de déplacement salon", 2_450.35, 0),
        ("530000", None, "Frais de déplacement salon", 0, 2_450.35),
    ], "NDF0211")

    # Date illisible.
    j.ecriture("OD", "2025-13-45", [
        ("606100", None, "Petit équipement", 85.40, 0),
        ("512000", None, "Petit équipement", 0, 85.40),
    ], "TK1345", date_piece=date(2025, 6, 30))

    # Écriture hors exercice.
    j.ecriture("AC", date(2026, 1, 14), [
        ("606100", None, "Fournitures janvier BUREAU PLUS", 120.50, 0),
        ("44566", None, "TVA FA2601", 24.10, 0),
        ("401000", ("F002", "BUREAU PLUS"), "Fournitures janvier BUREAU PLUS", 0, 144.60),
    ], "FA2601")

    # Doublon : la même facture saisie deux fois.
    for _ in range(2):
        j.ecriture("AC", date(2025, 4, 16), [
            ("601000", None, "Farine lot 2025-042 MINOTERIE DU NORD", 1_234.56, 0),
            ("44566", None, "TVA FA0442", 246.91, 0),
            ("401000", minoterie, "Farine lot 2025-042 MINOTERIE DU NORD", 0, 1_481.47),
        ], "FA0442")
    # … et réglée une seule fois : le second exemplaire reste dû (pas de fournisseur débiteur).

    # Amende passée en charge.
    j.ecriture("BQ", date(2025, 5, 20), [
        ("671200", None, "AMENDE stationnement camion", 135.00, 0),
        ("512000", None, "AMENDE stationnement camion", 0, 135.00),
    ], "ANTAI0520")

    # Loyer sans TVA (à vérifier) et montant rond (honoraires).
    j.ecriture("AC", date(2025, 6, 2), [
        ("613200", None, "Loyer juin local commercial", 1_150.75, 0),
        ("401000", sci, "Loyer juin local commercial", 0, 1_150.75),
    ], "LOY0625")
    j.ecriture("AC", date(2025, 10, 6), [
        ("622600", None, "Honoraires mission conseil", 3_000.00, 0),
        ("44566", None, "TVA honoraires", 600.00, 0),
        ("401000", cabinet, "Honoraires mission conseil", 0, 3_600.00),
    ], "HON1025")

    # Pièce datée après l'écriture.
    j.ecriture("AC", date(2025, 7, 1), [
        ("606100", None, "Cartouches imprimante BUREAU PLUS", 96.20, 0),
        ("44566", None, "TVA FA0712", 19.24, 0),
        ("401000", ("F002", "BUREAU PLUS"), "Cartouches imprimante BUREAU PLUS", 0, 115.44),
    ], "FA0712", date_piece=date(2025, 7, 22))

    # Achat d'immobilisation un jour férié (14 juillet).
    j.ecriture("BQ", date(2025, 7, 14), [
        ("218300", None, "Ordinateur portable", 1_049.17, 0),
        ("44566", None, "TVA ordinateur", 209.83, 0),
        ("512000", None, "Ordinateur portable", 0, 1_259.00),
    ], "CB0714")

    # Libellé vague.
    j.ecriture("OD", date(2025, 11, 28), [
        ("606100", None, "DIVERS", 47.90, 0),
        ("512000", None, "DIVERS", 0, 47.90),
    ], "OD1128")

    # Fournisseur débiteur : acompte versé sans facture.
    j.ecriture("BQ", date(2025, 12, 10), [
        ("401000", sci, "Acompte loyer janvier 2026", 1_150.75 + 900.00, 0),
        ("512000", None, "Acompte loyer janvier 2026", 0, 1_150.75 + 900.00),
    ], "VRSCI1210")

    # Client créditeur : règlement reçu en double.
    j.ecriture("BQ", date(2025, 8, 26), [
        ("512000", None, "Règlement HOTEL DU PARC en double", 980.00, 0),
        ("411000", hotel, "Règlement HOTEL DU PARC en double", 0, 980.00),
    ], "RCDBL0826")

    # Numérotation : deux écritures manquantes (n° 40 et 41).
    return j.exporter(sauts={40, 41})
