"""
Moteur d'audit des Fichiers des Écritures Comptables (FEC).

Le format est défini par l'article A.47 A-1 du Livre des procédures fiscales :
18 colonnes, séparateur tabulation ou barre verticale, dates au format AAAAMMJJ,
montants avec la virgule comme séparateur décimal.

Point d'entrée : ``executer_audit_complet(fichier, nom_fichier, date_debut, date_fin)``.
"""
import re
from datetime import date, timedelta
from io import StringIO

import numpy as np
import pandas as pd

CRITIQUE = "CRITIQUE"
HAUTE = "HAUTE"
MOYENNE = "MOYENNE"
ORDRE_GRAVITE = {CRITIQUE: 0, HAUTE: 1, MOYENNE: 2}

COLONNES_DGFIP = [
    "JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "CompteNum",
    "CompteLib", "CompAuxNum", "CompAuxLib", "PieceRef", "PieceDate",
    "EcritureLib", "Debit", "Credit", "EcritureLet", "DateLet", "ValidDate",
    "Montantdevise", "Idevise",
]
COLONNES_INDISPENSABLES = ["CompteNum", "EcritureDate"]

# Au-delà, la liste détaillée d'une règle est tronquée (les compteurs restent exacts).
MAX_ANOMALIES_PAR_REGLE = 5000

# --------------------------------------------------------------------------
# Catalogue des règles : affiché dans l'interface et dans les rapports.
# --------------------------------------------------------------------------
REGLES = {
    "ECRITURE_DESEQUILIBREE": {
        "titre": "Écriture déséquilibrée",
        "gravite": CRITIQUE,
        "explication": "Le total des débits d'une écriture est différent du total de ses crédits.",
        "conseil": "Corriger la saisie : une écriture non équilibrée peut entraîner le rejet du FEC.",
    },
    "COMPTE_ATTENTE": {
        "titre": "Compte d'attente non soldé",
        "gravite": CRITIQUE,
        "explication": "Un compte d'attente (471 à 475) présente un solde.",
        "conseil": "Reclasser les montants sur les comptes définitifs avant la clôture.",
    },
    "CAISSE_NEGATIVE": {
        "titre": "Caisse négative",
        "gravite": CRITIQUE,
        "explication": "Le solde cumulé d'un compte de caisse (53) devient créditeur : on ne peut pas sortir plus d'espèces qu'il n'y en a.",
        "conseil": "Rechercher les recettes non saisies ou les dépenses mal imputées. Point souvent relevé en contrôle fiscal.",
    },
    "DATE_INVALIDE": {
        "titre": "Date d'écriture absente ou illisible",
        "gravite": HAUTE,
        "explication": "La date d'écriture est vide ou ne respecte pas le format AAAAMMJJ.",
        "conseil": "Régénérer le FEC depuis le logiciel comptable ou corriger la date.",
    },
    "HORS_EXERCICE": {
        "titre": "Écriture hors exercice",
        "gravite": HAUTE,
        "explication": "La date d'écriture est en dehors des dates de l'exercice audité.",
        "conseil": "Vérifier les dates d'exercice et le rattachement de l'écriture à la bonne période.",
    },
    "DOUBLON": {
        "titre": "Doublon suspect",
        "gravite": HAUTE,
        "explication": "Plusieurs écritures différentes portent la même date, le même compte, le même montant et le même libellé.",
        "conseil": "Vérifier qu'une même facture n'a pas été saisie ou payée deux fois.",
    },
    "LIBELLE_RISQUE": {
        "titre": "Charge à risque fiscal",
        "gravite": HAUTE,
        "explication": "Le libellé d'une charge évoque une amende, une pénalité ou une majoration.",
        "conseil": "Ces charges ne sont en général pas déductibles : prévoir leur réintégration fiscale.",
    },
    "ACHAT_SANS_TVA": {
        "titre": "Achat sans TVA déductible",
        "gravite": MOYENNE,
        "explication": "Une facture fournisseur comporte une charge mais aucune TVA déductible (4456).",
        "conseil": "Vérifier si l'achat est réellement exonéré ou si de la TVA récupérable a été oubliée.",
    },
    "SEQUENCE_DISCONTINUE": {
        "titre": "Numérotation discontinue",
        "gravite": MOYENNE,
        "explication": "La numérotation des écritures comporte des trous, alors qu'elle doit être continue et chronologique.",
        "conseil": "Vérifier qu'aucune écriture n'a été supprimée après validation.",
    },
    "PIECE_POSTERIEURE": {
        "titre": "Pièce postérieure à l'écriture",
        "gravite": MOYENNE,
        "explication": "La date de la pièce justificative est postérieure à la date de comptabilisation.",
        "conseil": "Vérifier la date de la pièce : une écriture ne peut pas précéder son justificatif.",
    },
    "JOUR_NON_OUVRE": {
        "titre": "Opération un dimanche ou un jour férié",
        "gravite": MOYENNE,
        "explication": "Une charge ou une immobilisation est datée d'un dimanche ou d'un jour férié.",
        "conseil": "Contrôler la pièce justificative ; peut signaler une erreur de date ou une dépense personnelle.",
    },
    "MONTANT_ROND": {
        "titre": "Montant rond suspect",
        "gravite": MOYENNE,
        "explication": "Charge d'au moins 1 000 € d'un montant rond (multiple de 100 €).",
        "conseil": "Un montant rond peut révéler une estimation sans facture : demander le justificatif.",
    },
    "LIBELLE_VAGUE": {
        "titre": "Libellé absent ou trop vague",
        "gravite": MOYENNE,
        "explication": "Le libellé ne permet pas de comprendre l'opération (vide, « divers », « régul »…).",
        "conseil": "Préciser le libellé : l'administration peut exiger qu'il soit explicite.",
    },
    "FOURNISSEUR_DEBITEUR": {
        "titre": "Fournisseur débiteur",
        "gravite": MOYENNE,
        "explication": "Un compte fournisseur présente un solde débiteur (avance, avoir non imputé ou double paiement).",
        "conseil": "Lettrer le compte et rechercher l'avoir ou le paiement en double.",
    },
    "CLIENT_CREDITEUR": {
        "titre": "Client créditeur",
        "gravite": MOYENNE,
        "explication": "Un compte client présente un solde créditeur (acompte, avoir ou encaissement en double).",
        "conseil": "Lettrer le compte et vérifier les encaissements.",
    },
}


def catalogue_regles():
    return [{"code": code, **info} for code, info in REGLES.items()]


class FECInvalide(Exception):
    """Le fichier ne peut pas être analysé ; le message est destiné à l'utilisateur."""


# --------------------------------------------------------------------------
# Lecture du fichier
# --------------------------------------------------------------------------

def _decoder(contenu):
    if contenu.startswith(b"\xef\xbb\xbf"):
        return contenu[3:].decode("utf-8", errors="replace"), "utf-8"
    try:
        return contenu.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return contenu.decode("cp1252", errors="replace"), "windows-1252"


def _detecter_separateur(texte):
    entete = next((l for l in texte.splitlines() if l.strip()), "")
    candidats = {"\t": "tabulation", "|": "barre verticale", ";": "point-virgule", ",": "virgule"}
    comptes = {sep: entete.count(sep) for sep in candidats}
    sep = max(comptes, key=comptes.get)
    if comptes[sep] < 3:
        raise FECInvalide(
            "Séparateur de colonnes introuvable : le FEC doit être un fichier texte "
            "dont les colonnes sont séparées par une tabulation ou une barre verticale."
        )
    return sep, candidats[sep]


def convertir_montants(serie):
    """Convertit des montants texte (« 1 234,56 », « 1.234,56 », « 1234.56 ») en float."""
    s = serie.fillna("").astype(str).str.replace(r"[\s  ']", "", regex=True)
    a_virgule = s.str.contains(",", regex=False)
    a_point = s.str.contains(".", regex=False)
    les_deux = a_virgule & a_point
    virgule_decimale = les_deux & (s.str.rfind(",") > s.str.rfind("."))
    s = s.where(~virgule_decimale, s.str.replace(".", "", regex=False))
    s = s.where(~(les_deux & ~virgule_decimale), s.str.replace(",", "", regex=False))
    s = s.str.replace(",", ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def convertir_dates(serie):
    """Format officiel AAAAMMJJ, puis tolérance pour JJ/MM/AAAA et AAAA-MM-JJ."""
    brut = serie.fillna("").astype(str).str.strip().str[:10]
    dates = pd.to_datetime(brut, format="%Y%m%d", errors="coerce")
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        manquantes = dates.isna() & (brut != "")
        if not manquantes.any():
            break
        dates = dates.where(~manquantes, pd.to_datetime(brut, format=fmt, errors="coerce"))
    return dates


def charger_fec(contenu):
    """Lit le FEC et renvoie (DataFrame normalisé, informations de lecture)."""
    if hasattr(contenu, "read"):
        contenu = contenu.read()
    if not contenu or not contenu.strip():
        raise FECInvalide("Le fichier est vide.")

    texte, encodage = _decoder(contenu)
    sep, nom_sep = _detecter_separateur(texte)
    lignes_texte = sum(1 for l in texte.splitlines() if l.strip()) - 1

    try:
        df = pd.read_csv(
            StringIO(texte), sep=sep, dtype=str, keep_default_na=False,
            on_bad_lines="skip", engine="python", quoting=3,
        )
    except Exception as exc:  # fichier binaire, structure incohérente…
        raise FECInvalide("Le fichier n'a pas pu être lu comme un FEC.") from exc

    # Noms de colonnes : sans guillemets ni espaces, casse officielle.
    officiels = {c.lower(): c for c in COLONNES_DGFIP + ["Montant", "Sens"]}
    df.columns = [officiels.get(c.strip().strip('"').lower(), c.strip().strip('"')) for c in df.columns]
    for col in df.columns:
        df[col] = df[col].astype(str).str.strip().str.strip('"').str.strip()

    # Variante autorisée : colonnes Montant + Sens au lieu de Debit / Credit.
    if "Debit" not in df.columns and {"Montant", "Sens"} <= set(df.columns):
        montant = convertir_montants(df["Montant"])
        sens = df["Sens"].str.upper().str[:1]
        debit_sens = sens.isin(["D", "+"]) | (df["Sens"] == "1")
        df["Debit"] = np.where(debit_sens, montant, 0.0).astype(str)
        df["Credit"] = np.where(~debit_sens, montant, 0.0).astype(str)

    manquantes = [c for c in COLONNES_DGFIP if c not in df.columns]
    if [c for c in COLONNES_INDISPENSABLES if c not in df.columns] or "Debit" not in df.columns:
        raise FECInvalide(
            "Colonnes indispensables absentes : "
            + ", ".join(c for c in COLONNES_INDISPENSABLES + ["Debit", "Credit"] if c not in df.columns)
            + ". Vérifiez qu'il s'agit bien d'un FEC exporté depuis le logiciel comptable."
        )
    for col in COLONNES_DGFIP:
        if col not in df.columns:
            df[col] = ""

    montants_invalides = 0
    for col in ("Debit", "Credit"):
        valeurs = convertir_montants(df[col])
        montants_invalides += int((valeurs.isna() & (df[col] != "")).sum())
        df[col] = valeurs.fillna(0.0).round(2)

    df["_date"] = convertir_dates(df["EcritureDate"])
    df["_date_piece"] = convertir_dates(df["PieceDate"])
    df["CompteNum"] = df["CompteNum"].str.replace(" ", "", regex=False)
    df["_ligne"] = np.arange(len(df)) + 2  # numéro de ligne dans le fichier (en-tête = 1)

    infos = {
        "encodage": encodage,
        "separateur": nom_sep,
        "nb_lignes": len(df),
        "nb_lignes_ignorees": max(lignes_texte - len(df), 0),
        "colonnes_manquantes": manquantes,
        "structure_valide": not manquantes,
        "montants_invalides": montants_invalides,
        "dates_invalides": int(df["_date"].isna().sum()),
    }
    return df, infos


# --------------------------------------------------------------------------
# Exercice comptable
# --------------------------------------------------------------------------

NOM_FICHIER_DGFIP = re.compile(r"(\d{9})FEC(\d{8})", re.IGNORECASE)


def infos_nom_fichier(nom_fichier):
    """Le nom officiel d'un FEC est <SIREN>FEC<AAAAMMJJ de clôture>."""
    m = NOM_FICHIER_DGFIP.search(nom_fichier or "")
    if not m:
        return None, None
    try:
        cloture = pd.to_datetime(m.group(2), format="%Y%m%d").date()
    except ValueError:
        cloture = None
    return m.group(1), cloture


def determiner_exercice(df, nom_fichier=None, date_debut=None, date_fin=None):
    _, cloture_fichier = infos_nom_fichier(nom_fichier)
    source = "saisi"
    if date_fin is None and cloture_fichier is not None:
        date_fin, source = cloture_fichier, "nom du fichier"
    if date_fin is None:
        dates = df["_date"].dropna()
        if dates.empty:
            return None, None, None
        # Fenêtre de 12 mois qui contient le plus d'écritures : une écriture
        # isolée mal datée ne décale pas l'exercice.
        par_mois = dates.dt.to_period("M").value_counts().sort_index()
        meilleur, meilleur_total = None, -1
        for fin_candidate in par_mois.index:
            total = par_mois[(par_mois.index > fin_candidate - 12) & (par_mois.index <= fin_candidate)].sum()
            if total > meilleur_total:
                meilleur, meilleur_total = fin_candidate, total
        date_fin = meilleur.to_timestamp(how="end").date()
        source = "déduit des écritures"
    if date_debut is None:
        date_debut = (pd.Timestamp(date_fin) - pd.DateOffset(years=1) + pd.Timedelta(days=1)).date()
    if date_debut > date_fin:
        raise FECInvalide("La date de début d'exercice est postérieure à la date de fin.")
    return date_debut, date_fin, source


# --------------------------------------------------------------------------
# Outils pour les règles
# --------------------------------------------------------------------------

def _paques(annee):
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = ((h + l - 7 * m + 114) % 31) + 1
    return date(annee, mois, jour)


def jours_feries(annee):
    paques = _paques(annee)
    fixes = [(1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)]
    return {date(annee, m, j) for m, j in fixes} | {
        paques + timedelta(days=1),   # lundi de Pâques
        paques + timedelta(days=39),  # Ascension
        paques + timedelta(days=50),  # lundi de Pentecôte
    }


def classer_journaux(df):
    """Repère les journaux d'à-nouveaux, de trésorerie et d'opérations diverses
    d'après leur code, leur libellé et leur contenu (les codes varient selon les logiciels)."""
    an, tresorerie, od = set(), set(), set()
    for code, lignes in df.groupby("JournalCode", sort=False):
        libelle = " ".join(lignes["JournalLib"].head(3)).upper()
        code_u = str(code).upper()
        if code_u in {"AN", "RAN", "ANO", "ANX", "AN0"} or "NOUVEAU" in libelle:
            an.add(code)
        elif code_u in {"OD", "ODS", "OP"} or "DIVERS" in libelle:
            od.add(code)
        if lignes["CompteNum"].str.match(r"5[13]").mean() >= 0.3:
            tresorerie.add(code)
    return an, tresorerie, od


def _cle_ecriture(df):
    return df["JournalCode"] + "|" + df["EcritureNum"]


class Collecteur:
    """Accumule les anomalies et les statistiques (exactes, même si la liste est tronquée)."""

    def __init__(self):
        self.anomalies = []
        self.compteurs = {}
        self.lignes_a_risque = {}  # n° de ligne -> montant, pour ne compter chaque ligne qu'une fois
        self.montant_agrege = 0.0
        self.tronque = False
        self.listees = {}  # règle -> nombre d'anomalies conservées dans la liste

    def lignes(self, code, lignes, detail=None):
        if lignes.empty:
            return
        self.compteurs[code] = self.compteurs.get(code, 0) + len(lignes)
        montants = np.maximum(lignes["Debit"].to_numpy(), lignes["Credit"].to_numpy())
        for ligne, montant in zip(lignes["_ligne"].to_numpy(), montants):
            self.lignes_a_risque[int(ligne)] = float(montant)
        reste = max(MAX_ANOMALIES_PAR_REGLE - self.listees.get(code, 0), 0)
        if len(lignes) > reste:
            self.tronque = True
        details = detail if isinstance(detail, pd.Series) else None
        self.listees[code] = self.listees.get(code, 0) + min(len(lignes), reste)
        for idx, ligne in lignes.head(reste).iterrows():
            texte = details.get(idx, "") if details is not None else (detail or "")
            self.anomalies.append(self._depuis_ligne(code, ligne, texte))

    def agrege(self, code, montant, **champs):
        self.compteurs[code] = self.compteurs.get(code, 0) + 1
        self.montant_agrege += abs(float(montant))
        if self.listees.get(code, 0) >= MAX_ANOMALIES_PAR_REGLE:
            self.tronque = True
            return
        self.listees[code] = self.listees.get(code, 0) + 1
        base = {
            "regle": code, "gravite": REGLES[code]["gravite"], "titre": REGLES[code]["titre"],
            "detail": "", "date": "", "journal": "", "ecriture_num": "", "piece": "",
            "compte": "", "compte_lib": "", "libelle": "", "debit": 0.0, "credit": 0.0,
            "montant": round(abs(float(montant)), 2), "ligne": None,
        }
        base.update(champs)
        self.anomalies.append(base)

    @staticmethod
    def _depuis_ligne(code, ligne, detail):
        date_ecr = ligne["_date"]
        return {
            "regle": code,
            "gravite": REGLES[code]["gravite"],
            "titre": REGLES[code]["titre"],
            "detail": detail,
            "date": date_ecr.strftime("%Y-%m-%d") if pd.notna(date_ecr) else "",
            "journal": ligne["JournalCode"],
            "ecriture_num": ligne["EcritureNum"],
            "piece": ligne["PieceRef"],
            "compte": ligne["CompteNum"],
            "compte_lib": ligne["CompAuxLib"] or ligne["CompteLib"],
            "libelle": ligne["EcritureLib"],
            "debit": float(ligne["Debit"]),
            "credit": float(ligne["Credit"]),
            "montant": float(max(ligne["Debit"], ligne["Credit"])),
            "ligne": int(ligne["_ligne"]),
        }

    @property
    def montant_risque(self):
        return round(sum(self.lignes_a_risque.values()) + self.montant_agrege, 2)


def _euros(valeur):
    return f"{valeur:,.2f} €".replace(",", " ").replace(".", ",")


# --------------------------------------------------------------------------
# Règles
# --------------------------------------------------------------------------

def regle_ecritures_desequilibrees(df, c, ctx):
    if not (df["EcritureNum"] != "").any():
        return
    cle = _cle_ecriture(df)
    totaux = df.groupby(cle)[["Debit", "Credit"]].transform("sum")
    ecart = (totaux["Debit"] - totaux["Credit"]).round(2)
    masque = (ecart.abs() > 0.01) & (df["EcritureNum"] != "")
    detail = ecart[masque].map(lambda e: f"Écart débit − crédit de l'écriture : {_euros(e)}")
    c.lignes("ECRITURE_DESEQUILIBREE", df[masque], detail)


def regle_comptes_attente(df, c, ctx):
    attente = df[df["CompteNum"].str.match(r"47[1-5]")]
    for compte, lignes in attente.groupby("CompteNum"):
        solde = round(lignes["Debit"].sum() - lignes["Credit"].sum(), 2)
        if abs(solde) > 0.01:
            c.lignes("COMPTE_ATTENTE", lignes, f"Solde du compte {compte} : {_euros(solde)}")


def regle_caisse_negative(df, c, ctx):
    caisse = df[df["CompteNum"].str.startswith("53")]
    for compte, lignes in caisse.groupby("CompteNum"):
        lignes = lignes.sort_values(["_date", "_ligne"])
        solde = (lignes["Debit"] - lignes["Credit"]).cumsum().round(2)
        negatif = solde < -0.01
        # On signale l'opération qui fait passer la caisse dans le négatif (début de chaque période).
        bascule = negatif & ~negatif.shift(1, fill_value=False)
        details = {}
        dates = lignes["_date"]
        for idx in lignes.index[bascule]:
            suite = negatif.loc[idx:]
            fin_periode = suite[~suite].index
            jusqu = (
                f", redevient positive le {dates.loc[fin_periode[0]]:%d/%m/%Y}"
                if len(fin_periode) and pd.notna(dates.loc[fin_periode[0]])
                else ", reste négative jusqu'à la fin du fichier"
            )
            details[idx] = f"Solde après l'opération : {_euros(solde.loc[idx])}{jusqu}"
        c.lignes("CAISSE_NEGATIVE", lignes[bascule], pd.Series(details, dtype=object))


def regle_dates(df, c, ctx):
    c.lignes("DATE_INVALIDE", df[df["_date"].isna()], "Date lue : « {} »")
    if ctx["debut"] is None:
        return
    debut, fin = pd.Timestamp(ctx["debut"]), pd.Timestamp(ctx["fin"])
    hors = df[df["_date"].notna() & ((df["_date"] < debut) | (df["_date"] > fin)) & ~df["JournalCode"].isin(ctx["an"])]
    c.lignes(
        "HORS_EXERCICE", hors,
        f"Exercice du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}",
    )


def regle_doublons(df, c, ctx):
    cols = ["_date", "CompteNum", "Debit", "Credit", "EcritureLib"]
    d = df[
        ~df["JournalCode"].isin(ctx["an"] | ctx["tresorerie"])
        & ((df["Debit"] > 0) | (df["Credit"] > 0))
        & df["_date"].notna()
    ]
    if d.empty:
        return
    if (d["EcritureNum"] != "").any():
        nb_ecritures = d.assign(_ecr=_cle_ecriture(d)).groupby(cols, dropna=False)["_ecr"].transform("nunique")
        doublons = d[nb_ecritures > 1]
    else:
        doublons = d[d.duplicated(cols, keep=False)]
    if doublons.empty:
        return
    groupes = doublons.groupby(cols, dropna=False)["EcritureNum"].transform(lambda s: ", ".join(sorted(set(s))[:5]))
    c.lignes("DOUBLON", doublons, groupes.map(lambda n: f"Écritures concernées : {n}"))

    # Groupes d'écritures en double (ordre du fichier), utilisés pour proposer les corrections.
    if (doublons["EcritureNum"] != "").any():
        avec_cle = doublons.assign(_ecr=_cle_ecriture(doublons))
        ctx["doublons"] = sorted({
            tuple(g.sort_values("_ligne")["_ecr"].drop_duplicates())
            for _, g in avec_cle.groupby(cols, dropna=False)
        })


MOTS_RISQUE = re.compile(
    r"\b(AMENDES?|P[EÉ]NALIT[EÉ]S?|MAJORATIONS?|CONTRAVENTIONS?|PV|RADAR|INFRACTIONS?|ANTAI|FOURRI[EÈ]RE)\b"
)


def regle_libelles_risque(df, c, ctx):
    charges = df[df["CompteNum"].str.startswith("6")]
    trouves = charges["EcritureLib"].str.upper().str.extract(MOTS_RISQUE, expand=False)
    masque = trouves.notna()
    c.lignes("LIBELLE_RISQUE", charges[masque], trouves[masque].map(lambda m: f"Mot détecté : {m}"))


def regle_achats_sans_tva(df, c, ctx):
    if not (df["EcritureNum"] != "").any():
        return
    cle = _cle_ecriture(df)
    comptes = df.groupby(cle)["CompteNum"].agg(lambda s: tuple(s))
    def suspecte(liste):
        a_fournisseur = any(x.startswith("401") for x in liste)
        a_tva = any(x.startswith("4456") for x in liste)
        a_charge_taxable = any(re.match(r"6(0|1[0-57-9]|2[0-68-9])", x) for x in liste)
        return a_fournisseur and a_charge_taxable and not a_tva
    ecritures = set(comptes[comptes.map(suspecte)].index)
    if not ecritures:
        return
    masque = cle.isin(ecritures) & df["CompteNum"].str.match(r"6(0|1[0-57-9]|2[0-68-9])")
    c.lignes("ACHAT_SANS_TVA", df[masque & ~df["JournalCode"].isin(ctx["an"])])


def regle_sequence(df, c, ctx):
    numeros = pd.to_numeric(df["EcritureNum"], errors="coerce")
    if numeros.notna().mean() < 0.95:
        return  # numérotation alphanumérique : contrôle non applicable
    d = df.assign(_num=numeros).dropna(subset=["_num"])
    d = d[~d["JournalCode"].isin(ctx["an"])]
    if d.empty:
        return
    globale = d.groupby("_num")["JournalCode"].nunique().max() == 1
    groupes = [("", d)] if globale else list(d.groupby("JournalCode"))
    for journal, lignes in groupes:
        uniques = np.unique(lignes["_num"].astype(np.int64))
        for avant, apres in zip(uniques[:-1], uniques[1:]):
            if apres - avant > 1:
                ecart = apres - avant
                manquants = (
                    f"n° {avant + 1}" if ecart == 2
                    else f"n° {avant + 1} et {avant + 2}" if ecart == 3
                    else f"n° {avant + 1} à {apres - 1}"
                )
                c.agrege(
                    "SEQUENCE_DISCONTINUE", 0,
                    journal=journal,
                    detail=(f"Écriture {manquants} absente" if ecart == 2 else f"Écritures {manquants} absentes") + (f" du journal {journal}" if journal else ""),
                    ecriture_num=f"{avant} → {apres}",
                )


def regle_piece_posterieure(df, c, ctx):
    masque = df["_date_piece"].notna() & df["_date"].notna() & (df["_date_piece"] > df["_date"])
    lignes = df[masque & ~df["JournalCode"].isin(ctx["an"])]
    ecarts = (lignes["_date_piece"] - lignes["_date"]).dt.days
    c.lignes("PIECE_POSTERIEURE", lignes, ecarts.map(lambda j: f"Pièce datée {j} jour(s) après l'écriture"))


def regle_jours_non_ouvres(df, c, ctx):
    d = df[
        df["_date"].notna()
        & df["CompteNum"].str.match(r"[62]")
        & ~df["JournalCode"].isin(ctx["an"] | ctx["od"])
    ]
    if d.empty:
        return
    feries = set()
    for annee in d["_date"].dt.year.unique():
        feries |= jours_feries(int(annee))
    jours = d["_date"].dt.date
    dimanche = d["_date"].dt.dayofweek == 6
    ferie = jours.isin(feries)
    masque = dimanche | ferie
    detail = pd.Series(np.where(dimanche, "Dimanche", "Jour férié"), index=d.index)
    c.lignes("JOUR_NON_OUVRE", d[masque], detail[masque])


def regle_montants_ronds(df, c, ctx):
    masque = (
        df["CompteNum"].str.startswith("6")
        & (df["Debit"] >= 1000)
        & ((df["Debit"] * 100).round() % 10000 == 0)
        & ~df["JournalCode"].isin(ctx["an"] | ctx["od"])
    )
    c.lignes("MONTANT_ROND", df[masque])


LIBELLES_VAGUES = {
    "", "DIVERS", "DIV", "REGUL", "REGULARISATION", "RÉGULARISATION", "XXX", "?", "-",
    ".", "ECRITURE", "ÉCRITURE", "OPERATION", "OPÉRATION", "A VOIR", "À VOIR", "ATTENTE", "AUTRE",
}


def regle_libelles_vagues(df, c, ctx):
    libelle = df["EcritureLib"].str.upper().str.strip(" .-*")
    masque = (libelle.isin(LIBELLES_VAGUES) | (libelle.str.len() < 3)) & ~df["JournalCode"].isin(ctx["an"])
    c.lignes("LIBELLE_VAGUE", df[masque])


def _soldes_tiers(df, prefixe):
    tiers = df[df["CompteNum"].str.startswith(prefixe)]
    if tiers.empty:
        return pd.DataFrame()
    soldes = tiers.groupby(["CompteNum", "CompAuxNum"], dropna=False).agg(
        Debit=("Debit", "sum"), Credit=("Credit", "sum"),
        CompteLib=("CompteLib", "first"), CompAuxLib=("CompAuxLib", "first"),
    )
    soldes["Solde"] = (soldes["Debit"] - soldes["Credit"]).round(2)
    return soldes


def regle_tiers(df, c, ctx):
    for prefixe, code, sens in (("401", "FOURNISSEUR_DEBITEUR", 1), ("411", "CLIENT_CREDITEUR", -1)):
        soldes = _soldes_tiers(df, prefixe)
        if soldes.empty:
            continue
        for (compte, aux), ligne in soldes[soldes["Solde"] * sens > 1.0].iterrows():
            c.agrege(
                code, ligne["Solde"],
                compte=f"{compte} / {aux}" if aux else compte,
                compte_lib=ligne["CompAuxLib"] or ligne["CompteLib"],
                libelle=f"Solde {'débiteur' if sens > 0 else 'créditeur'} de {_euros(abs(ligne['Solde']))}",
                debit=round(float(ligne["Debit"]), 2),
                credit=round(float(ligne["Credit"]), 2),
            )


REGLES_ACTIVES = [
    regle_ecritures_desequilibrees,
    regle_comptes_attente,
    regle_caisse_negative,
    regle_dates,
    regle_doublons,
    regle_libelles_risque,
    regle_achats_sans_tva,
    regle_sequence,
    regle_piece_posterieure,
    regle_jours_non_ouvres,
    regle_montants_ronds,
    regle_libelles_vagues,
    regle_tiers,
]


# --------------------------------------------------------------------------
# Audit complet
# --------------------------------------------------------------------------

def _statut(structure_valide, equilibre, compteurs):
    critiques = sum(n for code, n in compteurs.items() if REGLES[code]["gravite"] == CRITIQUE)
    if not structure_valide or not equilibre or critiques:
        return "NON_CONFORME"
    return "AVERTISSEMENT" if compteurs else "CONFORME"


def executer_audit_complet(fichier, nom_fichier=None, date_debut=None, date_fin=None):
    from .corrections import proposer_corrections  # import local : corrections dépend de ce module

    nom_fichier = nom_fichier or getattr(fichier, "name", None)
    try:
        df, infos = charger_fec(fichier)
        debut, fin, source = determiner_exercice(df, nom_fichier, date_debut, date_fin)
    except FECInvalide as exc:
        return {"success": False, "error": str(exc)}

    if df.empty:
        return {"success": False, "error": "Le fichier ne contient aucune écriture."}

    an, tresorerie, od = classer_journaux(df)
    ctx = {"debut": debut, "fin": fin, "an": an, "tresorerie": tresorerie, "od": od}

    collecteur = Collecteur()
    for regle in REGLES_ACTIVES:
        regle(df, collecteur, ctx)

    # Le détail « date lue » de DATE_INVALIDE est complété ici (valeur brute du fichier).
    brut = dict(zip(df["_ligne"], df["EcritureDate"]))
    for a in collecteur.anomalies:
        if a["regle"] == "DATE_INVALIDE":
            a["detail"] = a["detail"].format(brut.get(a["ligne"], ""))

    collecteur.anomalies.sort(key=lambda a: (ORDRE_GRAVITE[a["gravite"]], a["regle"], a["date"], a["ligne"] or 0))

    total_debit = round(float(df["Debit"].sum()), 2)
    total_credit = round(float(df["Credit"].sum()), 2)
    equilibre = abs(total_debit - total_credit) < 0.05
    siren_fichier, _ = infos_nom_fichier(nom_fichier)

    par_gravite = {CRITIQUE: 0, HAUTE: 0, MOYENNE: 0}
    for code, n in collecteur.compteurs.items():
        par_gravite[REGLES[code]["gravite"]] += n

    return {
        "success": True,
        "statut": _statut(infos["structure_valide"], equilibre, collecteur.compteurs),
        "metadonnees": {
            **infos,
            "equilibre": equilibre,
            "total_debit": total_debit,
            "total_credit": total_credit,
            "exercice_debut": debut.isoformat() if debut else None,
            "exercice_fin": fin.isoformat() if fin else None,
            "exercice_source": source,
            "exercice_annee": fin.year if fin else None,
            "siren_fichier": siren_fichier,
            "journaux": sorted(df["JournalCode"].unique().tolist()),
            "anomalies_tronquees": collecteur.tronque,
        },
        "stats": {
            "total_anomalies": sum(collecteur.compteurs.values()),
            "montant_risque": collecteur.montant_risque,
            "par_gravite": par_gravite,
            "par_regle": dict(sorted(collecteur.compteurs.items(), key=lambda kv: (ORDRE_GRAVITE[REGLES[kv[0]]["gravite"]], -kv[1]))),
        },
        "anomalies": collecteur.anomalies,
        "corrections": proposer_corrections(df, ctx),
    }
