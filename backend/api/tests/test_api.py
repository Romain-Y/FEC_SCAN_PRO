from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from api.demo import NOM_FICHIER_DEMO, SIREN_DEMO, generer_fec_demo
from api.models import Anomalie, AuditFEC, DossierClient
from api.views import AuthThrottle, siren_valide

FEC_DEMO = generer_fec_demo()


def fichier(nom="fec.txt", contenu=None):
    return SimpleUploadedFile(nom, contenu if contenu is not None else FEC_DEMO, content_type="text/plain")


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
        self.assertTrue(siren_valide(SIREN_DEMO))

    def test_siren_invalide(self):
        self.assertFalse(siren_valide("123456789"))
        self.assertFalse(siren_valide("12345"))
        self.assertFalse(siren_valide("ABCDEFGHI"))


class PermissionTests(BaseAPITest):
    def test_routes_protegees_sans_connexion(self):
        for methode, url in (
            ("get", "/api/historique/"), ("post", "/api/upload/"), ("get", "/api/dossiers/"),
            ("get", "/api/regles/"), ("get", "/api/moi/"), ("get", "/api/audits/1/"),
            ("get", "/api/audits/1/export/pdf/"), ("patch", "/api/anomalies/1/"),
        ):
            self.assertEqual(getattr(self.client, methode)(url).status_code, 401, url)

    def test_route_sante_publique(self):
        self.assertEqual(self.client.get("/api/test/").status_code, 200)

    def test_audit_d_un_autre_comptable_introuvable(self):
        audit_id = self.envoyer(self.alice).data["audit"]["id"]
        anomalie_id = Anomalie.objects.filter(audit_id=audit_id).first().id
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get(f"/api/audits/{audit_id}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/audits/{audit_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/audits/{audit_id}/export/excel/").status_code, 404)
        self.assertEqual(self.client.patch(f"/api/anomalies/{anomalie_id}/", {"statut_revue": "JUSTIFIEE"}, format="json").status_code, 404)
        self.assertEqual(self.client.post(f"/api/audits/{audit_id}/revue/", {"statut_revue": "JUSTIFIEE", "regle": "DOUBLON"}, format="json").status_code, 404)
        self.assertTrue(AuditFEC.objects.filter(pk=audit_id).exists())


class InscriptionConnexionTests(BaseAPITest):
    def test_inscription_puis_connexion(self):
        r = self.client.post("/api/register/", {"username": "carole", "email": "c@example.com", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 201)
        r = self.client.post("/api/token/", {"username": "carole", "password": "Un-mot-de-passe-long-42"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get("/api/moi/").data["username"], "carole")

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
    def test_upload_cree_audit_complet(self):
        r = self.envoyer(self.alice, nom_client="Boulangerie Démo", siren=SIREN_DEMO, fichier_fec=fichier(NOM_FICHIER_DEMO))
        self.assertEqual(r.status_code, 201, r.data)
        audit = AuditFEC.objects.get()
        self.assertEqual(r.data["audit"]["id"], audit.id)
        self.assertEqual(audit.statut, "NON_CONFORME")
        self.assertEqual(audit.dossier.proprietaire, self.alice)
        self.assertEqual(str(audit.date_fin_exercice), "2025-12-31")
        self.assertEqual(audit.anomalies.count(), r.data["stats"]["total_anomalies"])
        self.assertEqual(r.data["stats"]["revue"]["A_REVOIR"], audit.anomalies.count())
        premiere = r.data["anomalies"][0]
        self.assertEqual(premiere["gravite"], "CRITIQUE")
        self.assertIn("statut_revue", premiere)

    def test_siren_repris_du_nom_de_fichier(self):
        r = self.envoyer(self.alice, fichier_fec=fichier(NOM_FICHIER_DEMO))
        self.assertEqual(r.data["audit"]["siren"], SIREN_DEMO)
        self.assertEqual(r.data["audit"]["client"], f"Client {SIREN_DEMO}")

    def test_avertissement_siren_different(self):
        r = self.envoyer(self.alice, siren="732829320", fichier_fec=fichier(NOM_FICHIER_DEMO))
        self.assertTrue(r.data["metadonnees"]["avertissements"])

    def test_dates_exercice_saisies(self):
        r = self.envoyer(self.alice, date_debut="2025-01-01", date_fin="2025-06-30")
        self.assertEqual(r.data["metadonnees"]["exercice_source"], "saisi")
        self.assertGreater(r.data["stats"]["par_regle"]["HORS_EXERCICE"], 100)

    def test_dates_exercice_invalides(self):
        self.assertEqual(self.envoyer(self.alice, date_fin="31/12/2025").status_code, 400)

    def test_fichier_non_fec(self):
        r = self.envoyer(self.alice, fichier_fec=fichier(contenu=b"ceci n'est pas un FEC"))
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.data["error"])

    def test_siren_invalide_refuse(self):
        self.assertEqual(self.envoyer(self.alice, siren="123456789").status_code, 400)

    def test_extension_refusee(self):
        self.assertEqual(self.envoyer(self.alice, fichier_fec=fichier("fec.exe")).status_code, 400)

    @override_settings(FEC_MAX_UPLOAD_MB=0)
    def test_fichier_trop_gros(self):
        self.assertEqual(self.envoyer(self.alice).status_code, 413)

    def test_dossiers_isoles_entre_comptables(self):
        self.envoyer(self.alice, nom_client="ACME", siren="732829320")
        self.envoyer(self.bob, nom_client="Autre nom", siren="732829320")
        self.assertEqual(DossierClient.objects.count(), 2)
        self.assertEqual(DossierClient.objects.get(proprietaire=self.alice).nom, "ACME")

    def test_sans_siren_pas_de_dossier_commun(self):
        self.envoyer(self.alice, nom_client="Client A")
        self.envoyer(self.alice, nom_client="Client B")
        self.assertEqual(DossierClient.objects.filter(proprietaire=self.alice).count(), 2)


class AuditsTests(BaseAPITest):
    def setUp(self):
        super().setUp()
        self.audit_id = self.envoyer(self.alice, nom_client="ACME", siren="732829320").data["audit"]["id"]
        self.client.force_authenticate(self.alice)

    def test_historique_et_dossiers(self):
        historique = self.client.get("/api/historique/").data
        self.assertEqual(len(historique), 1)
        self.assertEqual(historique[0]["statut"], "NON_CONFORME")
        self.assertEqual(historique[0]["anomalies_a_revoir"], historique[0]["total_anomalies"])
        dossiers = self.client.get("/api/dossiers/").data
        self.assertEqual(dossiers[0]["nb_audits"], 1)
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get("/api/historique/").data, [])

    def test_detail(self):
        r = self.client.get(f"/api/audits/{self.audit_id}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["audit"]["client"], "ACME")
        self.assertTrue(r.data["anomalies"])

    def test_revue_d_une_anomalie(self):
        anomalie = Anomalie.objects.filter(audit_id=self.audit_id).first()
        r = self.client.patch(f"/api/anomalies/{anomalie.id}/", {"statut_revue": "JUSTIFIEE", "commentaire": "Facture vue"}, format="json")
        self.assertEqual(r.status_code, 200)
        anomalie.refresh_from_db()
        self.assertEqual((anomalie.statut_revue, anomalie.commentaire, anomalie.revu_par), ("JUSTIFIEE", "Facture vue", self.alice))
        self.assertEqual(self.client.patch(f"/api/anomalies/{anomalie.id}/", {"statut_revue": "N_IMPORTE_QUOI"}, format="json").status_code, 400)

    def test_revue_groupee_par_regle(self):
        r = self.client.post(f"/api/audits/{self.audit_id}/revue/", {"statut_revue": "A_CORRIGER", "regle": "DOUBLON"}, format="json")
        self.assertEqual(r.data["modifiees"], 6)
        self.assertEqual(Anomalie.objects.filter(audit_id=self.audit_id, statut_revue="A_CORRIGER").count(), 6)
        detail = self.client.get(f"/api/audits/{self.audit_id}/").data
        self.assertEqual(detail["stats"]["revue"]["A_CORRIGER"], 6)

    def test_revue_groupee_par_ids(self):
        ids = list(Anomalie.objects.filter(audit_id=self.audit_id).values_list("id", flat=True)[:3])
        r = self.client.post(f"/api/audits/{self.audit_id}/revue/", {"statut_revue": "JUSTIFIEE", "ids": ids}, format="json")
        self.assertEqual(r.data["modifiees"], 3)

    def test_exports(self):
        Anomalie.objects.filter(audit_id=self.audit_id).update(commentaire="Vu avec le client <b>&</b>")
        r = self.client.get(f"/api/audits/{self.audit_id}/export/excel/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))
        self.assertIn("ACME", r["Content-Disposition"])
        r = self.client.get(f"/api/audits/{self.audit_id}/export/pdf/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get(f"/api/audits/{self.audit_id}/export/doc/").status_code, 404)

    def test_nom_de_rapport_sans_accent(self):
        DossierClient.objects.update(nom="Boulangerie Démo & Fils")
        r = self.client.get(f"/api/audits/{self.audit_id}/export/pdf/")
        self.assertIn('filename="Audit_FEC_Boulangerie_Demo_Fils_2025_', r["Content-Disposition"])
        r["Content-Disposition"].encode("ascii")

    def test_suppression(self):
        self.assertEqual(self.client.delete(f"/api/audits/{self.audit_id}/").status_code, 204)
        self.assertFalse(AuditFEC.objects.exists())
        self.assertFalse(Anomalie.objects.exists())
        self.assertFalse(DossierClient.objects.exists())

    def test_fec_demo(self):
        r = self.client.get("/api/demo/fec/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(NOM_FICHIER_DEMO, r["Content-Disposition"])
        self.assertTrue(r.content.startswith(b"JournalCode"))

    def test_regles(self):
        r = self.client.get("/api/regles/")
        self.assertEqual(len(r.data), 15)
        self.assertTrue(all({"code", "titre", "gravite", "explication", "conseil"} <= set(x) for x in r.data))
