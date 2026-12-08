from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import AuditFEC, DossierClient
from api.views import AuthThrottle, siren_valide

ENTETE = (
    "JournalCode\tJournalLib\tEcritureNum\tEcritureDate\tCompteNum\tCompteLib\t"
    "CompAuxNum\tCompAuxLib\tPieceRef\tPieceDate\tEcritureLib\tDebit\tCredit\t"
    "EcritureLet\tDateLet\tValidDate\tMontantdevise\tIdevise"
)


def ligne(journal, num, date, compte, lib, debit, credit):
    return "\t".join([
        journal, journal, num, date, compte, compte, "", "", f"P{num}", date,
        lib, debit, credit, "", "", date, "", "",
    ])


def fec_exemple():
    lignes = [
        ENTETE,
        ligne("AC", "1", "20250115", "606100", "Fournitures", "100,00", "0,00"),
        ligne("AC", "1", "20250115", "445660", "TVA", "20,00", "0,00"),
        ligne("AC", "1", "20250115", "401000", "Fournisseur", "0,00", "120,00"),
        ligne("AC", "2", "20250120", "471000", "Attente", "50,00", "0,00"),
        ligne("AC", "2", "20250120", "512000", "Banque", "0,00", "50,00"),
    ]
    return ("\n".join(lignes) + "\n").encode("latin-1")


def fichier(nom="fec.txt", contenu=None):
    return SimpleUploadedFile(nom, contenu if contenu is not None else fec_exemple(), content_type="text/plain")


class BaseAPITest(APITestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="Motdepasse-solide-1")
        self.bob = User.objects.create_user("bob", password="Motdepasse-solide-2")

    def envoyer(self, user, **donnees):
        self.client.force_authenticate(user)
        donnees.setdefault("fichier_fec", fichier())
        return self.client.post("/api/upload/", donnees, format="multipart")


class SirenTests(BaseAPITest):
    def test_siren_valide(self):
        self.assertTrue(siren_valide("732829320"))
        self.assertTrue(siren_valide("356000000"))  # La Poste

    def test_siren_invalide(self):
        self.assertFalse(siren_valide("123456789"))
        self.assertFalse(siren_valide("12345"))
        self.assertFalse(siren_valide("ABCDEFGHI"))


class PermissionTests(BaseAPITest):
    def test_routes_protegees_sans_connexion(self):
        self.assertEqual(self.client.get("/api/historique/").status_code, 401)
        self.assertEqual(self.client.post("/api/upload/").status_code, 401)
        self.assertEqual(self.client.post("/api/export/excel/", {}, format="json").status_code, 401)
        self.assertEqual(self.client.post("/api/export/pdf/", {}, format="json").status_code, 401)

    def test_route_sante_publique(self):
        self.assertEqual(self.client.get("/api/test/").status_code, 200)


class InscriptionConnexionTests(BaseAPITest):
    def test_inscription_puis_connexion(self):
        r = self.client.post("/api/register/", {"username": "carole", "email": "c@example.com", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 201)
        r = self.client.post("/api/token/", {"username": "carole", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.data)
        self.assertIn("refresh", r.data)

    def test_inscription_mot_de_passe_faible(self):
        r = self.client.post("/api/register/", {"username": "dan", "password": "1234"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(User.objects.filter(username="dan").exists())

    def test_inscription_identifiant_deja_pris(self):
        r = self.client.post("/api/register/", {"username": "ALICE", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_inscription_email_invalide(self):
        r = self.client.post("/api/register/", {"username": "eve", "email": "pas-un-mail", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 400)

    @mock.patch.object(AuthThrottle, "THROTTLE_RATES", {"auth": "3/minute"})
    def test_limitation_tentatives_connexion(self):
        codes = [
            self.client.post("/api/token/", {"username": "alice", "password": "faux"}, format="json").status_code
            for _ in range(5)
        ]
        self.assertIn(429, codes)


class UploadTests(BaseAPITest):
    def test_upload_cree_audit_et_dossier(self):
        r = self.envoyer(self.alice, nom_client="ACME", siren="732829320")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["success"])
        self.assertIn("audit_id", r.data)
        dossier = DossierClient.objects.get()
        self.assertEqual(dossier.proprietaire, self.alice)
        self.assertEqual(AuditFEC.objects.get().utilisateur, self.alice)

    def test_siren_invalide_refuse(self):
        r = self.envoyer(self.alice, nom_client="ACME", siren="123456789")
        self.assertEqual(r.status_code, 400)

    def test_extension_refusee(self):
        r = self.envoyer(self.alice, fichier_fec=fichier("fec.exe"))
        self.assertEqual(r.status_code, 400)

    @override_settings(FEC_MAX_UPLOAD_MB=0)
    def test_fichier_trop_gros(self):
        r = self.envoyer(self.alice)
        self.assertEqual(r.status_code, 413)

    def test_dossiers_isoles_entre_comptables(self):
        self.envoyer(self.alice, nom_client="ACME", siren="732829320")
        self.envoyer(self.bob, nom_client="Autre nom", siren="732829320")
        self.assertEqual(DossierClient.objects.count(), 2)
        self.assertEqual(DossierClient.objects.get(proprietaire=self.alice).nom, "ACME")

    def test_sans_siren_pas_de_dossier_commun(self):
        self.envoyer(self.alice, nom_client="Client A")
        self.envoyer(self.alice, nom_client="Client B")
        self.assertEqual(DossierClient.objects.filter(proprietaire=self.alice).count(), 2)

    def test_historique_limite_a_l_utilisateur(self):
        self.envoyer(self.alice, nom_client="ACME")
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get("/api/historique/").data, [])
        self.client.force_authenticate(self.alice)
        self.assertEqual(len(self.client.get("/api/historique/").data), 1)


class ExportTests(BaseAPITest):
    RAPPORT = {
        "stats": {"total_anomalies": 1, "montant_risque": 50.0},
        "anomalies": [{
            "Gravite": "CRITIQUE", "Type_Anomalie": "Compte 471 <b>", "Date_str": "2025-01-20",
            "Journal": "AC", "Piece": "P2", "Compte": "471000", "Libelle": "Attente & co", "Debit": 50.0, "Credit": 0.0,
        }],
    }

    def test_export_excel(self):
        self.client.force_authenticate(self.alice)
        r = self.client.post("/api/export/excel/", self.RAPPORT, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))

    def test_export_pdf(self):
        self.client.force_authenticate(self.alice)
        r = self.client.post("/api/export/pdf/", self.RAPPORT, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_export_donnees_invalides(self):
        self.client.force_authenticate(self.alice)
        r = self.client.post("/api/export/pdf/", {"anomalies": "pas une liste"}, format="json")
        self.assertEqual(r.status_code, 400)
