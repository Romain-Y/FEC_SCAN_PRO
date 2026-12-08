import logging
import re
from datetime import date

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from .audit_logic import REGLES, catalogue_regles, executer_audit_complet, infos_nom_fichier
from .exports import nom_rapport, rapport_excel, rapport_pdf
from .corrections import JOURNAL_VALIDE, erreur_validation, fichier_csv, fichier_fec, normaliser_lignes
from .models import Anomalie, AuditFEC, ConnexionPennylane, DossierClient, EcritureCorrection
from . import pennylane

logger = logging.getLogger(__name__)

EXTENSIONS_AUTORISEES = (".txt", ".csv")
STATUTS_REVUE = {code for code, _ in Anomalie.REVUE_CHOICES}


# --- Limitation du nombre de requêtes ---------------------------------------

class AuthThrottle(AnonRateThrottle):
    """Limite les tentatives de connexion / inscription par adresse IP."""
    scope = "auth"


class UploadThrottle(UserRateThrottle):
    scope = "upload"


class PennylaneThrottle(UserRateThrottle):
    scope = "pennylane"


class ConnexionView(TokenObtainPairView):
    throttle_classes = [AuthThrottle]


# --- Utilitaires --------------------------------------------------------------

def siren_valide(siren):
    """Un SIREN fait 9 chiffres et respecte la clé de Luhn (sauf La Poste)."""
    if not re.fullmatch(r"\d{9}", siren):
        return False
    if siren == "356000000":
        return True
    total = 0
    for i, chiffre in enumerate(reversed(siren)):
        n = int(chiffre)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def erreur(message, status=400):
    return Response({"success": False, "error": message}, status=status)


def _date_iso(valeur):
    valeur = str(valeur or "").strip()
    if not valeur:
        return None
    return date.fromisoformat(valeur)


def _anomalie_json(a):
    return {
        "id": a.id,
        "regle": a.regle,
        "gravite": a.gravite,
        "titre": a.type_anomalie,
        "detail": a.detail,
        "date": a.date_ecriture.isoformat() if a.date_ecriture else "",
        "journal": a.journal or "",
        "ecriture_num": a.ecriture_num,
        "piece": a.piece or "",
        "compte": a.compte,
        "compte_lib": a.compte_lib,
        "libelle": a.libelle_ecriture or "",
        "debit": float(a.debit),
        "credit": float(a.credit),
        "montant": float(a.montant),
        "ligne": a.ligne_fichier,
        "statut_revue": a.statut_revue,
        "commentaire": a.commentaire,
    }


def _correction_json(c):
    return {
        "id": c.id,
        "regle": c.regle,
        "titre": c.titre,
        "explication": c.explication,
        "source": c.source,
        "date": c.date_ecriture.isoformat(),
        "libelle": c.libelle,
        "lignes": c.lignes,
        "statut": c.statut,
        "commentaire": c.commentaire,
        "date_validation": c.date_validation.isoformat() if c.date_validation else None,
        "pennylane_id": c.pennylane_id,
        "date_envoi": c.date_envoi.isoformat() if c.date_envoi else None,
    }


def _resume_audit(audit, a_revoir=None):
    return {
        "id": audit.id,
        "dossier_id": audit.dossier_id,
        "client": audit.dossier.nom,
        "siren": audit.dossier.siren,
        "fichier": audit.fichier_nom,
        "date": audit.date_audit.isoformat(),
        "exercice_annee": audit.exercice_annee,
        "exercice_debut": audit.date_debut_exercice.isoformat() if audit.date_debut_exercice else None,
        "exercice_fin": audit.date_fin_exercice.isoformat() if audit.date_fin_exercice else None,
        "statut": audit.statut,
        "total_anomalies": audit.total_anomalies,
        "montant_risque": float(audit.montant_risque),
        "equilibre_debit_credit": audit.equilibre_debit_credit,
        "structure_18_colonnes_valide": audit.structure_18_colonnes_valide,
        "anomalies_a_revoir": a_revoir,
        "pennylane_company_id": audit.dossier.pennylane_company_id,
    }


def _detail_audit(audit):
    anomalies = list(audit.anomalies.all())
    revue = {code: 0 for code in STATUTS_REVUE}
    for a in anomalies:
        revue[a.statut_revue] += 1
    return {
        "success": True,
        "audit": _resume_audit(audit, revue["A_REVOIR"]),
        "statut": audit.statut,
        "metadonnees": audit.metadonnees,
        "stats": {**audit.stats, "revue": revue},
        "anomalies": [_anomalie_json(a) for a in anomalies],
        "corrections": [_correction_json(c) for c in audit.corrections.all()],
    }


def _audit_de(request, audit_id):
    return get_object_or_404(AuditFEC.objects.select_related("dossier", "utilisateur"), pk=audit_id, utilisateur=request.user)


# --- Routes publiques ---------------------------------------------------------

@api_view(["GET"])
@permission_classes([AllowAny])
def test_connexion(request):
    """Contrôle de santé de l'API (utilisé par le monitoring)."""
    return Response({"message": "Connexion API opérationnelle."})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([AuthThrottle])
def register_comptable(request):
    username = str(request.data.get("username", "")).strip()
    email = str(request.data.get("email", "")).strip()
    password = str(request.data.get("password", ""))

    if not username or not password:
        return erreur("L'identifiant et le mot de passe sont obligatoires.")
    if len(username) > 150 or not re.fullmatch(r"[\w.@+-]+", username):
        return erreur("Identifiant invalide (lettres, chiffres et . @ + - _ uniquement).")
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return erreur("Adresse e-mail invalide.")
    if User.objects.filter(username__iexact=username).exists():
        return erreur("Cet identifiant est déjà utilisé par un autre collaborateur.")

    candidat = User(username=username, email=email)
    try:
        validate_password(password, user=candidat)
    except ValidationError as exc:
        return erreur(" ".join(exc.messages))

    User.objects.create_user(username=username, email=email, password=password)
    return Response(
        {"success": True, "message": "Compte collaborateur créé avec succès."},
        status=201,
    )


# --- Compte et référentiel ----------------------------------------------------

@api_view(["GET"])
def moi(request):
    return Response({"username": request.user.get_username(), "email": request.user.email})


@api_view(["GET"])
def regles(request):
    return Response(catalogue_regles())


# --- Analyse d'un FEC ------------------------------------------------------------

def _dossier_pour(utilisateur, nom_client, siren):
    """Retrouve ou crée le dossier du client, toujours limité au comptable connecté."""
    if siren:
        dossier, cree = DossierClient.objects.get_or_create(
            proprietaire=utilisateur, siren=siren, defaults={"nom": nom_client}
        )
        if not cree and nom_client and dossier.nom != nom_client:
            dossier.nom = nom_client
            dossier.save(update_fields=["nom"])
        return dossier
    dossier, _ = DossierClient.objects.get_or_create(
        proprietaire=utilisateur, siren="", nom=nom_client
    )
    return dossier


@api_view(["POST"])
@throttle_classes([UploadThrottle])
def upload_fec(request):
    fichier = request.FILES.get("fichier_fec")
    if fichier is None:
        return erreur("Aucun fichier reçu.")

    if not fichier.name.lower().endswith(EXTENSIONS_AUTORISEES):
        return erreur("Format non pris en charge : le FEC doit être un fichier .txt ou .csv.")

    taille_max = settings.FEC_MAX_UPLOAD_MB * 1024 * 1024
    if fichier.size > taille_max:
        return erreur(f"Fichier trop volumineux (maximum {settings.FEC_MAX_UPLOAD_MB} Mo).", status=413)

    nom_client = str(request.POST.get("nom_client", "")).strip()[:255]
    siren = re.sub(r"\s", "", str(request.POST.get("siren", "")))
    if siren and not siren_valide(siren):
        return erreur("Numéro SIREN invalide (9 chiffres attendus, clé de contrôle incorrecte).")
    try:
        date_debut = _date_iso(request.POST.get("date_debut"))
        date_fin = _date_iso(request.POST.get("date_fin"))
    except ValueError:
        return erreur("Dates d'exercice invalides (format attendu : AAAA-MM-JJ).")

    avertissements = []
    siren_fichier, _ = infos_nom_fichier(fichier.name)
    if siren_fichier and siren_valide(siren_fichier):
        if not siren:
            siren = siren_fichier
        elif siren != siren_fichier:
            avertissements.append(
                f"Le SIREN saisi ({siren}) diffère de celui du nom du fichier ({siren_fichier})."
            )
    if not nom_client:
        nom_client = f"Client {siren}" if siren else "Client sans nom"

    resultat = executer_audit_complet(fichier, fichier.name, date_debut, date_fin)
    if not resultat.get("success", False):
        return Response(resultat, status=400)

    stats = resultat["stats"]
    meta = resultat["metadonnees"]
    meta["avertissements"] = avertissements

    with transaction.atomic():
        dossier_client = _dossier_pour(request.user, nom_client, siren)
        audit = AuditFEC.objects.create(
            dossier=dossier_client,
            utilisateur=request.user,
            fichier_nom=fichier.name[:255],
            exercice_annee=meta.get("exercice_annee"),
            date_debut_exercice=_date_iso(meta.get("exercice_debut")),
            date_fin_exercice=_date_iso(meta.get("exercice_fin")),
            nb_lignes_total=meta.get("nb_lignes", 0),
            equilibre_debit_credit=meta.get("equilibre", True),
            structure_18_colonnes_valide=meta.get("structure_valide", True),
            total_debit=meta.get("total_debit", 0),
            total_credit=meta.get("total_credit", 0),
            statut=resultat["statut"],
            total_anomalies=stats.get("total_anomalies", 0),
            montant_risque=stats.get("montant_risque", 0.0),
            metadonnees=meta,
            stats={k: v for k, v in stats.items() if k != "revue"},
        )
        Anomalie.objects.bulk_create(
            [
                Anomalie(
                    audit=audit,
                    regle=a["regle"],
                    gravite=a["gravite"],
                    type_anomalie=a["titre"][:255],
                    detail=str(a["detail"])[:500],
                    date_ecriture=_date_iso(a["date"]),
                    journal=str(a["journal"])[:50],
                    ecriture_num=str(a["ecriture_num"])[:50],
                    piece=str(a["piece"])[:100],
                    compte=str(a["compte"])[:50],
                    compte_lib=str(a["compte_lib"])[:255],
                    libelle_ecriture=str(a["libelle"])[:255],
                    debit=round(a["debit"], 2),
                    credit=round(a["credit"], 2),
                    montant=round(a["montant"], 2),
                    ligne_fichier=a["ligne"],
                )
                for a in resultat["anomalies"]
            ],
            batch_size=2000,
        )
        EcritureCorrection.objects.bulk_create([
            EcritureCorrection(
                audit=audit,
                regle=c["regle"],
                titre=c["titre"][:255],
                explication=c["explication"],
                source=c["source"][:255],
                date_ecriture=_date_iso(c["date"]),
                libelle=c["libelle"][:255],
                lignes=c["lignes"],
                statut=c["statut"],
            )
            for c in resultat.get("corrections", [])
        ])

    logger.info("Audit %s : %s anomalies (%s)", audit.id, audit.total_anomalies, audit.statut)
    return Response(_detail_audit(audit), status=201)


# --- Audits enregistrés ----------------------------------------------------------

@api_view(["GET"])
def historique_audits(request):
    audits = (
        AuditFEC.objects.filter(utilisateur=request.user)
        .select_related("dossier")
        .annotate(a_revoir=Count("anomalies", filter=Q(anomalies__statut_revue="A_REVOIR")))
        .order_by("-date_audit")
    )
    dossier = request.query_params.get("dossier")
    if dossier:
        audits = audits.filter(dossier_id=dossier)
    return Response([_resume_audit(a, a.a_revoir) for a in audits])


@api_view(["GET", "DELETE"])
def audit_detail(request, audit_id):
    audit = _audit_de(request, audit_id)
    if request.method == "DELETE":
        dossier = audit.dossier
        audit.delete()
        if not dossier.audits.exists():
            dossier.delete()
        return Response(status=204)
    return Response(_detail_audit(audit))


@api_view(["PATCH"])
def anomalie_revue(request, anomalie_id):
    anomalie = get_object_or_404(Anomalie, pk=anomalie_id, audit__utilisateur=request.user)
    statut = request.data.get("statut_revue")
    commentaire = request.data.get("commentaire")
    if statut is not None:
        if statut not in STATUTS_REVUE:
            return erreur("Statut de revue inconnu.")
        anomalie.statut_revue = statut
    if commentaire is not None:
        anomalie.commentaire = str(commentaire)[:2000]
    anomalie.date_revue = timezone.now()
    anomalie.revu_par = request.user
    anomalie.save(update_fields=["statut_revue", "commentaire", "date_revue", "revu_par"])
    return Response(_anomalie_json(anomalie))


@api_view(["POST"])
def revue_groupee(request, audit_id):
    """Applique un statut de revue à plusieurs anomalies (par identifiants ou par règle)."""
    audit = _audit_de(request, audit_id)
    statut = request.data.get("statut_revue")
    if statut not in STATUTS_REVUE:
        return erreur("Statut de revue inconnu.")
    anomalies = audit.anomalies.all()
    ids = request.data.get("ids")
    regle = request.data.get("regle")
    if isinstance(ids, list) and ids:
        anomalies = anomalies.filter(id__in=[i for i in ids if isinstance(i, int)])
    elif regle in REGLES:
        anomalies = anomalies.filter(regle=regle)
    else:
        return erreur("Indiquez les anomalies (ids) ou la règle concernée.")
    nombre = anomalies.update(statut_revue=statut, date_revue=timezone.now(), revu_par=request.user)
    return Response({"success": True, "modifiees": nombre})


@api_view(["GET"])
def export_audit(request, audit_id, format_export):
    if format_export not in ("excel", "pdf"):
        return erreur("Format d'export inconnu (excel ou pdf).", status=404)
    audit = _audit_de(request, audit_id)
    try:
        if format_export == "excel":
            contenu = rapport_excel(audit)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            nom = nom_rapport(audit, "xlsx")
        else:
            contenu = rapport_pdf(audit)
            mime = "application/pdf"
            nom = nom_rapport(audit, "pdf")
    except Exception:
        logger.exception("Échec de l'export %s de l'audit %s", format_export, audit.id)
        return erreur("Impossible de générer le rapport.", status=500)
    response = HttpResponse(contenu, content_type=mime)
    response["Content-Disposition"] = f'attachment; filename="{nom}"'
    return response


@api_view(["GET"])
def dossiers(request):
    qs = (
        DossierClient.objects.filter(proprietaire=request.user)
        .annotate(nb_audits=Count("audits"), dernier_audit=Max("audits__date_audit"))
        .order_by("nom")
    )
    return Response([
        {
            "id": d.id,
            "nom": d.nom,
            "siren": d.siren,
            "nb_audits": d.nb_audits,
            "dernier_audit": d.dernier_audit.isoformat() if d.dernier_audit else None,
        }
        for d in qs
    ])


@api_view(["GET"])
def fec_demo(request):
    """FEC fictif pour essayer l'outil sans données client."""
    from .demo import NOM_FICHIER_DEMO, generer_fec_demo

    response = HttpResponse(generer_fec_demo(), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{NOM_FICHIER_DEMO}"'
    return response


# --- Écritures de correction --------------------------------------------------

STATUTS_CORRECTION = {code for code, _ in EcritureCorrection.STATUT_CHOICES}


@api_view(["PATCH"])
def correction_detail(request, correction_id):
    """Modifie une écriture proposée (lignes, date, libellé, commentaire) ou change son statut."""
    correction = get_object_or_404(EcritureCorrection, pk=correction_id, audit__utilisateur=request.user)
    donnees = request.data
    statut = donnees.get("statut", correction.statut)
    if statut not in STATUTS_CORRECTION:
        return erreur("Statut inconnu.")

    modifie_contenu = any(k in donnees for k in ("lignes", "date", "libelle"))
    if correction.pennylane_id and (modifie_contenu or statut != correction.statut):
        return erreur("Cette écriture a déjà été envoyée dans Pennylane : corrigez-la directement dans Pennylane.")
    if modifie_contenu and correction.statut == "VALIDEE" and statut == "VALIDEE":
        return erreur("Cette écriture est validée : remettez-la en proposition avant de la modifier.")

    if "lignes" in donnees:
        lignes, message = normaliser_lignes(donnees["lignes"])
        if message:
            return erreur(message)
        correction.lignes = lignes
    if "date" in donnees:
        try:
            correction.date_ecriture = date.fromisoformat(str(donnees["date"]))
        except ValueError:
            return erreur("Date invalide (format attendu : AAAA-MM-JJ).")
    if "libelle" in donnees:
        libelle = str(donnees["libelle"]).strip()[:255]
        if not libelle:
            return erreur("Le libellé de l'écriture est obligatoire.")
        correction.libelle = libelle
    if "commentaire" in donnees:
        correction.commentaire = str(donnees["commentaire"])[:2000]

    if statut == "VALIDEE":
        message = erreur_validation(correction.lignes)
        if message:
            return erreur(message)
        if correction.statut != "VALIDEE":
            correction.date_validation = timezone.now()
            correction.valide_par = request.user
    elif statut in ("PROPOSEE", "A_COMPLETER"):
        # Une écriture incomplète redevient « à compléter », une écriture complète « proposée ».
        statut = "A_COMPLETER" if erreur_validation(correction.lignes) else "PROPOSEE"
        correction.date_validation = None
        correction.valide_par = None
    correction.statut = statut
    correction.save()
    return Response(_correction_json(correction))


@api_view(["GET"])
def export_corrections(request, audit_id, format_export):
    """Fichier des écritures validées, à importer dans le logiciel comptable."""
    if format_export not in ("fec", "csv"):
        return erreur("Format inconnu (fec ou csv).", status=404)
    audit = _audit_de(request, audit_id)
    journal = str(request.query_params.get("journal", "OD")).strip().upper()
    if not JOURNAL_VALIDE.match(journal):
        return erreur("Code journal invalide (1 à 8 lettres ou chiffres).")
    validees = list(audit.corrections.filter(statut="VALIDEE").order_by("id"))
    if not validees:
        return erreur("Aucune écriture validée à exporter.")

    base = nom_rapport(audit, "x").rsplit(".", 1)[0].replace("Audit_FEC_", "Corrections_")
    if format_export == "fec":
        contenu, mime, nom = fichier_fec(validees, journal, audit.id), "text/plain; charset=utf-8", f"{base}.txt"
    else:
        contenu, mime, nom = fichier_csv(validees, journal, audit.id), "text/csv; charset=utf-8", f"{base}.csv"
    response = HttpResponse(contenu, content_type=mime)
    response["Content-Disposition"] = f'attachment; filename="{nom}"'
    return response


# --- Connecteur Pennylane -------------------------------------------------------

JETON_VALIDE = re.compile(r"^[A-Za-z0-9._\-]{20,500}$")
COMPANY_ID_VALIDE = re.compile(r"^\d{1,15}$")


def _connexion_json(connexion):
    return {"configure": bool(connexion), "apercu": connexion.apercu if connexion else "",
            "date_maj": connexion.date_maj.isoformat() if connexion else None}


@api_view(["GET", "PUT", "DELETE"])
def pennylane_connexion(request):
    """Jeton d'API Pennylane du comptable (jamais renvoyé en clair)."""
    connexion = ConnexionPennylane.objects.filter(utilisateur=request.user).first()
    if request.method == "DELETE":
        if connexion:
            connexion.delete()
        return Response(_connexion_json(None))
    if request.method == "PUT":
        jeton = str(request.data.get("jeton", "")).strip()
        if not JETON_VALIDE.match(jeton):
            return erreur("Jeton Pennylane invalide : copiez-le tel qu'affiché par Pennylane lors de sa création.")
        connexion = connexion or ConnexionPennylane(utilisateur=request.user)
        connexion.jeton_chiffre = pennylane.chiffrer(jeton)
        connexion.apercu = jeton[-4:]
        connexion.save()
    return Response(_connexion_json(connexion))


def _client_pennylane(request, audit):
    """Client Pennylane pour la société du dossier ; enregistre l'identifiant de société saisi."""
    connexion = ConnexionPennylane.objects.filter(utilisateur=request.user).first()
    if not connexion:
        raise pennylane.ErreurPennylane("Enregistrez d'abord votre jeton d'API Pennylane.")
    company_id = str(request.data.get("company_id", audit.dossier.pennylane_company_id) or "").strip()
    if company_id and not COMPANY_ID_VALIDE.match(company_id):
        raise pennylane.ErreurPennylane("L'identifiant de société Pennylane est un nombre (visible dans l'adresse de la société dans Pennylane).")
    if company_id != audit.dossier.pennylane_company_id:
        audit.dossier.pennylane_company_id = company_id
        audit.dossier.save(update_fields=["pennylane_company_id"])
    return pennylane.ClientPennylane(pennylane.dechiffrer(connexion.jeton_chiffre), company_id)


def _a_envoyer(audit):
    return list(audit.corrections.filter(statut="VALIDEE", pennylane_id="").order_by("id"))


@api_view(["POST"])
@throttle_classes([PennylaneThrottle])
def pennylane_preparer(request, audit_id):
    """Journaux de la société et correspondance proposée entre les comptes des écritures et le plan Pennylane."""
    audit = _audit_de(request, audit_id)
    corrections = _a_envoyer(audit)
    if not corrections:
        return erreur("Aucune écriture validée à envoyer.")
    try:
        client = _client_pennylane(request, audit)
        journaux = client.journaux()
        comptes = []
        for compte in pennylane.comptes_a_rapprocher(corrections):
            candidats, suggere = pennylane.rapprocher(client, compte)
            comptes.append({**compte, "candidats": candidats, "suggere": suggere, "creable": pennylane.peut_creer(compte)})
    except pennylane.ErreurPennylane as e:
        return erreur(str(e), status=502 if e.status and e.status >= 500 else 400)

    journaux = [{"id": j["id"], "code": j.get("code", ""), "libelle": j.get("label", ""), "type": j.get("type", "")} for j in journaux]
    journal_od = next((j["id"] for j in journaux if j["code"].upper() == "OD"), None)
    return Response({
        "company_id": audit.dossier.pennylane_company_id,
        "ecritures": [{"id": c.id, "titre": c.titre} for c in corrections],
        "journaux": journaux,
        "journal_suggere": journal_od,
        "comptes": comptes,
    })


@api_view(["POST"])
@throttle_classes([PennylaneThrottle])
def pennylane_envoyer(request, audit_id):
    """Crée dans Pennylane les écritures validées non encore envoyées."""
    audit = _audit_de(request, audit_id)
    corrections = _a_envoyer(audit)
    if not corrections:
        return erreur("Aucune écriture validée à envoyer.")
    journal_id = str(request.data.get("journal_id", "")).strip()
    if not COMPANY_ID_VALIDE.match(journal_id):
        return erreur("Choisissez le journal Pennylane dans lequel enregistrer les écritures.")
    choix = request.data.get("comptes")
    if not isinstance(choix, dict):
        return erreur("Correspondance des comptes manquante.")
    a_rapprocher = pennylane.comptes_a_rapprocher(corrections)
    correspondance = {}
    for compte in a_rapprocher:
        valeur = str(choix.get(compte["cle"], "")).strip()
        libelle = f"{compte['compte']}{' / ' + compte['aux_num'] if compte['aux_num'] else ''}"
        if valeur == "creer" and pennylane.peut_creer(compte):
            correspondance[compte["cle"]] = "creer"
        elif COMPANY_ID_VALIDE.match(valeur):
            correspondance[compte["cle"]] = valeur
        else:
            return erreur(f"Choisissez le compte Pennylane correspondant au compte {libelle}.")

    envoyees, erreurs = [], []
    try:
        client = _client_pennylane(request, audit)
        for compte in a_rapprocher:
            if correspondance[compte["cle"]] == "creer":
                cree = client.creer_compte(compte["compte"], compte["compte_lib"])
                correspondance[compte["cle"]] = str(cree["id"])
        for correction in corrections:
            with transaction.atomic():
                # Verrou : une écriture ne part qu'une fois, même en cas de double clic.
                verrou = EcritureCorrection.objects.select_for_update().get(pk=correction.pk)
                if verrou.pennylane_id or verrou.statut != "VALIDEE":
                    continue
                try:
                    reponse = client.creer_ecriture(pennylane.corps_ecriture(verrou, journal_id, correspondance))
                except pennylane.ErreurPennylane as e:
                    if e.status in (401, 403):
                        raise
                    erreurs.append({"id": verrou.id, "titre": verrou.titre, "message": str(e)})
                    continue
                verrou.pennylane_id = str(reponse.get("id", ""))[:40] or "?"
                verrou.date_envoi = timezone.now()
                verrou.save(update_fields=["pennylane_id", "date_envoi"])
                envoyees.append(verrou.id)
    except pennylane.ErreurPennylane as e:
        erreurs.append({"id": None, "titre": "", "message": str(e)})

    logger.info("Audit %s : %s écriture(s) envoyée(s) dans Pennylane, %s erreur(s)", audit.id, len(envoyees), len(erreurs))
    return Response({
        "envoyees": envoyees,
        "erreurs": erreurs,
        "corrections": [_correction_json(c) for c in audit.corrections.all()],
    })
