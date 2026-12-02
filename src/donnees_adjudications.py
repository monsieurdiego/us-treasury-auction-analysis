"""Collection and cleaning of US Treasury auction results.

Source: Fiscal Data API, "Treasury Securities Auctions Data" dataset
https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/

This module produces the `adjudications` (auctions) table used by `analyse.py`,
with exactly the columns agreed in `docs/organisation.md` (see
`COLONNES_CONVENUES`). Main functions:

    telecharger_ou_lire()   : downloads a JSON file, or reads it again if it already exists
    telecharger_brut()      : chains all the API pages, everything as text
    nettoyer()              : types, nominal notes and bonds, renaming, inconsistencies
    lignes_incoherentes()   : details of the rows deemed inconsistent (for inspection)
    charger_adjudications() : chains the two previous ones -> `adjudications` table

To fill `data/raw/` (only once, internet connection required):

    python src/donnees_adjudications.py            # downloads the missing pages
    python src/donnees_adjudications.py --forcer   # downloads everything again
"""

from __future__ import annotations

import json
import re
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import requests

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

URL_API = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
    "/v1/accounting/od/auctions_query"
)

# Repository root = parent folder of src/
RACINE = Path(__file__).resolve().parent.parent
DOSSIER_BRUT = RACINE / "data" / "raw"

# The API accepts up to 10,000 rows per page. 1,000 gives ~12 pages for
# ~11,000 auctions: reasonably sized files and few requests.
TAILLE_PAGE = 1000


# --------------------------------------------------------------------------
# Step 2: download or read a file again
# --------------------------------------------------------------------------

def telecharger_ou_lire(
    nom_fichier: str,
    params: dict | None = None,
    url: str = URL_API,
    dossier: Path | str = DOSSIER_BRUT,
    forcer: bool = False,
    pause: float = 0.2,
    tentatives: int = 3,
) -> dict:
    """Returns the API's JSON response, caching it in `dossier`.

    - If `dossier/nom_fichier` exists (and `forcer` is false), the file is
      read again: no network request.
    - Otherwise the API is queried, the response is saved as is, then
      returned.

    Parameters
    ----------
    nom_fichier : name of the cache file, for example "page_001.json".
    params      : request parameters (page size, page number, sort...).
    url         : API endpoint.
    dossier     : cache folder (created if it does not exist).
    forcer      : if true, downloads again even if the file exists.
    pause       : delay in seconds after a download, to be polite
                  to the API.
    tentatives  : number of attempts in case of a network or server error.
    """
    dossier = Path(dossier)
    chemin = dossier / nom_fichier

    if chemin.exists() and not forcer:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)

    dossier.mkdir(parents=True, exist_ok=True)

    derniere_erreur: Exception | None = None
    for essai in range(1, tentatives + 1):
        try:
            reponse = requests.get(url, params=params, timeout=60)
            reponse.raise_for_status()
            contenu = reponse.json()
            break
        except (requests.RequestException, ValueError) as erreur:
            derniere_erreur = erreur
            if essai < tentatives:
                time.sleep(2 * essai)  # increasing wait: 2 s, 4 s...
    else:
        raise RuntimeError(
            f"Failed to download {nom_fichier} after {tentatives} attempts"
        ) from derniere_erreur

    # The file is only written once the response is valid: no corrupted cache.
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(contenu, f, ensure_ascii=False)

    time.sleep(pause)
    return contenu


# --------------------------------------------------------------------------
# Step 3: chain all the pages
# --------------------------------------------------------------------------

def _params_page(numero: int, taille_page: int) -> dict:
    """Request parameters for page `numero` (numbering starts at 1).

    Sorting by date then by CUSIP keeps the page order stable from one
    download to the next, which is essential so that no row is lost or
    duplicated when moving from one page to the next.
    """
    return {
        "format": "json",
        "sort": "auction_date,cusip",
        "page[size]": taille_page,
        "page[number]": numero,
    }


def telecharger_brut(
    taille_page: int = TAILLE_PAGE,
    dossier: Path | str = DOSSIER_BRUT,
    forcer: bool = False,
) -> pd.DataFrame:
    """Downloads all the auctions and returns a raw table.

    The table is "raw": every column is text (dtype `str`), including
    numbers, dates and missing values, which the API returns as the
    string "null". Types are set in `nettoyer()`.

    Each page is saved in `dossier/page_XXX.json`. A second call reads
    these files again without using the network (unless `forcer=True`).
    """
    dossier = Path(dossier)

    # The first page tells us how many pages there are in total.
    premiere = telecharger_ou_lire(
        "page_001.json",
        params=_params_page(1, taille_page),
        dossier=dossier,
        forcer=forcer,
    )
    meta = premiere["meta"]
    nb_pages = int(meta["total-pages"])
    nb_total = int(meta["total-count"])

    # A cache written with another page size would mix up the pages.
    if len(premiere["data"]) != min(taille_page, nb_total):
        raise ValueError(
            f"{dossier / 'page_001.json'} does not contain {taille_page} rows: "
            "cache written with another page size. Rerun with forcer=True."
        )

    lignes = list(premiere["data"])
    for numero in range(2, nb_pages + 1):
        page = telecharger_ou_lire(
            f"page_{numero:03d}.json",
            params=_params_page(numero, taille_page),
            dossier=dossier,
            forcer=forcer,
        )
        lignes.extend(page["data"])

    # Safeguard: we must have exactly the number of rows announced by the API.
    if len(lignes) != nb_total:
        raise ValueError(
            f"{len(lignes)} rows received, but the API announces {nb_total}. "
            f"Delete {dossier} and rerun, or call with forcer=True."
        )

    # Everything as text: we do not let pandas guess the types. The API already
    # returns strings; if a real JSON null ever appears, it is turned into
    # "null" so that nettoyer() has only one case to handle.
    lignes_texte = [
        {cle: "null" if valeur is None else str(valeur) for cle, valeur in ligne.items()}
        for ligne in lignes
    ]
    return pd.DataFrame(lignes_texte, dtype=str)


# --------------------------------------------------------------------------
# Steps 4 to 7: cleaning
# --------------------------------------------------------------------------

# The different ways the API (or an export) writes "no value".
VALEURS_NULLES = ["null", "", "None", "nan", "NaN", "N/A"]

# Columns never to convert to numbers (a CUSIP can be made only of digits).
COLONNES_TEXTE = {"cusip", "security_type", "security_term"}

# Step 5: only these types are kept. TIPS (inflation-indexed) and
# floating-rate securities are not comparable with nominal securities, whether
# the API flags them with a separate type or with a "Yes" indicator.
TYPES_CONSERVES = ("Note", "Bond")
INDICATEURS_NON_NOMINAUX = ("tips", "floating_rate", "inflation_index_security")

# Step 7: "normal" maturities of notes and bonds, in years.
# The original term (`original_security_term`) is used to compute the standard maturity:
# a reopening is attached to its original security. Atypical terms ("5-Year
# 2-Month") are matched to the closest standard maturity if the gap does not exceed
# 6 months; the final `terme` column contains this standard maturity.
TERMES_STANDARD = (2, 3, 4, 5, 7, 10, 20, 30)
TOLERANCE_TERME = 0.5

# Step 6: API column -> column of the `adjudications` table.
# All these API columns must exist (otherwise an explicit error is raised).
#
# 1) The columns agreed in docs/organisation.md: this is the delivered table.
RENOMMAGE_CONVENU = {
    "auction_date": "date",
    "original_security_term": "terme",        # original term for a reopening
    "reopening": "reouverture",
    "auction_format": "format",
    "high_yield": "taux_limite",
    "avg_med_yield": "taux_median",
    "total_accepted": "montant",
    "bid_to_cover_ratio": "couverture",
    "comp_accepted": "servi_comp",
    "primary_dealer_accepted": "servi_dealers",
    "direct_bidder_accepted": "servi_directs",
    "indirect_bidder_accepted": "servi_indirects",
}
COLONNES_CONVENUES = list(RENOMMAGE_CONVENU.values())

# 2) Working columns: needed by the step 7 rules or useful to inspect rows,
#    but outside the agreed format. They are only returned with
#    `nettoyer(..., avec_complements=True)`.
RENOMMAGE_COMPLEMENTAIRE = {
    "cusip": "cusip",
    "security_type": "type_titre",
    "security_term": "terme_residuel",
    "issue_date": "date_emission",
    "maturity_date": "date_echeance",
    "total_tendered": "montant_demande",
    "low_yield": "taux_bas",
    "offering_amt": "montant_offert",
    "int_rate": "taux_coupon",
}

# Above this share of rows dropped as inconsistent, a warning is issued:
# a rule is probably badly calibrated.
SEUIL_ALERTE_INCOHERENCES = 0.01


def _convertir_types(brut: pd.DataFrame) -> pd.DataFrame:
    """Step 4: "null" -> missing value, then dates, booleans and numbers.

    The type of each column is detected from its content, so as not to
    depend on the exact list of the API's ~120 columns:
      - name ending in "_date"      -> date (YYYY-MM-DD), if all values fit;
      - only "Yes" / "No"           -> boolean;
      - everything reads as a number -> number;
      - otherwise                   -> text.
    A column is only converted if ALL its non-missing values pass the
    conversion: a value is never lost silently.
    """
    df = brut.copy()
    df = df.mask(df.isin(VALEURS_NULLES))  # "null" -> missing value

    for nom in df.columns:
        serie = df[nom]
        if nom in COLONNES_TEXTE or "cusip" in nom or serie.notna().sum() == 0:
            continue
        nb_valeurs = serie.notna().sum()

        if nom.endswith("_date"):
            conv = pd.to_datetime(serie, format="%Y-%m-%d", errors="coerce")
            if conv.notna().sum() == nb_valeurs:
                df[nom] = conv
                continue
            # A name ending in "_date" does not guarantee a date (ref_cpi_on_dated_date is
            # an index): we try a number below before leaving it as text.

        if set(serie.dropna().unique()) <= {"Yes", "No"}:
            df[nom] = serie.map({"Yes": True, "No": False}).astype("boolean")
            continue

        conv = pd.to_numeric(serie, errors="coerce")
        if conv.notna().sum() == nb_valeurs:
            df[nom] = conv
        elif nom.endswith("_date"):
            warnings.warn(f"Column {nom}: neither a date nor a number, left as text.")
    return df


def _garder_nominaux(df: pd.DataFrame) -> pd.DataFrame:
    """Step 5: nominal notes and bonds only."""
    types = df["security_type"].str.strip()
    masque = types.isin(TYPES_CONSERVES)
    if not masque.any():
        raise ValueError(
            "No Note or Bond securities. Types present: "
            f"{types.value_counts().to_dict()}"
        )
    for nom in INDICATEURS_NON_NOMINAUX:
        # A missing or wrongly typed indicator filters nothing (see the summary).
        if nom in df.columns and str(df[nom].dtype) == "boolean":
            masque &= ~df[nom].fillna(False).astype(bool)
    return df[masque].copy()


def _ajouter_termes(df: pd.DataFrame) -> pd.DataFrame:
    """Step 7 (atypical terms): length in years, reference maturity, flag.

    - terme_annees   : exact length ("9-Year 10-Month" -> 9.83);
    - terme_ref      : closest standard maturity (2, 3, 5, 7, 10, 20, 30...)
                       if the gap is at most 6 months, otherwise a missing value;
    - terme_atypique : true if the exact length is not a standard maturity
                       (unusual original terms, or discontinued maturities such as 6 years).

    Computed on the `terme` column (original term).
    """
    texte = df["terme"].astype("string")
    annees = pd.to_numeric(
        texte.str.extract(r"(\d+)\s*-?\s*Year", flags=re.IGNORECASE, expand=False),
        errors="coerce",
    )
    mois = pd.to_numeric(
        texte.str.extract(r"(\d+)\s*-?\s*Month", flags=re.IGNORECASE, expand=False),
        errors="coerce",
    )
    exact = (annees.fillna(0) + mois.fillna(0) / 12).where(annees.notna() | mois.notna())
    exact = exact.to_numpy(dtype=float, na_value=np.nan)

    standard = np.array(TERMES_STANDARD, dtype=float)
    ecarts = np.abs(np.nan_to_num(exact, nan=1e9)[:, None] - standard[None, :])
    proche = standard[ecarts.argmin(axis=1)]
    dans_tolerance = ecarts.min(axis=1) <= TOLERANCE_TERME

    df = df.copy()
    df["terme_annees"] = exact
    df["terme_ref"] = pd.array(np.where(dans_tolerance, proche, np.nan), dtype="Int64")
    df["terme_atypique"] = ~np.isin(exact, standard)
    return df


def lignes_incoherentes(df: pd.DataFrame) -> pd.DataFrame:
    """Step 7 (inconsistent rows): one boolean column per rule.

    Takes the table from `nettoyer(..., avec_complements=True)` (the rules use
    working columns). A missing value never triggers a rule.

      - bid-to-cover and accepted amount must be strictly positive;
      - the accepted amount cannot exceed the tendered amount (1% margin);
      - high yield >= median yield >= low yield;
      - issue on the auction day or later; maturity after issue.
    """
    r = pd.DataFrame(index=df.index)
    r["couverture_non_positive"] = df["couverture"] <= 0
    r["montant_servi_non_positif"] = df["montant"] <= 0
    r["servi_superieur_au_demande"] = df["montant"] > 1.01 * df["montant_demande"]
    r["taux_limite_sous_median"] = df["taux_limite"] < df["taux_median"] - 1e-6
    r["taux_median_sous_bas"] = df["taux_median"] < df["taux_bas"] - 1e-6
    r["emission_avant_adjudication"] = df["date_emission"] < df["date"]
    r["echeance_avant_emission"] = df["date_echeance"] <= df["date_emission"]
    return r.fillna(False).astype(bool)


def nettoyer(
    brut: pd.DataFrame,
    ecarter_incoherentes: bool = True,
    avec_complements: bool = False,
) -> pd.DataFrame:
    """Turns the raw table from `telecharger_brut()` into the `adjudications` table.

    Steps: 4 (types), 5 (nominal notes and bonds with a result), 6 (renaming and
    column selection), 7 (inconsistent rows, atypical terms). Each decision is
    explained in docs/journal_decisions.md.

    By default, the table has exactly the columns of `COLONNES_CONVENUES`
    (docs/organisation.md), sorted by date then CUSIP. The row count at each
    step is in `resultat.attrs["bilan"]`.

    - `ecarter_incoherentes=False` keeps the inconsistent rows and flags them with
      a boolean column `incoherente` (use `lignes_incoherentes()` for details).
    - `avec_complements=True` adds the working columns (`RENOMMAGE_COMPLEMENTAIRE`)
      and the step 7b columns (`terme_annees`, `terme_ref`, `terme_atypique`).
    """
    renommage = {**RENOMMAGE_CONVENU, **RENOMMAGE_COMPLEMENTAIRE}
    manquantes = [c for c in renommage if c not in brut.columns]
    if manquantes:
        raise KeyError(
            f"Columns missing from the raw table: {manquantes}. "
            f"Available columns: {sorted(brut.columns)}"
        )
    bilan = {"lignes_brutes": len(brut)}
    bilan["types_titres_bruts"] = brut["security_type"].value_counts().to_dict()

    df = _convertir_types(brut)                       # step 4
    nb_avant_exclusion = int(df["security_type"].str.strip().isin(TYPES_CONSERVES).sum())
    df = _garder_nominaux(df)                         # step 5
    bilan["retires_tips_ou_taux_variable"] = nb_avant_exclusion - len(df)

    # An auction announced but without a result (missing accepted amount) is not
    # an observation: it is dropped before any computation.
    sans_resultat = df["total_accepted"].isna()
    bilan["retires_sans_resultat"] = int(sans_resultat.sum())
    df = df[~sans_resultat]
    bilan["notes_et_bonds_nominaux"] = len(df)

    df = df[list(renommage)].rename(columns=renommage)  # step 6
    df["terme"] = df["terme"].str.strip()
    df["reouverture"] = df["reouverture"].astype(bool)

    sans_date = df["date"].isna()                     # no date: join impossible
    bilan["sans_date_adjudication"] = int(sans_date.sum())
    df = df[~sans_date]

    regles = lignes_incoherentes(df)                  # step 7
    ecartees = regles.any(axis=1)
    bilan["incoherentes_ecartees"] = int(ecartees.sum())
    bilan["incoherentes_par_regle"] = {k: int(v) for k, v in regles.sum().items() if v}
    if ecartees.mean() > SEUIL_ALERTE_INCOHERENCES:
        warnings.warn(
            f"{ecartees.sum()} rows dropped as inconsistent "
            f"({ecartees.mean():.1%}): check the rules in lignes_incoherentes()."
        )
    if ecarter_incoherentes:
        df = df[~ecartees]
    else:
        df = df.assign(incoherente=ecartees)

    df = _ajouter_termes(df)
    bilan["termes_atypiques_gardes"] = int(df["terme_atypique"].sum())
    bilan["sans_terme_ref"] = int(df["terme_ref"].isna().sum())
    df = df[df["terme_ref"].notna()].copy()
    df["terme"] = df["terme_ref"].astype(str) + "-Year"

    df = df.sort_values(["date", "cusip"]).reset_index(drop=True)
    if not avec_complements:
        colonnes = COLONNES_CONVENUES + (["incoherente"] if "incoherente" in df.columns else [])
        df = df[colonnes]
    bilan["lignes_finales"] = len(df)
    df.attrs["bilan"] = bilan
    return df


def charger_adjudications(forcer: bool = False) -> pd.DataFrame:
    """Entry point for the rest of the project: returns the `adjudications` table.

    Downloads (or reads again from data/raw/) all the pages, then cleans them.
    """
    return nettoyer(telecharger_brut(forcer=forcer))


def main(argv: list[str] | None = None) -> None:
    """Fills `data/raw/` with all the API pages (see the module header)."""
    import argparse

    parseur = argparse.ArgumentParser(description=main.__doc__)
    parseur.add_argument("--forcer", action="store_true",
                         help="download again even if the files exist")
    args = parseur.parse_args(argv)

    brut = telecharger_brut(forcer=args.forcer)
    fichiers = sorted(DOSSIER_BRUT.glob("page_*.json"))
    print(f"{len(fichiers)} files in {DOSSIER_BRUT}")
    print(f"{len(brut):,} auctions, {brut.shape[1]} columns")


if __name__ == "__main__":
    main()
