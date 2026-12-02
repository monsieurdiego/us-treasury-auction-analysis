# What US Treasury auctions reveal about demand for American debt

*[Version française](README.fr.md)*

Data science project in Python, ENSAE Paris (2nd year), 2026-2027.
Team: Allan Pariente, Benjamin Re, Diego Mallard.

Original repository: [allan-pariente/us-treasury-auction-analysis](https://github.com/allan-pariente/us-treasury-auction-analysis).

> The original report (`rapport.ipynb`) is in French; an English translation is available in [`rapport_en.ipynb`](rapport_en.ipynb). Code docstrings and comments are in English, while function and variable names stay in French (a glossary is given at the top of `rapport_en.ipynb`).

## The topic

The US government borrows by selling its debt securities at auction. For each auction, the Treasury announces an amount, investors submit bids (an amount and a yield), and the Treasury accepts the cheapest bids until the amount is reached. The Treasury has published the results of every auction since 1979.

We use these results to measure the quality of demand for US debt and what makes it vary.

## Research question

> What do Treasury auctions tell us about demand for US debt, and does this demand weaken when markets are under stress?

1. How can the quality of an auction be measured with public data only?
2. Who buys US debt, and how has this changed?
3. Do auctions go worse when markets are anxious (high VIX) or during recessions?

We measure the quality of an auction with three simple indicators:
- the **bid-to-cover ratio**: amount tendered / amount accepted. The higher it is, the stronger the demand;
- the **dispersion of bids**: high yield minus median yield, in basis points. Tight bids signal solid demand;
- the **share of indirect bidders**, which notably include foreign central banks.

## Key results

- **Dispersion is a good indicator of auction quality.** It moves opposite to the bid-to-cover ratio (Spearman rank correlation of −0.36 overall and −0.62 within a given year). The lowest accepted yield, by contrast, is unusable: it depends on a single isolated bid.
- **Buyers have changed dramatically.** Since 2008, the share of primary dealers has fallen from about 70% to 11%, while indirect bidders rose from 29% to 65%. The bid-to-cover ratio stayed stable even though the amounts sold were multiplied by more than 6 between 2007 and 2025.
- **Under stress, bids are slightly more dispersed but demand holds.** Median dispersion rises from 4.0 bp (low VIX) to 5.1 bp (high VIX), a small effect within a given year, while the bid-to-cover ratio barely moves: US debt keeps its safe-haven role. The latest dispersion peak (2022-2023) reflects uncertainty about Fed policy rather than a recession.

These are descriptive results: we estimate no causal effect.

## Data

| Source | Content | Access |
|---|---|---|
| [Fiscal Data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/) (US Treasury) | 11,154 auctions since 1979, 114 columns | API (JSON, paginated) |
| [CBOE](https://www.cboe.com/tradable_products/vix/vix_historical_data/) | Daily VIX index since 1990 | CSV |
| [NBER](https://www.nber.org/research/data/us-business-cycle-expansions-and-contractions) | US recession dates | Web scraping |

Everything is public and downloaded by the code: no file needs to be downloaded by hand. Raw API pages are cached in `data/raw/`, so the project can be rerun without downloading again.

What required cleaning: the API returns everything as text with `"null"` values, several security types are not comparable with each other (bills, TIPS, floating-rate notes), some columns only exist from 2000 or 2008 onwards, and a few early-1980s auctions have inconsistent yields. After cleaning, 2,356 nominal note and bond auctions remain. Our choices are documented in `docs/journal_decisions.md`.

## Reproduce our results

```bash
git clone https://github.com/monsieurdiego/us-treasury-auction-analysis.git
cd us-treasury-auction-analysis
python -m pip install -r requirements.txt
```

Then open `rapport_en.ipynb` (English) or `rapport.ipynb` (French original) and run all cells ("Run All").

## Repository structure

```
├── rapport.ipynb               # THE deliverable (French): runs end to end
├── rapport_en.ipynb            # English translation of the report
├── README.md                   # this file (English)
├── README.fr.md                # French version
├── requirements.txt
├── src/
│   ├── donnees_adjudications.py   # auction data: API collection and cleaning
│   ├── donnees_marche.py          # VIX and recessions
│   └── analyse.py                 # indicators and charts
├── notebooks/                  # working drafts, one per person
└── docs/
    ├── organisation.md         # who does what, schedule, Git rules
    └── journal_decisions.md    # our cleaning choices and their reasons
```
