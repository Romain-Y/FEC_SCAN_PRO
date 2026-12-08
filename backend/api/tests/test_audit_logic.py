from datetime import date

import pandas as pd
from django.test import SimpleTestCase

from api.audit_logic import (
    COLONNES_DGFIP,
    REGLES,
    convertir_dates,
    convertir_montants,
    executer_audit_complet,
    jours_feries,
)
from api.demo import NOM_FICHIER_DEMO, SIREN_DEMO, generer_fec_demo


def fec(lignes, sep="\t", colonnes=COLONNES_DGFIP, encodage="utf-8"):
    """Construit un FEC à partir de dictionnaires (colonnes absentes = vides)."""
    sortie = [sep.join(colonnes)]
    for ligne in lignes:
        sortie.append(sep.join(str(ligne.get(c, "")) for c in colonnes))
    return ("\n".join(sortie) + "\n").encode(encodage)


def ecriture(num, jour, comptes, journal="AC", libelle="Facture fournisseur", piece=None, date_piece=None):
    """comptes : liste de (compte, debit, credit)."""
    return [
        {
            "JournalCode": journal, "JournalLib": journal, "EcritureNum": num, "EcritureDate": jour,
            "CompteNum": compte, "CompteLib": compte, "PieceRef": piece or f"P{num}",
            "PieceDate": date_piece or jour, "EcritureLib": libelle,
            "Debit": f"{d:.2f}".replace(".", ","), "Credit": f"{c:.2f}".replace(".", ","),
        }
        for compte, d, c in comptes
    ]


def regles_detectees(resultat):
    return set(resultat["stats"]["par_regle"])


class DemoTests(SimpleTestCase):
    """Le FEC de démonstration contient un exemple de chaque anomalie."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.resultat = executer_audit_complet(generer_fec_demo(), NOM_FICHIER_DEMO)

    def test_lecture(self):
        meta = self.resultat["metadonnees"]
        self.assertTrue(self.resultat["success"])
        self.assertTrue(meta["structure_valide"])
        self.assertEqual(meta["separateur"], "tabulation")
        self.assertEqual(meta["siren_fichier"], SIREN_DEMO)
        self.assertEqual((meta["exercice_debut"], meta["exercice_fin"]), ("2025-01-01", "2025-12-31"))
        self.assertEqual(meta["exercice_source"], "nom du fichier")

    def test_toutes_les_regles_sont_declenchees(self):
        self.assertEqual(regles_detectees(self.resultat), set(REGLES))

    def test_aucun_faux_positif_sur_les_ecritures_courantes(self):
        # Chaque règle est déclenchée uniquement par les écritures piégées.
        attendus = {
            "ECRITURE_DESEQUILIBREE": 3, "COMPTE_ATTENTE": 1, "CAISSE_NEGATIVE": 1, "DATE_INVALIDE": 2,
            "HORS_EXERCICE": 3, "DOUBLON": 6, "LIBELLE_RISQUE": 1, "ACHAT_SANS_TVA": 1,
            "SEQUENCE_DISCONTINUE": 1, "PIECE_POSTERIEURE": 3, "JOUR_NON_OUVRE": 1, "MONTANT_ROND": 1,
            "LIBELLE_VAGUE": 2, "FOURNISSEUR_DEBITEUR": 1, "CLIENT_CREDITEUR": 1,
        }
        self.assertEqual(self.resultat["stats"]["par_regle"], attendus)

    def test_statut_non_conforme(self):
        self.assertEqual(self.resultat["statut"], "NON_CONFORME")
        self.assertFalse(self.resultat["metadonnees"]["equilibre"])

    def test_tri_par_gravite(self):
        ordre = [a["gravite"] for a in self.resultat["anomalies"]]
        rang = {"CRITIQUE": 0, "HAUTE": 1, "MOYENNE": 2}
        self.assertEqual(ordre, sorted(ordre, key=rang.get))

    def test_montant_risque_sans_double_comptage(self):
        # Une ligne signalée par plusieurs règles ne compte qu'une fois.
        lignes = {}
        agrege = 0.0
        for a in self.resultat["anomalies"]:
            if a["ligne"] is None:
                agrege += a["montant"]
            else:
                lignes[a["ligne"]] = a["montant"]
        self.assertAlmostEqual(self.resultat["stats"]["montant_risque"], round(sum(lignes.values()) + agrege, 2))


class LectureTests(SimpleTestCase):
    def test_montants_formats_francais_et_anglais(self):
        s = pd.Series(["1 234,56", "1.234,56", "1234.56", "1,234.56", "-12,5", "", "abc", "1 000,00"])
        self.assertEqual(
            convertir_montants(s).fillna(-999).tolist(),
            [1234.56, 1234.56, 1234.56, 1234.56, -12.5, -999, -999, 1000.0],
        )

    def test_dates_formats(self):
        d = convertir_dates(pd.Series(["20250131", "31/01/2025", "2025-01-31", "", "20251345"]))
        self.assertEqual(d.iloc[0], pd.Timestamp("2025-01-31"))
        self.assertEqual(d.iloc[1], pd.Timestamp("2025-01-31"))
        self.assertEqual(d.iloc[2], pd.Timestamp("2025-01-31"))
        self.assertTrue(pd.isna(d.iloc[3]))
        self.assertTrue(pd.isna(d.iloc[4]))

    def test_separateur_barre_verticale_et_encodage_windows(self):
        contenu = fec(ecriture("1", "20250115", [("606100", 100, 0), ("44566", 20, 0), ("401000", 0, 120)], libelle="Fourniture électricité"), sep="|", encodage="cp1252")
        r = executer_audit_complet(contenu, "fec.txt")
        self.assertTrue(r["success"], r)
        self.assertEqual(r["metadonnees"]["separateur"], "barre verticale")
        self.assertEqual(r["metadonnees"]["encodage"], "windows-1252")
        self.assertEqual(r["metadonnees"]["nb_lignes"], 3)

    def test_variante_montant_sens(self):
        colonnes = [c for c in COLONNES_DGFIP if c not in ("Debit", "Credit")] + ["Montant", "Sens"]
        lignes = [
            {"JournalCode": "AC", "EcritureNum": "1", "EcritureDate": "20250115", "CompteNum": "606100", "EcritureLib": "Achat", "Montant": "100,00", "Sens": "D"},
            {"JournalCode": "AC", "EcritureNum": "1", "EcritureDate": "20250115", "CompteNum": "401000", "EcritureLib": "Achat", "Montant": "100,00", "Sens": "C"},
        ]
        r = executer_audit_complet(fec(lignes, colonnes=colonnes), "fec.txt")
        self.assertTrue(r["success"], r)
        self.assertEqual(r["metadonnees"]["total_debit"], 100.0)
        self.assertEqual(r["metadonnees"]["total_credit"], 100.0)
        self.assertTrue(r["metadonnees"]["structure_valide"])  # variante admise par la DGFiP

    def test_colonnes_manquantes_signalees(self):
        colonnes = ["JournalCode", "EcritureNum", "EcritureDate", "CompteNum", "EcritureLib", "Debit", "Credit"]
        r = executer_audit_complet(fec(ecriture("1", "20250115", [("606100", 10, 0), ("401000", 0, 10)]), colonnes=colonnes), "fec.txt")
        self.assertTrue(r["success"])
        self.assertFalse(r["metadonnees"]["structure_valide"])
        self.assertIn("PieceRef", r["metadonnees"]["colonnes_manquantes"])
        self.assertEqual(r["statut"], "NON_CONFORME")

    def test_fichier_illisible(self):
        for contenu in (b"", b"bonjour\nceci n'est pas un FEC\n", b"a;b;c;d\n1;2;3;4\n"):
            r = executer_audit_complet(contenu, "x.txt")
            self.assertFalse(r["success"])
            self.assertTrue(r["error"])


class ExerciceTests(SimpleTestCase):
    def lignes(self):
        out = []
        for mois, num in ((7, "1"), (12, "2"), (6, "3")):
            annee = 2024 if mois >= 7 else 2025
            out += ecriture(num, f"{annee}{mois:02d}10", [("606100", 10.11, 0), ("44566", 2.02, 0), ("401000", 0, 12.13)])
        return out

    def test_exercice_decale_deduit(self):
        r = executer_audit_complet(fec(self.lignes()), "fec.txt")
        self.assertEqual((r["metadonnees"]["exercice_debut"], r["metadonnees"]["exercice_fin"]), ("2024-07-01", "2025-06-30"))
        self.assertNotIn("HORS_EXERCICE", regles_detectees(r))

    def test_ecriture_isolee_ne_decale_pas_l_exercice(self):
        r = executer_audit_complet(generer_fec_demo(), "fec.txt")
        self.assertEqual((r["metadonnees"]["exercice_debut"], r["metadonnees"]["exercice_fin"]), ("2025-01-01", "2025-12-31"))
        self.assertEqual(r["stats"]["par_regle"]["HORS_EXERCICE"], 3)

    def test_exercice_saisi(self):
        r = executer_audit_complet(fec(self.lignes()), "fec.txt", date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual(r["metadonnees"]["exercice_source"], "saisi")
        self.assertEqual(r["stats"]["par_regle"]["HORS_EXERCICE"], 6)

    def test_exercice_nom_de_fichier(self):
        r = executer_audit_complet(fec(self.lignes()), "123456789FEC20250630.txt")
        self.assertEqual(r["metadonnees"]["exercice_fin"], "2025-06-30")
        self.assertEqual(r["metadonnees"]["exercice_source"], "nom du fichier")


class ReglesTests(SimpleTestCase):
    def test_jours_feries(self):
        feries = jours_feries(2025)
        self.assertIn(date(2025, 4, 21), feries)  # lundi de Pâques
        self.assertIn(date(2025, 5, 29), feries)  # Ascension
        self.assertIn(date(2025, 6, 9), feries)   # lundi de Pentecôte
        self.assertIn(date(2025, 7, 14), feries)
        self.assertNotIn(date(2025, 7, 15), feries)

    def test_fec_propre_conforme(self):
        lignes = ecriture("1", "20250115", [("606100", 100.37, 0), ("44566", 20.07, 0), ("401000", 0, 120.44)], libelle="Fournitures BUREAU PLUS")
        lignes += ecriture("2", "20250120", [("401000", 120.44, 0), ("512000", 0, 120.44)], journal="BQ", libelle="Paiement BUREAU PLUS")
        r = executer_audit_complet(fec(lignes), "fec.txt", date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual(r["stats"]["total_anomalies"], 0, r["anomalies"])
        self.assertEqual(r["statut"], "CONFORME")

    def test_numerotation_alphanumerique_ignoree(self):
        lignes = ecriture("AC0001", "20250115", [("606100", 10.11, 0), ("44566", 2.02, 0), ("401000", 0, 12.13)])
        lignes += ecriture("AC0009", "20250116", [("606100", 10.11, 0), ("44566", 2.02, 0), ("401000", 0, 12.13)], libelle="Autre facture")
        r = executer_audit_complet(fec(lignes), "fec.txt")
        self.assertNotIn("SEQUENCE_DISCONTINUE", regles_detectees(r))

    def test_numerotation_par_journal(self):
        lignes = []
        for journal in ("AC", "VT"):
            for num in ("1", "2", "4"):
                lignes += ecriture(num, "20250115", [("606100", 10.11, 0), ("44566", 2.02, 0), ("401000", 0, 12.13)], journal=journal, libelle=f"Facture {journal}{num}")
        r = executer_audit_complet(fec(lignes), "fec.txt")
        sequences = [a for a in r["anomalies"] if a["regle"] == "SEQUENCE_DISCONTINUE"]
        self.assertEqual(len(sequences), 2)
        self.assertEqual({a["journal"] for a in sequences}, {"AC", "VT"})

    def test_amende_seulement_sur_les_charges(self):
        lignes = ecriture("1", "20250115", [("411000", 50.11, 0), ("706000", 0, 50.11)], journal="VT", libelle="Refacturation amende client")
        r = executer_audit_complet(fec(lignes), "fec.txt")
        self.assertNotIn("LIBELLE_RISQUE", regles_detectees(r))
