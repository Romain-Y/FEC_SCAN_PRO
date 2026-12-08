from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from api import pennylane
from api.demo import NOM_FICHIER_DEMO, generer_fec_demo
from api.models import ConnexionPennylane, EcritureCorrection
from api.tests import faux_pennylane

FEC_DEMO = generer_fec_demo()


class ChiffrementTests(APITestCase):
    def test_aller_retour(self):
        chiffre = pennylane.chiffrer("mon-jeton-secret-123456789")
        self.assertNotIn("mon-jeton", chiffre)
        self.assertEqual(pennylane.dechiffrer(chiffre), "mon-jeton-secret-123456789")

    def test_cle_modifiee(self):
        chiffre = pennylane.chiffrer("mon-jeton-secret-123456789")
        with override_settings(FEC_ENCRYPTION_KEY="autre-cle"):
            with self.assertRaises(pennylane.ErreurPennylane):
                pennylane.dechiffrer(chiffre)


class PennylaneAPITests(APITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.serveur, cls.etat_initial, cls.url = faux_pennylane.demarrer()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        # État du faux Pennylane remis à zéro à chaque test.
        self.etat = self.serveur.RequestHandlerClass.etat
        self.etat.clear()
        self.etat.update(faux_pennylane.donnees_initiales())
        self.reglages = override_settings(PENNYLANE_API_URL=self.url)
        self.reglages.enable()
        self.alice = User.objects.create_user("alice", password="Motdepasse-solide-1")
        self.client.force_authenticate(self.alice)
        r = self.client.post(
            "/api/upload/",
            {"fichier_fec": SimpleUploadedFile(NOM_FICHIER_DEMO, FEC_DEMO), "nom_client": "ACME"},
            format="multipart",
        )
        self.audit_id = r.data["audit"]["id"]

    def tearDown(self):
        self.reglages.disable()

    def valider(self, *regles):
        for regle in regles:
            c = EcritureCorrection.objects.get(audit_id=self.audit_id, regle=regle)
            r = self.client.patch(f"/api/corrections/{c.id}/", {"statut": "VALIDEE"}, format="json")
            self.assertEqual(r.status_code, 200, r.data)

    def connecter(self, jeton=faux_pennylane.JETON):
        return self.client.put("/api/pennylane/connexion/", {"jeton": jeton}, format="json")

    def preparer(self, company_id=faux_pennylane.SOCIETE):
        return self.client.post(f"/api/audits/{self.audit_id}/pennylane/preparer/", {"company_id": company_id}, format="json")

    # --- Jeton -------------------------------------------------------------

    def test_jeton_chiffre_et_jamais_renvoye(self):
        self.assertFalse(self.client.get("/api/pennylane/connexion/").data["configure"])
        self.assertEqual(self.connecter("court").status_code, 400)
        r = self.connecter()
        self.assertEqual(r.data, {**r.data, "configure": True, "apercu": "0001"})
        self.assertNotIn(faux_pennylane.JETON, str(r.data))
        stocke = ConnexionPennylane.objects.get(utilisateur=self.alice).jeton_chiffre
        self.assertNotIn(faux_pennylane.JETON, stocke)
        self.assertFalse(self.client.delete("/api/pennylane/connexion/").data["configure"])
        self.assertFalse(ConnexionPennylane.objects.exists())

    # --- Préparation -------------------------------------------------------

    def test_preparer_sans_ecriture_validee_ni_jeton(self):
        self.assertEqual(self.preparer().status_code, 400)
        self.valider("DOUBLON")
        r = self.preparer()
        self.assertEqual(r.status_code, 400)
        self.assertIn("jeton", r.data["error"])

    def test_preparer_suggere_les_comptes(self):
        self.connecter()
        self.valider("DOUBLON", "FOURNISSEUR_DEBITEUR", "CLIENT_CREDITEUR", "ACHAT_SANS_TVA")
        r = self.preparer()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(r.data["journaux"]), 4)  # deux pages de journaux
        self.assertEqual(r.data["journal_suggere"], 4)  # OD
        comptes = {c["cle"]: c for c in r.data["comptes"]}
        self.assertEqual(comptes["601000|"]["suggere"], 10)  # numéro identique
        self.assertEqual(comptes["44566|"]["suggere"], 11)  # 445660 dans Pennylane
        self.assertEqual(comptes["401000|F001"]["suggere"], 30)  # tiers retrouvé par son nom
        self.assertEqual(comptes["401000|F003"]["suggere"], 31)
        self.assertEqual(comptes["411000|C001"]["suggere"], 40)  # « HOTEL DU PARC » = « Hôtel du Parc »
        self.assertIsNone(comptes["409100|"]["suggere"])  # absent du plan Pennylane
        self.assertTrue(comptes["409100|"]["creable"])
        self.assertFalse(comptes["401000|F003"]["creable"])
        self.assertIsNone(comptes["613200|"]["suggere"])  # deux variantes de TVA : au comptable de choisir
        self.assertEqual(len(comptes["613200|"]["candidats"]), 2)
        # L'identifiant de société est mémorisé sur le dossier.
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/").data["audit"]["pennylane_company_id"], "4242")

    def test_erreurs_traduites(self):
        self.valider("DOUBLON")
        self.connecter("jeton-errone-0000000000000")
        self.assertIn("invalide ou expiré", self.preparer().data["error"])
        self.connecter()
        self.assertIn("introuvable", self.preparer("999").data["error"])
        self.assertIn("identifiant de la société", self.preparer("").data["error"])
        self.assertIn("nombre", self.preparer("abc").data["error"])

    # --- Envoi -------------------------------------------------------------

    def correspondance(self, **surcharges):
        r = self.preparer()
        choix = {c["cle"]: c["suggere"] for c in r.data["comptes"]}
        choix.update(surcharges)
        return choix

    def envoyer(self, comptes, journal_id=4):
        return self.client.post(f"/api/audits/{self.audit_id}/pennylane/envoyer/",
                                {"journal_id": journal_id, "comptes": comptes, "company_id": faux_pennylane.SOCIETE}, format="json")

    def test_envoi_complet(self):
        self.connecter()
        self.valider("DOUBLON", "FOURNISSEUR_DEBITEUR")
        choix = self.correspondance(**{"409100|": "creer"})
        self.assertEqual(self.envoyer({k: v for k, v in choix.items() if k != "601000|"}).status_code, 400)  # compte manquant
        r = self.envoyer(choix)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(r.data["envoyees"]), 2)
        self.assertEqual(r.data["erreurs"], [])
        ecritures = self.etat["ecritures"]
        self.assertEqual(len(ecritures), 2)
        doublon = ecritures[0]
        self.assertEqual(doublon["journal_id"], 4)
        self.assertEqual(doublon["date"], "2025-12-31")
        self.assertTrue(doublon["piece_number"].startswith(f"FECSCAN-{self.audit_id}-"))
        self.assertEqual({l["ledger_account_id"] for l in doublon["ledger_entry_lines"]}, {10, 11, 30})
        self.assertIn({"debit": "1481.47", "credit": "0.00", "ledger_account_id": 30,
                       "label": "Annulation doublon - Farine lot 2025-042 MINOTERIE DU NORD"}, doublon["ledger_entry_lines"])
        # Le compte 409100 a été créé dans Pennylane.
        self.assertTrue(any(c["number"] == "409100" for c in self.etat["comptes"]))
        # Les requêtes portent l'identifiant de société (vérifié par le faux serveur) et les écritures sont marquées envoyées.
        envoyees = EcritureCorrection.objects.exclude(pennylane_id="")
        self.assertEqual(envoyees.count(), 2)
        self.assertTrue(all(c.date_envoi for c in envoyees))

        # Pas de second envoi, et plus de modification possible.
        self.assertEqual(self.envoyer(choix).status_code, 400)
        self.assertEqual(len(self.etat["ecritures"]), 2)
        c = envoyees.first()
        self.assertEqual(self.client.patch(f"/api/corrections/{c.id}/", {"statut": "PROPOSEE"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/corrections/{c.id}/", {"commentaire": "ok"}, format="json").status_code, 200)

    def test_creation_interdite_pour_un_tiers(self):
        self.connecter()
        self.valider("FOURNISSEUR_DEBITEUR")
        choix = self.correspondance(**{"409100|": 12, "401000|F003": "creer"})
        self.assertEqual(self.envoyer(choix).status_code, 400)

    def test_ecriture_refusee_par_pennylane(self):
        self.connecter()
        self.valider("DOUBLON", "CLIENT_CREDITEUR")
        choix = self.correspondance(**{"419100|": 12})
        doublon = EcritureCorrection.objects.get(audit_id=self.audit_id, regle="DOUBLON")
        original = pennylane.ClientPennylane.creer_ecriture

        def refuser_doublon(client, corps):
            if corps["piece_number"].endswith(f"-{doublon.id}"):
                corps = {**corps, "ledger_entry_lines": corps["ledger_entry_lines"][:-1]}  # devient déséquilibrée
            return original(client, corps)

        with mock.patch.object(pennylane.ClientPennylane, "creer_ecriture", refuser_doublon):
            r = self.envoyer(choix)
        self.assertEqual(len(r.data["envoyees"]), 1)
        self.assertEqual(r.data["erreurs"][0]["id"], doublon.id)
        self.assertIn("not balanced", r.data["erreurs"][0]["message"])
        doublon.refresh_from_db()
        self.assertEqual(doublon.pennylane_id, "")  # pourra être renvoyée

    def test_isolation(self):
        self.connecter()
        self.valider("DOUBLON")
        bob = User.objects.create_user("bob", password="Motdepasse-solide-2")
        self.client.force_authenticate(bob)
        self.assertEqual(self.preparer().status_code, 404)
        self.assertFalse(self.client.get("/api/pennylane/connexion/").data["configure"])
