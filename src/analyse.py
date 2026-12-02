"""
Indicators, tables and charts.
Takes the 'adjudications' (auctions) and 'marche' (market) tables.

Chart labels are in French by default. Set `analyse.LANGUE = "en"` to get them in English.
"""
import matplotlib.pyplot as plt
import pandas as pd

LANGUE = "fr"
LIBELLES = {
    "fr": {"recession": "Récession (NBER)", "mediane": "Médiane annuelle", "annee": "Année",
           "maturite": "maturite", "parts": "% du montant compétitif servi",
           "acheteurs": ["Primary dealers", "Directs", "Indirects"]},
    "en": {"recession": "Recession (NBER)", "mediane": "Annual median", "annee": "Year",
           "maturite": "Maturity (years)", "parts": "% of competitive amount accepted",
           "acheteurs": ["Primary dealers", "Direct bidders", "Indirect bidders"]},
}


def ajouter_indicateurs(adj):
    """Adds dispersion (bp), bidder shares (%), maturity (years) and year."""
    adj = adj.copy()
    adj["dispersion_pb"] = (adj["taux_limite"] - adj["taux_median"]) * 100
    for t in ["dealers", "directs", "indirects"]:
        adj["part_" + t] = adj["servi_" + t] / adj["servi_comp"] * 100
    adj["maturite"] = adj["terme"].str.split("-").str[0].astype(int)  # "10-Year" -> 10
    adj["annee"] = adj["date"].dt.year
    return adj


def joindre_marche(adj, marche):
    """Adds the VIX, recession flag and stress level of the DAY BEFORE each auction
    (the same-day VIX already reacts to the auction result)."""
    return pd.merge_asof(adj.sort_values("date"), marche, left_on="date",
                         right_index=True, allow_exact_matches=False)


def ecart_a_l_annee(table, col):
    """Value minus the median of its year: removes long-term trends."""
    return table[col] - table.groupby("annee")[col].transform("median")


def correlation_rangs(x, y):
    """Spearman correlation = correlation of ranks (not very sensitive to extreme values)."""
    return x.rank().corr(y.rank())


def tableau_par_groupe(table, groupe, colonnes):
    """Count, mean, median and standard deviation of each column, by group."""
    return table.groupby(groupe, observed=True)[colonnes].agg(["count", "mean", "median", "std"]).round(2)


def tableau_disponibilite(table, colonnes):
    """% of auctions where each column is filled in, by decade."""
    return (table[colonnes].notna().groupby(table["annee"] // 10 * 10).mean() * 100).round()


def graphique_evolution(table, col, titre, unite, marche):
    """Median by year, recessions shaded in grey."""
    lib = LIBELLES[LANGUE]
    med = table.groupby("annee")[col].median().dropna()
    dates = pd.to_datetime(med.index.astype(str) + "-07-01")
    fig, ax = plt.subplots(figsize=(10, 4))
    m = marche[dates.min():dates.max()]
    ax.fill_between(m.index, 0, 1, where=m["recession"] == 1, transform=ax.get_xaxis_transform(),
                    color="grey", alpha=0.3, label=lib["recession"])
    ax.plot(dates, med, marker="o", markersize=3, label=lib["mediane"])
    ax.set(title=titre, xlabel=lib["annee"], ylabel=unite)
    ax.legend()
    plt.show()


def graphique_par_groupe(table, col, groupe, titre, unite, ordre=None):
    """Box plots of 'col' by 'groupe' (without the outliers)."""
    if ordre is None:
        ordre = sorted(table[groupe].dropna().unique())
    valeurs = [table.loc[table[groupe] == g, col].dropna() for g in ordre]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.boxplot(valeurs, showfliers=False)
    ax.set_xticks(range(1, len(ordre) + 1), ordre)
    ax.set(title=titre, xlabel=groupe, ylabel=unite)
    plt.show()


def graphique_parts(table, par, titre):
    """Average bidder shares, as stacked bars, by year or by maturity."""
    lib = LIBELLES[LANGUE]
    parts = table.groupby(par)[["part_dealers", "part_directs", "part_indirects"]].mean().dropna()
    ax = parts.plot(kind="bar", stacked=True, figsize=(10, 4))
    ax.set(title=titre, xlabel=lib.get(par, par), ylabel=lib["parts"], ylim=(0, 100))
    ax.legend(lib["acheteurs"], loc="upper left", bbox_to_anchor=(1, 1))
    plt.show()
