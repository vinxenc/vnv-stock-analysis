# Phase 8 — Long-term selection: a growth list and a moat list

Status: **planned** (user, 2026-12-12). Nothing is built. Step 1 (data survey) and step 2 (open decisions) come first: every later step depends on them. Work through the checklist in order: one step = one PR.

## Why

Phases 1 to 7 answer a short-term question (buy for 20 sessions). The user wants two more horizons: medium term (3 to 6 months) and long term (1 to 3 years). Medium term is **set aside** (user, 2026-12-12: too complex for now; the draft had a 60-session horizon and 11 price-only conditions, to be picked up again later). This phase is the long term: which companies to hold for years, from their fundamentals, not from the price pattern.

## Decisions (user, 2026-12-12)

Two separate lists, each answering its own question. A symbol on both is the strongest.

**1. Growth list**

- a. Revenue and profit grow **more than 10% in each of the last 3 years**.
- b. **Cash is a large share of total assets** (threshold: step 2).
- c. **P/E or P/B is low against its own 5-year average**, P/E or P/B by sector (step 2).
- d. **Dividends paid in each of the last 3 years**, scored upward by kind (example from the user: stock 3 points, cash 5, both 10; the scale is settled in step 2).
- e. **Foreign investors are net buyers**, continuously (definition: step 2).

**2. Moat list**

- a. A **large state shareholder**.
- b. **Top 3 of its industry** by its main business.
- c. **Cash dividends in each of the last 3 years**.
- d. Revenue and profit grow **more than 5%**.
- e. Its business **fits the government's direction** (policy priorities).

## What the system has (2026-12-12)

- **Have**: daily OHLCV of 406 HOSE symbols from 2019-01-02 (`vn_stock_prices`); the symbol list `data/hose_symbols.csv` (code, names, listing date; no sector); VNDirect's `api-finfo v4/events` (`libs/prices/vndirect.py`), called by `scripts/vn_stock_dividend_history.py` for ex-rights dates, which knows the event type (cash or stock dividend, bonus, rights) but stores no amount.
- **Missing**: financial statements, shares outstanding, P/E and P/B, dividend amounts, foreign buy/sell and remaining room, shareholder structure (state ownership), ICB sector codes, audit opinions, warning/control status. No dependency fetches fundamentals (no `vnstock`).
- **Universe caveat**: the universe is the fixed CSV, so delisted symbols are absent by design (survivorship bias, worse at a multi-year horizon).

| Criterion | Data it needs | Have? |
|---|---|---|
| 1a, 2d growth | Annual revenue and profit attributable to the parent | No |
| 1b cash share | Balance sheet: cash, term deposits, total assets, debt | No |
| 1c valuation | EPS, book value, shares outstanding, point in time | Prices only |
| 1d, 2c dividends | Ex-date, kind, cash per share, stock ratio | Kind only |
| 1e foreign flow | Daily foreign buy/sell, remaining room | No |
| 2a state owner | Shareholder structure | No |
| 2b industry top 3 | ICB codes and revenue | No |
| 2e policy fit | None: a list the user keeps | — |

## Checklist

### 1. Data survey

The `researcher` agent surveys the sources and writes one table into this plan: per dataset, the source chosen, history length, whether it carries a **publication date**, whether it keeps **delisted** symbols, the licence and the rate limits. Candidates: the `vnstock` library (VCI and TCBS APIs), VNDirect's other `api-finfo` endpoints, SSI.

- [ ] Financial statements, quarterly and annual: revenue, profit attributable to the parent, operating cash flow, cash and short-term investments, total assets, equity, debt, shares outstanding, **with the publication date**, from 2019 at least.
- [ ] Dividends: does VNDirect's `events` already carry the cash per share and the stock ratio? Otherwise another source.
- [ ] Foreign trading: daily foreign buy and sell (volume, value) and remaining foreign room, from 2019.
- [ ] Shareholder structure: state ownership (SCIC, ministries), and whether its history exists or only a snapshot.
- [ ] ICB sector codes (level 3 and 4) for every symbol.
- [ ] Audit opinion (qualified or not) and warning/control status.
- [ ] Delisted symbols: does any source list HOSE symbols delisted since 2019, with their history?
- [ ] Licence and terms of each source chosen (personal, non-commercial use), and its rate limits.
- [ ] Done when: every dataset has a source, or is dropped with its criterion.

### 2. Open decisions (user)

Each one is settled and written into "Decisions" before any number is computed.

- [ ] **1a, 2d growth**: "each year" (every year-on-year change above the threshold) or a 3-year CAGR; profit = attributable to the parent, before or after one-off items; a guard against a low base (a bad year followed by a rebound).
- [ ] **1b cash share**: the threshold; cash alone, or cash plus term deposits; or **net cash** (cash minus debt) instead; banks, securities firms and insurers excluded (cash is their inventory) or measured otherwise.
- [ ] **1c valuation**: P/E or P/B per sector (suggested: P/B for banks, securities, real estate; P/E for the rest); "low" = below the 5-year median, or below the median minus a margin.
- [ ] **1d dividend score**: the scale (a stock dividend is dilution, not cash: suggested cash 5, stock 1, both 6), or score by the cash dividend yield; what counts as a missed year.
- [ ] **1e foreign flow**: "continuously" over which window (suggested: the 60-session net buy above 0 and at least 4 of the last 6 months net buying); a symbol at its foreign room limit passes (foreigners cannot buy it).
- [ ] **2a state owner**: the threshold (50%? 20%?).
- [ ] **2b industry top 3**: ranked by revenue within ICB level 3 or 4; how to treat conglomerates.
- [ ] **2e policy fit**: the sector list, kept by the user in `data/policy_sectors.csv` and reviewed yearly.
- [ ] **Exclusions** (any one removes a symbol; proposed): qualified audit opinion; operating cash flow negative two years running; shares outstanding growing more than 10% a year; warning or control status; turnover under 5 billion VND a day.
- [ ] **Buy condition** (when, not which; proposed): on a list, valuation under its 5-year average, **close above its MA200** (no falling knife); buy in 2 or 3 tranches; optionally the market above its MA200.
- [ ] **Sell condition** (proposed, no technical stop): off the list two reporting periods running, an exclusion hits, or valuation above the 5-year average plus one standard deviation.
- [ ] **Calendar**: lists refreshed after the audited annual reports (April) and the reviewed half-year reports (August); daily only the foreign flow and the buy condition.

### 3. Tables and sync jobs

- [ ] Migrations (names `vn_stock_<thing>`; fixed value sets as `CHECK` constraints, CLAUDE.md): `vn_stock_financials` (per symbol, period, statement line; `published_on`), `vn_stock_dividends` (ex-date, kind, cash per share, stock ratio), `vn_stock_foreign_flows` (date, symbol, buy and sell, room), `vn_stock_companies` (ICB codes, state ownership, as of a date).
- [ ] Sync jobs: financials after each reporting season, dividends with the existing events call, foreign flows daily; backfill from 2019.
- [ ] `data/policy_sectors.csv` (step 2's list).

### 4. Screening logic

- [ ] Pure functions over the stored rows, every criterion tested without a database: the two lists, the exclusions, the dividend score, the buy condition. **Point in time**: a statement counts from its publication date, never from its period end.

### 5. Report

- [ ] A report of both lists after each reporting season, and the symbols that meet the buy condition, on the Telegram channel like the daily report.

### 6. Evaluation

- [ ] Written down before any number: what "works" means. Eight years of data give about 6 to 7 yearly rebalances, too few for a t-statistic, so a historical backtest only checks the code (and is biased by the missing delisted symbols). The lists are a **watchlist** checked forward, as Phases 2 and 6 do.
