import csv
import io
import zipfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from api.audit_logic import charger_fec, executer_audit_complet
from api.corrections import erreur_validation, normaliser_lignes
from api.demo import NOM_FICHIER_DEMO, generer_fec_demo
from api.models import EcritureCorrection

FEC_DEMO = generer_fec_demo()


class PropositionsTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corrections = executer_audit_complet(FEC_DEMO, NOM_FICHIER_DEMO)["corrections"]
        cls.par_regle = {c["regle"]: c for c in cls.corrections}

    def test_regles_couvertes(self):
        self.assertEqual(
            sorted(self.par_regle),
            ["ACHAT_SANS_TVA", "CLIENT_CREDITEUR", "COMPTE_ATTENTE", "DOUBLON", "FOURNISSEUR_DEBITEUR"],
        )

    def test_propositions_equilibrees_sauf_a_completer(self):
        for c in self.corrections:
            if c["statut"] == "PROPOSEE":
                self.assertIsNone(erreur_validation(c["lignes"]), c["titre"])
            else:
                self.assertEqual(c["statut"], "A_COMPLETER")

    def test_doublon_contrepasse_la_seconde_ecriture(self):
        c = self.par_regle["DOUBLON"]
        self.assertIn("AC n° 45", c["titre"])
        fournisseur = next(l for l in c["lignes"] if l["compte"] == "401000")
        self.assertEqual((fournisseur["debit"], fournisseur["credit"], fournisseur["aux_num"]), (1481.47, 0.0, "F001"))

    def test_compte_attente_a_completer(self):
        c = self.par_regle["COMPTE_ATTENTE"]
        self.assertEqual(c["lignes"][0]["compte"], "471000")
        self.assertEqual(c["lignes"][0]["debit"], 640.0)  # solde créditeur → on débite le 471
        self.assertEqual(c["lignes"][1]["compte"], "")

    def test_comptes_adaptes_au_plan_du_client(self):
        comptes = {l["compte"] for c in self.corrections for l in c["lignes"]}
        self.assertIn("409100", comptes)
        self.assertIn("419100", comptes)
        self.assertIn("44566", comptes)  # compte déjà présent dans le FEC, repris tel quel

    def test_date_de_cloture(self):
        self.assertTrue(all(c["date"] == "2025-12-31" for c in self.corrections))


class ValidationTests(SimpleTestCase):
    def ligne(self, compte, debit=0, credit=0, libelle="Correction"):
        return {"compte": compte, "libelle": libelle, "debit": debit, "credit": credit}

    def test_ecriture_valide(self):
        lignes, err = normaliser_lignes([self.ligne("471000", debit=10), self.ligne("411000", credit=10)])
        self.assertIsNone(err)
        self.assertIsNone(erreur_validation(lignes))

    def test_refus(self):
        cas = [
            [self.ligne("471000", debit=10), self.ligne("411000", credit=9)],      # déséquilibre
            [self.ligne("471000", debit=10), self.ligne("", credit=10)],           # compte manquant
            [self.ligne("471000", debit=10, credit=10), self.ligne("411000", credit=0)],
            [self.ligne("471000", debit=-10), self.ligne("411000", credit=-10)],
            [self.ligne("471000", debit=10), self.ligne("411000", credit=10, libelle="")],
        ]
        for lignes in cas:
            propres, err = normaliser_lignes(lignes)
            self.assertIsNone(err)
            self.assertIsNotNone(erreur_validation(propres), lignes)

    def test_normalisation(self):
        self.assertIsNotNone(normaliser_lignes([self.ligne("471000", debit=1)])[1])
        self.assertIsNotNone(normaliser_lignes([self.ligne("4", debit="abc"), self.ligne("4")])[1])
        self.assertIsNotNone(normaliser_lignes("pas une liste")[1])


class CorrectionsAPITests(APITestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="Motdepasse-solide-1")
        self.bob = User.objects.create_user("bob", password="Motdepasse-solide-2")
        self.client.force_authenticate(self.alice)
        r = self.client.post(
            "/api/upload/",
            {"fichier_fec": SimpleUploadedFile(NOM_FICHIER_DEMO, FEC_DEMO), "nom_client": "ACME"},
            format="multipart",
        )
        self.audit_id = r.data["audit"]["id"]
        self.detail = r.data

    def correction(self, regle):
        return EcritureCorrection.objects.get(audit_id=self.audit_id, regle=regle)

    def patch(self, correction, donnees):
        return self.client.patch(f"/api/corrections/{correction.id}/", donnees, format="json")

    def test_corrections_dans_le_detail(self):
        self.assertEqual(len(self.detail["corrections"]), 5)
        self.assertEqual(len(self.client.get(f"/api/audits/{self.audit_id}/").data["corrections"]), 5)

    def test_valider_une_proposition(self):
        c = self.correction("DOUBLON")
        r = self.patch(c, {"statut": "VALIDEE"})
        self.assertEqual(r.status_code, 200, r.data)
        c.refresh_from_db()
        self.assertEqual((c.statut, c.valide_par), ("VALIDEE", self.alice))

    def test_compte_attente_completer_puis_valider(self):
        c = self.correction("COMPTE_ATTENTE")
        self.assertEqual(self.patch(c, {"statut": "VALIDEE"}).status_code, 400)
        lignes = c.lignes
        lignes[1]["compte"] = "411000"
        lignes[1]["aux_num"] = "C002"
        r = self.patch(c, {"lignes": lignes})
        self.assertEqual(r.data["statut"], "PROPOSEE")  # complète : redevient une proposition
        self.assertEqual(self.patch(c, {"statut": "VALIDEE"}).data["statut"], "VALIDEE")

    def test_modification_desequilibree_refusee_a_la_validation(self):
        c = self.correction("FOURNISSEUR_DEBITEUR")
        lignes = c.lignes
        lignes[0]["debit"] = 850
        r = self.patch(c, {"lignes": lignes, "statut": "VALIDEE"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("déséquilibrée", r.data["error"])
        c.refresh_from_db()
        self.assertEqual(c.statut, "PROPOSEE")

    def test_ecriture_validee_non_modifiable(self):
        c = self.correction("DOUBLON")
        self.patch(c, {"statut": "VALIDEE"})
        self.assertEqual(self.patch(c, {"libelle": "Autre"}).status_code, 400)
        self.assertEqual(self.patch(c, {"statut": "PROPOSEE"}).data["statut"], "PROPOSEE")
        self.assertEqual(self.patch(c, {"libelle": "Autre"}).status_code, 200)

    def test_rejet(self):
        c = self.correction("ACHAT_SANS_TVA")
        r = self.patch(c, {"statut": "REJETEE", "commentaire": "Loyer exonéré de TVA"})
        self.assertEqual(r.data["statut"], "REJETEE")

    def test_export_fec_relu_par_le_moteur(self):
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/corrections/export/fec/").status_code, 400)
        for regle in ("DOUBLON", "FOURNISSEUR_DEBITEUR", "CLIENT_CREDITEUR"):
            self.patch(self.correction(regle), {"statut": "VALIDEE"})
        self.patch(self.correction("ACHAT_SANS_TVA"), {"statut": "REJETEE"})

        r = self.client.get(f"/api/audits/{self.audit_id}/corrections/export/fec/?journal=cor")
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="Corrections_ACME_2025_', r["Content-Disposition"])
        df, infos = charger_fec(r.content)
        self.assertTrue(infos["structure_valide"])
        self.assertEqual(len(df), 7)  # 3 + 2 + 2 lignes, la proposition rejetée est exclue
        self.assertEqual(set(df["JournalCode"]), {"COR"})
        self.assertAlmostEqual(df["Debit"].sum(), df["Credit"].sum())
        self.assertEqual(df.groupby("EcritureNum").ngroups, 3)

    def test_export_csv(self):
        self.patch(self.correction("CLIENT_CREDITEUR"), {"statut": "VALIDEE"})
        r = self.client.get(f"/api/audits/{self.audit_id}/corrections/export/csv/")
        self.assertEqual(r.status_code, 200)
        texte = r.content.decode("utf-8-sig")
        lignes = list(csv.reader(io.StringIO(texte), delimiter=";"))
        self.assertEqual(lignes[0][:4], ["Journal", "Date", "Pièce", "Compte"])
        self.assertEqual(len(lignes), 3)
        self.assertEqual(lignes[1][1], "31/12/2025")
        self.assertEqual(lignes[1][8], "980,00")

    def test_journal_invalide_et_format_inconnu(self):
        self.patch(self.correction("DOUBLON"), {"statut": "VALIDEE"})
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/corrections/export/fec/?journal=O D!").status_code, 400)
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/corrections/export/xml/").status_code, 404)

    def test_isolation_entre_comptables(self):
        c = self.correction("DOUBLON")
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.patch(c, {"statut": "VALIDEE"}).status_code, 404)
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/corrections/export/fec/").status_code, 404)

    def test_onglet_excel(self):
        r = self.client.get(f"/api/audits/{self.audit_id}/export/excel/")
        self.assertEqual(r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as classeur:
            self.assertIn('name="Corrections"', classeur.read("xl/workbook.xml").decode())
