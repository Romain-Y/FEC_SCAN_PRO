import json
import logging
import re
from io import BytesIO
from xml.sax.saxutils import escape

import pandas as pd
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from .audit_logic import executer_audit_complet
from .models import Anomalie, AuditFEC, DossierClient

logger = logging.getLogger(__name__)

EXTENSIONS_AUTORISEES = (".txt", ".csv")


# --- Limitation du nombre de requêtes ---------------------------------------

class AuthThrottle(AnonRateThrottle):
    """Limite les tentatives de connexion / inscription par adresse IP."""
    scope = "auth"


class UploadThrottle(UserRateThrottle):
    scope = "upload"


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


# --- Routes authentifiées ------------------------------------------------------

@api_view(["GET"])
def historique_audits(request):
    audits = (
        AuditFEC.objects.filter(utilisateur=request.user)
        .select_related("dossier")
        .order_by("-date_audit")
    )
    data = [
        {
            "id": audit.id,
            "client": f"{audit.dossier.nom} ({audit.dossier.siren or 'N/A'})",
            "fichier": audit.fichier_nom,
            "date": audit.date_audit.strftime("%d/%m/%Y %H:%M"),
            "exercice_annee": audit.exercice_annee,
            "total_anomalies": audit.total_anomalies,
            "montant_risque": float(audit.montant_risque),
            "equilibre_debit_credit": audit.equilibre_debit_credit,
            "structure_18_colonnes_valide": audit.structure_18_colonnes_valide,
        }
        for audit in audits
    ]
    return Response(data)


def _dossier_pour(utilisateur, nom_client, siren):
    """Retrouve ou crée le dossier du client, toujours limité au comptable connecté."""
    if siren:
        dossier, cree = DossierClient.objects.get_or_create(
            proprietaire=utilisateur, siren=siren, defaults={"nom": nom_client}
        )
        if not cree and dossier.nom != nom_client:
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

    nom_client = str(request.POST.get("nom_client", "")).strip()[:255] or "Client sans nom"
    siren = re.sub(r"\s", "", str(request.POST.get("siren", "")))
    if siren and not siren_valide(siren):
        return erreur("Numéro SIREN invalide (9 chiffres attendus, clé de contrôle incorrecte).")

    resultat_audit = executer_audit_complet(fichier)
    if not resultat_audit.get("success", False):
        return Response(resultat_audit, status=400)

    stats = resultat_audit.get("stats", {})
    metadonnees = resultat_audit.get("metadonnees", {})

    with transaction.atomic():
        dossier_client = _dossier_pour(request.user, nom_client, siren)
        audit_enregistre = AuditFEC.objects.create(
            dossier=dossier_client,
            utilisateur=request.user,
            fichier_nom=fichier.name[:255],
            exercice_annee=metadonnees.get("exercice_annee"),
            nb_lignes_total=metadonnees.get("nb_lignes", 0),
            equilibre_debit_credit=metadonnees.get("equilibre", True),
            structure_18_colonnes_valide=metadonnees.get("structure_valide", True),
            total_anomalies=stats.get("total_anomalies", 0),
            montant_risque=stats.get("montant_risque", 0.0),
        )
        Anomalie.objects.bulk_create(
            [
                Anomalie(
                    audit=audit_enregistre,
                    gravite=ano.get("Gravite", "MOYENNE"),
                    type_anomalie=str(ano.get("Type_Anomalie", "Inconnu"))[:255],
                    date_ecriture=ano.get("Date_str") or None,
                    journal=str(ano.get("Journal", ""))[:50],
                    piece=str(ano.get("Piece", ""))[:100],
                    compte=str(ano.get("Compte", ""))[:50],
                    libelle_ecriture=str(ano.get("Libelle", ""))[:255],
                    debit=ano.get("Debit") or 0.0,
                    credit=ano.get("Credit") or 0.0,
                )
                for ano in resultat_audit.get("anomalies", [])
            ]
        )

    resultat_audit["audit_id"] = audit_enregistre.id
    return Response(resultat_audit)


# --- Exports -------------------------------------------------------------------

COLONNES_EXPORT = ["Gravite", "Type_Anomalie", "Date_str", "Journal", "Piece", "Compte", "Libelle", "Debit", "Credit"]


def _lire_rapport(request):
    data = request.data if isinstance(request.data, dict) else json.loads(request.body or "{}")
    anomalies = data.get("anomalies") or []
    stats = data.get("stats") or {}
    if not isinstance(anomalies, list) or not isinstance(stats, dict):
        raise ValueError("Données de rapport invalides.")
    return anomalies, stats


def _nombre(valeur):
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return 0.0


@api_view(["POST"])
def export_excel(request):
    try:
        anomalies, stats = _lire_rapport(request)
    except (ValueError, json.JSONDecodeError):
        return erreur("Données de rapport invalides.")

    try:
        output = BytesIO()
        with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
            pd.DataFrame(
                {
                    "Total Anomalies": [int(_nombre(stats.get("total_anomalies", 0)))],
                    "Montant Total Risque (€)": [_nombre(stats.get("montant_risque", 0.0))],
                }
            ).to_excel(writer, sheet_name="SYNTHESE", index=False)

            if anomalies:
                df_anomalies = pd.DataFrame(anomalies)
                cols = [c for c in COLONNES_EXPORT if c in df_anomalies.columns]
                df_anomalies[cols].to_excel(writer, sheet_name="DETAILS", index=False)
                worksheet = writer.sheets["DETAILS"]
                for i in range(len(cols)):
                    worksheet.set_column(i, i, 20)
            else:
                pd.DataFrame(["Aucune anomalie"]).to_excel(
                    writer, sheet_name="DETAILS", header=False, index=False
                )
    except Exception:
        logger.exception("Échec de la génération de l'export Excel")
        return erreur("Impossible de générer le rapport Excel.", status=500)

    response = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="Rapport_Audit_FEC.xlsx"'
    return response


@api_view(["POST"])
def export_pdf(request):
    try:
        anomalies, stats = _lire_rapport(request)
    except (ValueError, json.JSONDecodeError):
        return erreur("Données de rapport invalides.")

    try:
        output = BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4))
        styles = getSampleStyleSheet()
        elements = [
            Paragraph("Rapport d'Audit FEC - Synthèse", styles["Title"]),
            Spacer(1, 15),
            Paragraph(
                f"<b>Total des anomalies détectées :</b> {int(_nombre(stats.get('total_anomalies', 0)))}<br/>"
                f"<b>Montant global du risque financier :</b> {_nombre(stats.get('montant_risque', 0.0)):,.2f} €".replace(",", " "),
                styles["Normal"],
            ),
            Spacer(1, 20),
        ]

        if anomalies:
            table_data = [["Gravité", "Règle enfreinte", "JRN", "Pièce", "Compte", "Libellé", "Débit", "Crédit"]]
            for ano in anomalies[:150]:
                table_data.append([
                    escape(str(ano.get("Gravite", ""))),
                    escape(str(ano.get("Type_Anomalie", ""))[:30]),
                    escape(str(ano.get("Journal", ""))),
                    escape(str(ano.get("Piece", ""))[:15]),
                    escape(str(ano.get("Compte", ""))),
                    escape(str(ano.get("Libelle", ""))[:25]),
                    f"{_nombre(ano.get('Debit')):.2f}",
                    f"{_nombre(ano.get('Credit')):.2f}",
                ])
            table = Table(table_data)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f8fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ]))
            elements.append(table)
            if len(anomalies) > 150:
                elements.append(Spacer(1, 10))
                elements.append(Paragraph(
                    f"… {len(anomalies) - 150} anomalies supplémentaires : voir l'export Excel.",
                    styles["Italic"],
                ))
        else:
            elements.append(Paragraph("Aucune anomalie détectée. Fichier conforme.", styles["Normal"]))

        doc.build(elements)
    except Exception:
        logger.exception("Échec de la génération de l'export PDF")
        return erreur("Impossible de générer le rapport PDF.", status=500)

    response = HttpResponse(output.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="Rapport_Audit_FEC.pdf"'
    return response
