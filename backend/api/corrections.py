"""
Écritures de correction proposées à l'expert-comptable.

Le FEC n'est jamais modifié : on corrige la comptabilité en passant de nouvelles
écritures (contrepassation, reclassement), puis on régénère le FEC depuis le
logiciel. FEC SCAN PRO prépare ces écritures ; le comptable les complète, les
valide, puis les importe dans son logiciel (fichier au format FEC ou CSV).

Une proposition est un dictionnaire :
    regle, titre, explication, source, statut (PROPOSEE ou A_COMPLETER),
    date (ISO), libelle, lignes = [{compte, compte_lib, aux_num, aux_lib,
    libelle, debit, credit}]
"""
import csv
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO

from .audit_logic import COLONNES_DGFIP, _cle_ecriture, _euros, _soldes_tiers

LIBELLES_COMPTES = {
    "4091": "Fournisseurs - Avances et acomptes versés sur commandes",
    "4191": "Clients - Avances et acomptes reçus sur commandes",
    "44566": "TVA déductible sur autres biens et services",
}
TAUX_TVA_HYPOTHESE = Decimal("0.20")
CHARGES_TAXABLES = re.compile(r"6(0|1[0-57-9]|2[0-68-9])")


def _ligne(compte, libelle, debit=0, credit=0, compte_lib="", aux_num="", aux_lib=""):
    racine = next((r for r in LIBELLES_COMPTES if compte.startswith(r)), None)
    return {
        "compte": compte, "compte_lib": compte_lib or LIBELLES_COMPTES.get(racine, ""),
        "aux_num": aux_num, "aux_lib": aux_lib, "libelle": libelle[:255],
        "debit": round(float(debit), 2), "credit": round(float(credit), 2),
    }


def compte_du_plan(df, racine):
    """Numéro de compte adapté au plan comptable du client : un compte existant
    commençant par la racine (ex. 409100 pour 4091), sinon la racine complétée
    par des zéros jusqu'à la longueur habituelle des comptes du fichier."""
    existants = sorted(c for c in df["CompteNum"].unique() if c.startswith(racine))
    if existants:
        return existants[0]
    longueur = int(df["CompteNum"].str.len().mode().iloc[0]) if len(df) else len(racine)
    return racine.ljust(max(longueur, len(racine)), "0")


def _date_correction(ctx):
    """Les corrections sont datées de la clôture de l'exercice audité."""
    return (ctx.get("fin") or date.today()).isoformat()


# --------------------------------------------------------------------------
# Propositions
# --------------------------------------------------------------------------

def _doublons(df, ctx):
    """Contrepassation des écritures saisies en double (copie exacte d'une autre écriture)."""
    propositions = []
    if not ctx.get("doublons"):
        return propositions
    cle = _cle_ecriture(df)
    contenu = {}

    def lignes_de(ecriture):
        if ecriture not in contenu:
            contenu[ecriture] = df[cle == ecriture]
        return contenu[ecriture]

    def empreinte(lignes):
        return sorted(zip(lignes["CompteNum"], lignes["CompAuxNum"], lignes["Debit"], lignes["Credit"], lignes["EcritureLib"]))

    deja = set()
    for groupe in ctx["doublons"]:
        originale = groupe[0]
        for copie in groupe[1:]:
            if copie in deja or copie == originale:
                continue
            l_orig, l_copie = lignes_de(originale), lignes_de(copie)
            # On ne propose l'annulation que si l'écriture entière est identique à l'originale.
            if empreinte(l_orig) != empreinte(l_copie):
                continue
            deja.add(copie)
            journal, numero = copie.split("|", 1)
            piece = l_copie["PieceRef"].iloc[0]
            propositions.append({
                "regle": "DOUBLON",
                "titre": f"Annulation du doublon {journal} n° {numero}",
                "explication": (
                    f"L'écriture {journal} n° {numero} reprend à l'identique l'écriture "
                    f"{originale.replace('|', ' n° ')}. La contrepassation l'annule. "
                    "Vérifiez avant de valider qu'il ne s'agit pas de deux opérations réelles."
                ),
                "source": f"Écriture {journal} n° {numero}" + (f" · pièce {piece}" if piece else ""),
                "statut": "PROPOSEE",
                "date": _date_correction(ctx),
                "libelle": f"Annulation doublon {journal} {numero}",
                "lignes": [
                    _ligne(
                        r["CompteNum"], f"Annulation doublon - {r['EcritureLib']}",
                        debit=r["Credit"], credit=r["Debit"], compte_lib=r["CompteLib"],
                        aux_num=r["CompAuxNum"], aux_lib=r["CompAuxLib"],
                    )
                    for _, r in l_copie.iterrows()
                ],
            })
    return propositions


def _comptes_attente(df, ctx):
    """Reclassement du solde des comptes d'attente : le compte de destination est à choisir."""
    propositions = []
    attente = df[df["CompteNum"].str.match(r"47[1-5]")]
    for compte, lignes in attente.groupby("CompteNum"):
        solde = round(float(lignes["Debit"].sum() - lignes["Credit"].sum()), 2)
        if abs(solde) <= 0.01:
            continue
        libelle = f"Reclassement solde {compte}"
        ligne_attente = _ligne(compte, libelle, debit=max(-solde, 0), credit=max(solde, 0), compte_lib=lignes["CompteLib"].iloc[0])
        contrepartie = _ligne("", libelle, debit=max(solde, 0), credit=max(-solde, 0))
        propositions.append({
            "regle": "COMPTE_ATTENTE",
            "titre": f"Solder le compte d'attente {compte}",
            "explication": (
                f"Le compte {compte} présente un solde de {_euros(solde)}. Indiquez le compte définitif "
                "(client, fournisseur, charge…) une fois l'opération identifiée."
            ),
            "source": f"Compte {compte}",
            "statut": "A_COMPLETER",
            "date": _date_correction(ctx),
            "libelle": libelle,
            "lignes": [ligne_attente, contrepartie],
        })
    return propositions


def _tiers(df, ctx):
    """Reclassement des soldes anormaux de tiers en avances et acomptes."""
    propositions = []
    cas = (
        ("401", "FOURNISSEUR_DEBITEUR", 1, "4091", "acompte versé au fournisseur"),
        ("411", "CLIENT_CREDITEUR", -1, "4191", "acompte reçu du client"),
    )
    for prefixe, regle, sens, compte_avance, nature in cas:
        soldes = _soldes_tiers(df, prefixe)
        if soldes.empty:
            continue
        compte_avance = compte_du_plan(df, compte_avance)
        for (compte, aux), s in soldes[soldes["Solde"] * sens > 1.0].iterrows():
            montant = abs(float(s["Solde"]))
            nom = s["CompAuxLib"] or s["CompteLib"] or aux or compte
            libelle = f"Reclassement {nature} {nom}"[:255]
            ligne_tiers = _ligne(
                compte, libelle, debit=montant if sens < 0 else 0, credit=montant if sens > 0 else 0,
                compte_lib=s["CompteLib"], aux_num=aux, aux_lib=s["CompAuxLib"],
            )
            ligne_avance = _ligne(compte_avance, libelle, debit=montant if sens > 0 else 0, credit=montant if sens < 0 else 0)
            propositions.append({
                "regle": regle,
                "titre": f"Reclasser le solde de {nom} en {compte_avance}",
                "explication": (
                    f"Le compte {compte}{' / ' + aux if aux else ''} présente un solde "
                    f"{'débiteur' if sens > 0 else 'créditeur'} de {_euros(montant)}. S'il s'agit d'un {nature}, "
                    f"il se reclasse en {compte_avance}. S'il s'agit d'un avoir non imputé ou d'un paiement en double, "
                    "rejetez cette proposition et lettrez le compte dans le logiciel."
                ),
                "source": f"Compte {compte}" + (f" / {aux}" if aux else ""),
                "statut": "PROPOSEE",
                "date": _date_correction(ctx),
                "libelle": libelle,
                "lignes": [ligne_avance, ligne_tiers] if sens > 0 else [ligne_tiers, ligne_avance],
            })
    return propositions


def _achats_sans_tva(df, ctx):
    """Récupération de la TVA, en supposant que la charge a été saisie TTC au taux de 20 %."""
    propositions = []
    if not (df["EcritureNum"] != "").any():
        return propositions
    cle = _cle_ecriture(df)
    compte_tva = compte_du_plan(df, "44566")
    comptes = df.groupby(cle)["CompteNum"].agg(tuple)
    for ecriture, liste in comptes.items():
        if not (any(c.startswith("401") for c in liste) and not any(c.startswith("4456") for c in liste)):
            continue
        lignes = df[(cle == ecriture) & df["CompteNum"].str.match(CHARGES_TAXABLES) & ~df["JournalCode"].isin(ctx["an"])]
        lignes = lignes[lignes["Debit"] > 0]
        if lignes.empty:
            continue
        journal, numero = ecriture.split("|", 1)
        libelle = f"Récupération TVA {journal} {numero}"
        ecritures = []
        total_tva = Decimal("0")
        for _, r in lignes.iterrows():
            ttc = Decimal(str(r["Debit"]))
            tva = (ttc - ttc / (1 + TAUX_TVA_HYPOTHESE)).quantize(Decimal("0.01"))
            total_tva += tva
            ecritures.append(_ligne(r["CompteNum"], f"{libelle} - {r['EcritureLib']}", credit=tva, compte_lib=r["CompteLib"]))
        ecritures.insert(0, _ligne(compte_tva, libelle, debit=total_tva, compte_lib=LIBELLES_COMPTES["44566"]))
        piece = lignes["PieceRef"].iloc[0]
        propositions.append({
            "regle": "ACHAT_SANS_TVA",
            "titre": f"Récupérer la TVA de l'écriture {journal} n° {numero}",
            "explication": (
                "Hypothèse à confirmer sur la facture : la charge a été saisie TTC et la facture comporte "
                "une TVA de 20 % récupérable. Si l'achat est exonéré (loyer d'habitation, assurance, "
                "fournisseur non assujetti…), rejetez la proposition. Sinon, ajustez le montant de TVA."
            ),
            "source": f"Écriture {journal} n° {numero}" + (f" · pièce {piece}" if piece else ""),
            "statut": "PROPOSEE",
            "date": _date_correction(ctx),
            "libelle": libelle,
            "lignes": ecritures,
        })
    return propositions


def proposer_corrections(df, ctx):
    return _doublons(df, ctx) + _comptes_attente(df, ctx) + _tiers(df, ctx) + _achats_sans_tva(df, ctx)


# --------------------------------------------------------------------------
# Contrôle des lignes saisies par le comptable
# --------------------------------------------------------------------------

COMPTE_VALIDE = re.compile(r"^[0-9][0-9A-Za-z]{0,19}$")


def normaliser_lignes(lignes):
    """Vérifie et nettoie des lignes reçues de l'interface. Renvoie (lignes, message d'erreur)."""
    if not isinstance(lignes, list) or not 2 <= len(lignes) <= 200:
        return None, "Une écriture comporte au moins deux lignes."
    propres = []
    for i, ligne in enumerate(lignes, start=1):
        if not isinstance(ligne, dict):
            return None, f"Ligne {i} invalide."
        try:
            debit = Decimal(str(ligne.get("debit") or 0)).quantize(Decimal("0.01"))
            credit = Decimal(str(ligne.get("credit") or 0)).quantize(Decimal("0.01"))
        except InvalidOperation:
            return None, f"Ligne {i} : montant invalide."
        propres.append({
            "compte": str(ligne.get("compte", "")).strip().replace(" ", "")[:20],
            "compte_lib": str(ligne.get("compte_lib", "")).strip()[:255],
            "aux_num": str(ligne.get("aux_num", "")).strip()[:50],
            "aux_lib": str(ligne.get("aux_lib", "")).strip()[:255],
            "libelle": str(ligne.get("libelle", "")).strip()[:255],
            "debit": float(debit),
            "credit": float(credit),
        })
    return propres, None


def erreur_validation(lignes):
    """Conditions pour valider une écriture : comptes renseignés, montants cohérents, équilibre."""
    total_debit = total_credit = Decimal("0")
    for i, l in enumerate(lignes, start=1):
        if not COMPTE_VALIDE.match(l["compte"]):
            return f"Ligne {i} : numéro de compte manquant ou invalide."
        debit, credit = Decimal(str(l["debit"])), Decimal(str(l["credit"]))
        if debit < 0 or credit < 0:
            return f"Ligne {i} : les montants doivent être positifs."
        if (debit > 0) == (credit > 0):
            return f"Ligne {i} : renseignez soit un débit, soit un crédit."
        if not l["libelle"]:
            return f"Ligne {i} : libellé manquant."
        total_debit += debit
        total_credit += credit
    if total_debit != total_credit:
        return f"Écriture déséquilibrée : débit {total_debit} ≠ crédit {total_credit}."
    return None


# --------------------------------------------------------------------------
# Fichiers d'import pour le logiciel comptable
# --------------------------------------------------------------------------

JOURNAL_VALIDE = re.compile(r"^[A-Z0-9]{1,8}$")


def _montant_fr(valeur):
    return f"{valeur:.2f}".replace(".", ",")


def _nettoyer(texte):
    """Le FEC interdit tabulations et retours à la ligne dans les champs."""
    return re.sub(r"[\t\r\n|]+", " ", str(texte or "")).strip()


def fichier_fec(corrections, journal, audit_id):
    """Écritures validées au format FEC (18 colonnes, tabulation), importable par la plupart des logiciels."""
    sortie = ["\t".join(COLONNES_DGFIP)]
    for n, correction in enumerate(corrections, start=1):
        jour = correction.date_ecriture.strftime("%Y%m%d")
        piece = f"CORR{audit_id}-{n}"
        for l in correction.lignes:
            sortie.append("\t".join([
                journal, "Opérations diverses", str(n), jour,
                _nettoyer(l["compte"]), _nettoyer(l["compte_lib"]), _nettoyer(l["aux_num"]), _nettoyer(l["aux_lib"]),
                piece, jour, _nettoyer(l["libelle"]),
                _montant_fr(l["debit"]), _montant_fr(l["credit"]),
                "", "", "", "", "",
            ]))
    return ("\r\n".join(sortie) + "\r\n").encode("utf-8")


def fichier_csv(corrections, journal, audit_id):
    """Écritures validées en CSV (séparateur « ; », compatible Excel), pour les imports paramétrables."""
    tampon = StringIO()
    w = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
    w.writerow(["Journal", "Date", "Pièce", "Compte", "Libellé compte", "Compte auxiliaire", "Libellé auxiliaire", "Libellé", "Débit", "Crédit"])
    for n, correction in enumerate(corrections, start=1):
        jour = correction.date_ecriture.strftime("%d/%m/%Y")
        for l in correction.lignes:
            w.writerow([
                journal, jour, f"CORR{audit_id}-{n}", l["compte"], l["compte_lib"], l["aux_num"], l["aux_lib"],
                l["libelle"], _montant_fr(l["debit"]), _montant_fr(l["credit"]),
            ])
    return ("﻿" + tampon.getvalue()).encode("utf-8")
