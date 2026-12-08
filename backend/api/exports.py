"""Génération des rapports d'audit (Excel et PDF) à partir d'un audit enregistré."""
import re
import unicodedata
from io import BytesIO
from xml.sax.saxutils import escape

import pandas as pd
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .audit_logic import REGLES
from .models import Anomalie, EcritureCorrection

LIBELLES_STATUT = {
    "CONFORME": "Conforme",
    "AVERTISSEMENT": "Anomalies à examiner",
    "NON_CONFORME": "Non conforme : risque de rejet",
}
LIBELLES_REVUE = dict(Anomalie.REVUE_CHOICES)
MAX_LIGNES_PDF = 400


def _date_fr(d):
    return d.strftime("%d/%m/%Y") if d else "—"


def _euros(v):
    return f"{float(v):,.2f} €".replace(",", " ").replace(".", ",")


def _synthese(audit):
    m = audit.metadonnees or {}
    exercice = f"du {_date_fr(audit.date_debut_exercice)} au {_date_fr(audit.date_fin_exercice)}"
    if m.get("exercice_source"):
        exercice += f" ({m['exercice_source']})"
    return [
        ("Client", audit.dossier.nom),
        ("SIREN", audit.dossier.siren or "—"),
        ("Fichier analysé", audit.fichier_nom),
        ("Exercice", exercice),
        ("Date de l'audit", timezone.localtime(audit.date_audit).strftime("%d/%m/%Y %H:%M")),
        ("Réalisé par", audit.utilisateur.get_username() if audit.utilisateur else "—"),
        ("Conclusion", LIBELLES_STATUT.get(audit.statut, audit.statut)),
        ("Lignes d'écritures", f"{audit.nb_lignes_total:,}".replace(",", " ")),
        ("Structure DGFiP (18 colonnes)", "Conforme" if audit.structure_18_colonnes_valide
            else "Colonnes manquantes : " + ", ".join(m.get("colonnes_manquantes", []))),
        ("Total débit", _euros(audit.total_debit)),
        ("Total crédit", _euros(audit.total_credit)),
        ("Équilibre débit / crédit", "Oui" if audit.equilibre_debit_credit
            else f"Non (écart {_euros(audit.total_debit - audit.total_credit)})"),
        ("Anomalies détectées", str(audit.total_anomalies)),
        ("Montant concerné", _euros(audit.montant_risque)),
    ]


def _par_regle(audit):
    lignes = []
    for code, nombre in (audit.stats or {}).get("par_regle", {}).items():
        regle = REGLES.get(code, {})
        lignes.append({
            "Gravité": regle.get("gravite", ""),
            "Contrôle": regle.get("titre", code),
            "Nombre": nombre,
            "Explication": regle.get("explication", ""),
            "Recommandation": regle.get("conseil", ""),
        })
    return lignes


def _anomalies(audit):
    return [
        {
            "Gravité": a.gravite,
            "Contrôle": a.type_anomalie,
            "Détail": a.detail,
            "Date": a.date_ecriture,
            "Journal": a.journal or "",
            "N° écriture": a.ecriture_num,
            "Pièce": a.piece or "",
            "Compte": a.compte,
            "Intitulé": a.compte_lib,
            "Libellé": a.libelle_ecriture or "",
            "Débit": float(a.debit),
            "Crédit": float(a.credit),
            "Statut de revue": LIBELLES_REVUE.get(a.statut_revue, a.statut_revue),
            "Commentaire": a.commentaire,
            "Ligne du fichier": a.ligne_fichier,
        }
        for a in audit.anomalies.all()
    ]


def nom_rapport(audit, extension):
    # Nom de fichier en ASCII : les en-têtes HTTP ne transportent pas les accents.
    ascii_nom = unicodedata.normalize("NFKD", audit.dossier.nom).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", ascii_nom)[:40].strip("_") or "client"
    annee = audit.exercice_annee or ""
    return f"Audit_FEC_{base}_{annee}_{audit.id}.{extension}"


# --------------------------------------------------------------------------
# Excel
# --------------------------------------------------------------------------

def rapport_excel(audit):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        wb = writer.book
        titre = wb.add_format({"bold": True, "font_size": 14, "font_color": "#0f172a"})
        gras = wb.add_format({"bold": True, "bg_color": "#f1f5f9", "border": 1})
        normal = wb.add_format({"border": 1, "text_wrap": True, "valign": "top"})
        entete = wb.add_format({"bold": True, "bg_color": "#0f172a", "font_color": "white", "border": 1, "text_wrap": True, "valign": "vcenter"})
        euros = wb.add_format({"num_format": "#,##0.00 €"})
        date_fmt = wb.add_format({"num_format": "dd/mm/yyyy"})

        # Onglet Synthèse
        ws = wb.add_worksheet("Synthèse")
        writer.sheets["Synthèse"] = ws
        ws.write(0, 0, "Rapport d'audit FEC", titre)
        for i, (cle, valeur) in enumerate(_synthese(audit), start=2):
            ws.write(i, 0, cle, gras)
            ws.write(i, 1, valeur, normal)
        ws.set_column(0, 0, 32)
        ws.set_column(1, 1, 70)

        regles = _par_regle(audit)
        debut = len(_synthese(audit)) + 4
        ws.write(debut - 1, 0, "Synthèse par contrôle", titre)
        colonnes = ["Gravité", "Contrôle", "Nombre", "Explication", "Recommandation"]
        for j, col in enumerate(colonnes):
            ws.write(debut, j, col, entete)
        for i, ligne in enumerate(regles, start=debut + 1):
            for j, col in enumerate(colonnes):
                ws.write(i, j, ligne[col], normal)
        ws.set_column(2, 2, 10)
        ws.set_column(3, 4, 60)

        # Onglet Anomalies
        df = pd.DataFrame(_anomalies(audit))
        if df.empty:
            pd.DataFrame({"Résultat": ["Aucune anomalie détectée."]}).to_excel(writer, sheet_name="Anomalies", index=False)
        else:
            df.to_excel(writer, sheet_name="Anomalies", index=False)
            wa = writer.sheets["Anomalies"]
            for j, col in enumerate(df.columns):
                wa.write(0, j, col, entete)
            largeurs = {"Gravité": 11, "Contrôle": 30, "Détail": 40, "Date": 11, "Journal": 8, "N° écriture": 11,
                        "Pièce": 12, "Compte": 14, "Intitulé": 25, "Libellé": 35, "Débit": 13, "Crédit": 13,
                        "Statut de revue": 15, "Commentaire": 40, "Ligne du fichier": 10}
            for j, col in enumerate(df.columns):
                fmt = euros if col in ("Débit", "Crédit") else date_fmt if col == "Date" else None
                wa.set_column(j, j, largeurs.get(col, 15), fmt)
            wa.freeze_panes(1, 0)
            wa.autofilter(0, 0, len(df), len(df.columns) - 1)

        # Onglet Corrections : écritures proposées et leur statut
        corrections = list(audit.corrections.all())
        if corrections:
            libelles = dict(EcritureCorrection.STATUT_CHOICES)
            lignes = [
                {
                    "Correction": c.titre, "Statut": libelles.get(c.statut, c.statut), "Date": c.date_ecriture,
                    "Compte": l["compte"], "Auxiliaire": l["aux_num"], "Libellé": l["libelle"],
                    "Débit": l["debit"], "Crédit": l["credit"], "Commentaire": c.commentaire,
                }
                for c in corrections for l in c.lignes
            ]
            dc = pd.DataFrame(lignes)
            dc.to_excel(writer, sheet_name="Corrections", index=False)
            wc = writer.sheets["Corrections"]
            for j, col in enumerate(dc.columns):
                wc.write(0, j, col, entete)
                fmt = euros if col in ("Débit", "Crédit") else date_fmt if col == "Date" else None
                wc.set_column(j, j, {"Correction": 45, "Libellé": 45, "Commentaire": 40}.get(col, 13), fmt)
            wc.freeze_panes(1, 0)
    return output.getvalue()


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------

COULEURS_GRAVITE = {"CRITIQUE": "#dc2626", "HAUTE": "#ea580c", "MOYENNE": "#ca8a04"}


def rapport_pdf(audit):
    output = BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm,
        title=f"Audit FEC - {audit.dossier.nom}", author="FEC SCAN PRO",
    )
    styles = getSampleStyleSheet()
    petit = ParagraphStyle("petit", parent=styles["Normal"], fontSize=7.5, leading=9)
    petit_droite = ParagraphStyle("petit_droite", parent=petit, alignment=TA_RIGHT)
    cellule = ParagraphStyle("cellule", parent=styles["Normal"], fontSize=9, leading=11)

    entete = ParagraphStyle("entete", parent=petit, textColor=colors.white, fontName="Helvetica-Bold")

    def style_gravite(gravite):
        return ParagraphStyle(
            f"g_{gravite}", parent=petit, fontName="Helvetica-Bold",
            textColor=colors.HexColor(COULEURS_GRAVITE.get(gravite, "#000000")),
        )

    def p(texte, style=petit):
        return Paragraph(escape(str(texte or "")), style)

    elements = [
        Paragraph("Rapport d'audit du Fichier des Écritures Comptables", styles["Title"]),
        Spacer(1, 4),
    ]

    synthese = [[p(cle, cellule), p(valeur, cellule)] for cle, valeur in _synthese(audit)]
    t = Table(synthese, colWidths=[70 * mm, 190 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    elements += [t, Spacer(1, 10)]

    regles = _par_regle(audit)
    if regles:
        donnees = [[p(c, entete) for c in ("Gravité", "Contrôle", "Nb", "Recommandation")]]
        for r in regles:
            donnees.append([p(r["Gravité"], style_gravite(r["Gravité"])), p(r["Contrôle"]), p(r["Nombre"], petit_droite), p(r["Recommandation"])])
        t = Table(donnees, colWidths=[22 * mm, 60 * mm, 14 * mm, 177 * mm], repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        t.setStyle(TableStyle(style))
        elements += [KeepTogether([Paragraph("Synthèse par contrôle", styles["Heading2"]), t]), Spacer(1, 10)]

    anomalies = _anomalies(audit)
    elements.append(Paragraph("Détail des anomalies", styles["Heading2"]))
    if not anomalies:
        elements.append(Paragraph("Aucune anomalie détectée.", styles["Normal"]))
    else:
        entetes = ["Gravité", "Contrôle", "Date", "Jnl", "N°", "Compte", "Libellé / détail", "Débit", "Crédit", "Revue", "Commentaire"]
        donnees = [[p(h, entete) for h in entetes]]
        for a in anomalies[:MAX_LIGNES_PDF]:
            libelle = a["Libellé"] + (f" — {a['Détail']}" if a["Détail"] else "")
            donnees.append([
                p(a["Gravité"], style_gravite(a["Gravité"])), p(a["Contrôle"]), p(_date_fr(a["Date"]) if a["Date"] else ""),
                p(a["Journal"]), p(a["N° écriture"]), p(a["Compte"]), p(libelle),
                p(_euros(a["Débit"]) if a["Débit"] else "", petit_droite),
                p(_euros(a["Crédit"]) if a["Crédit"] else "", petit_droite),
                p(a["Statut de revue"]), p(a["Commentaire"]),
            ])
        largeurs = [18, 38, 19, 9, 12, 22, 62, 20, 20, 17, 36]
        t = Table(donnees, colWidths=[w * mm for w in largeurs], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        elements.append(t)
        if len(anomalies) > MAX_LIGNES_PDF:
            elements += [Spacer(1, 6), Paragraph(
                f"… {len(anomalies) - MAX_LIGNES_PDF} anomalies supplémentaires figurent dans l'export Excel.",
                styles["Italic"],
            )]

    def pied_de_page(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(12 * mm, 7 * mm, f"FEC SCAN PRO — {audit.dossier.nom} — audit n° {audit.id}")
        canvas.drawRightString(landscape(A4)[0] - 12 * mm, 7 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=pied_de_page, onLaterPages=pied_de_page)
    return output.getvalue()
