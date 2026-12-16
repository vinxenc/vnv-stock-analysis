# Phase 8 — Long-term selection: a growth list, a moat list and a bank list

Status: **planned** (user, 2026-12-12). Nothing is built. Step 1 (data survey) and step 2 (open decisions) come first: every later step depends on them. Work through the checklist in order: one step = one PR.

## Why

Phases 1 to 7 answer a short-term question (buy for 20 sessions). The user wants two more horizons: medium term (3 to 6 months) and long term (1 to 3 years). Medium term is **set aside** (user, 2026-12-12: too complex for now; the draft had a 60-session horizon and 11 price-only conditions, to be picked up again later). This phase is the long term: which companies to hold for years, from their fundamentals, not from the price pattern.

## Decisions (user, 2026-12-12)

Three separate lists, each answering its own question (user, 2026-12-13: the banks get a list of their own; the 2026-12-12 plan had two). A non-bank on both the growth and the moat list is the strongest. **Banks are screened only by the bank list**, never by the first two: their statements have no revenue line and no borrowings, and cash is their inventory.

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

**3. Bank list** (user, 2026-12-13)

- The criteria are settled in step 2 ("Bank list"); proposed there: growth of total operating income and of the profit to the parent, asset quality (NPL ratio), funding (CASA share), capital (equity over total assets), P/B against its own 5-year average, cash dividends.

**Data sources** (user, 2026-12-13 and 2026-12-14; from the surveys in steps 1.1 to 1.3)

- **Financial statements**: Vietcap IQ first, then VNDirect, then CafeF. A provider is used for a symbol only when the one before it fails: an error, no statement for the period, or a statement **missing a field the screens need** (PR #61 review, third pass); the next provider is then asked for the missing fields only. Provenance is kept **per field**: each stored statement line keeps the provider it came from and that provider's date, so one period may mix lines from two providers.
- **Bank NPL and CASA**: a sync of their own, apart from the statements: Vietcap IQ (its `NOTE` section) first, Simplize when it fails.
- **Dividends** (2026-12-14): Vietcap IQ first, then CafeF, then VNDirect (step 1.2).
- **Foreign trading** (2026-12-14): Vietcap IQ first, then VNDirect, then Simplize (step 1.3). Daily totals only: matched and put-through need not be told apart.
- **A weekly cron job**: each run works out which quarter's statements are due, then fetches only the symbols that miss **any** period from the start of the backfill up to that quarter; a symbol that has them all is skipped. So a period every provider failed on is retried on every later run, also once a newer quarter is due (PR #61 review). Details (PR #61 review, second pass):
  - **Which periods a symbol needs**: from the later of the backfill start and the company's first period, the earliest period **any of the three** providers has listed for it so far (a company founded in 2025 has no 2018 statements). That first period can only move earlier, never later: no list is trusted to prove a period predates the company (PR #61 review, fourth pass). Every period from it on that is still missing stays due on every weekly run (2018 Q1 failing while Q2 arrives keeps Q1 due). The periods between the backfill start and it are asked again by the monthly refresh (below), whose calls return each provider's whole period list anyway; one that turns up moves the first period earlier and becomes due. A symbol no provider has served yet is tried on every run.
  - **When a period is present**: every field the screens need is there. Non-banks: revenue, profit to the parent, operating cash flow, cash, short-term investments, total assets, equity, short- and long-term borrowings, charter capital (1a, 1b, 1c, 2d, the exclusions). Banks: total operating income, net interest income, profit to the parent, total assets, equity, gross loans, customer deposits, charter capital (NPL and CASA have their own table). A period missing one stays due, so CafeF's summary (no cash flow, no borrowings) is stored but Vietcap and VNDirect are tried again on later runs. A criterion whose field is still missing is **not evaluated** for that symbol: it never passes, and the report lists it.
  - **Audited annual, reviewed half-year**: see step 2, "The skip rule and the audited annual report".

## What the system has (2026-12-12)

- **Have**: daily OHLCV of 406 HOSE symbols from 2019-01-02 (`vn_stock_prices`); the symbol list `data/hose_symbols.csv` (code, names, listing date; no sector); VNDirect's `api-finfo v4/events` (`libs/prices/vndirect.py`), called by `scripts/vn_stock_dividend_history.py` for ex-rights dates, which knows the event type (cash or stock dividend, bonus, rights) but stores no amount.
- **Missing**: financial statements, shares outstanding, P/E and P/B, dividend amounts, foreign buy/sell and remaining room, fund holdings and ETF flows, shareholder structure (state ownership), ICB sector codes, audit opinions, warning/control status. No dependency fetches fundamentals (no `vnstock`).
- **Universe caveat**: the universe is the fixed CSV, so delisted symbols are absent by design (survivorship bias, worse at a multi-year horizon).

| Criterion | Data it needs | Have? |
|---|---|---|
| 1a, 2d growth | Annual revenue and profit attributable to the parent | No |
| 1b cash share | Balance sheet: cash, term deposits, total assets, debt | No |
| 1c valuation | EPS, book value, shares outstanding, point in time | Prices only |
| 1d, 2c dividends | Ex-date, kind, cash per share, stock ratio | Kind only |
| 1e foreign flow | Daily foreign buy/sell, remaining room | No |
| Not decided (step 2) | Fund holdings, ETF flows and rebalancing | No |
| 2a state owner | Shareholder structure | No |
| 2b industry top 3 | ICB codes and revenue | No |
| 2e policy fit | None: a list the user keeps | — |

## Checklist

### 1. Data survey

One dataset at a time (user, 2026-12-13): the `researcher` agent surveys it, the user reads the result, then the next one. Candidates: the `vnstock` library (VCI and TCBS APIs), VNDirect's other `api-finfo` endpoints, SSI, the fund managers' own reports.

Every dataset answers the same questions, written as one row of the table below: the source chosen (and the ones rejected, why), the fields it gives, the history length (2019 at least), whether it carries a **publication date** (point in time), whether it keeps **delisted** symbols, the licence and terms (personal, non-commercial use) and the rate limits. A dataset with no usable source is dropped with its criterion.

| Dataset | Source | Fields | History | Publication date | Delisted | Licence | Rate limit |
|---|---|---|---|---|---|---|---|
| 1.1 Financial statements (1st) | Vietcap IQ `iq-insight-service/v1/company/{SYM}/financial-statement` | Full BS, IS, CF, notes; named codes with a label endpoint | Quarters and years from 2018 | `publicDate`, `createDate`, `updateDate` from 2018 | Not tested | Unofficial, no published terms | Not measured |
| 1.1 Financial statements (2nd) | VNDirect `api-finfo v4/financial_statements` | Full statements, numeric `itemCode` with no labels | From 2005 nominally; before 2019-12 backfilled | `createdDate`, `modifiedDate`, real from 2019-12 | Not tested | Unofficial, no published terms | Not measured |
| 1.1 Financial statements (3rd) | CafeF `apiweb.cafef.vn/api/v1/BCTC/GetReportSummary` | Summary IS and BS only (no cash flow, no borrowings split), labelled codes | Quarters from about 2006, years from about 2005 | None (only an "audited" flag) | Not tested | Unofficial; robots allows all | Not measured |
| 1.2 Dividends (1st) | Vietcap IQ `iq-insight-service/v1/events?ticker={SYM}&eventCode=DIV,ISS` | Ex-date, record date, payout date, cash per share, ratio; stock dividends and bonus issues | From 2016 | `publicDate` | Not tested | Unofficial, no published terms | Not measured |
| 1.2 Dividends (2nd) | CafeF `du-lieu/Ajax/PageNew/LichSuKien.ashx?Symbol={SYM}` | Ex-date and a line of text to parse (kind, rate or ratio) | From about 2010 | None | Not tested | Unofficial; robots allows all | Not measured |
| 1.2 Dividends (3rd) | VNDirect `api-finfo v4/events` (already called) | Ex-date, payment date, cash per share, ratio; no record date | **From 2022 only** | `disclosureDate` | Not tested | Unofficial, no published terms | Not measured |
| 1.3 Foreign trading (1st) | Vietcap IQ `iq-insight-service/v1/company/{SYM}/price-history` | Buy, sell, net volume and value (total, matched, put-through); room, limit, owned share | From 2019-01-02 at least | End of day | Not tested | Unofficial, no published terms | Not measured |
| 1.3 Foreign trading (2nd) | VNDirect `api-finfo v4/foreigns` | Buy, sell, net volume and value (totals); room, total room | From 2018-08 | End of day | Not tested | Unofficial, no published terms | Not measured |
| 1.3 Foreign trading (3rd) | Simplize `api2.simplize.vn/api/historical/quote/prices/{SYM}` | Buy, sell, net volume and value (totals); room | Whole listing, it seems (FPT: 4,982 sessions; 2019 checked) | End of day | Not tested | Unofficial, no published terms | Not measured |
| 1.4 ETF flows | Vietcap IQ `.../company/{ETF}/price-history` (the 1.3 call, on the ETF's symbol) | `totalShares` per day = units outstanding; net flow = its change × the price | From 2019-01-02 (E1VFVN30), from listing for later ETFs (FUEVFVND: 2020-05-12) | End of day | Not tested | Unofficial, no published terms | Not measured |
| 1.4 Index constituents (ETF holdings) | Vietcap `trading.vietcap.com.vn/api/price/symbols/getByGroup?group=VN30`; SSI `iboard-query.ssi.com.vn/stock/group/VN30` | Today's symbols only, no weights | None: today only | None | — | Unofficial, no published terms | Not measured |
| 1.4 Open-ended funds | Fmarket `api.fmarket.vn/res/products/{id}` | Top 10 holdings (shares held, share of NAV), monthly; NAV per day | Holdings: the last month only, history from the first snapshot stored; NAV from 2017 (VESAF) | Holdings: `reportTime` (the month), posted (`updateAt`) about a week after the month end | Not tested | Unofficial, no published terms | Not measured |
| 1.5 Shareholder structure (1st) | Vietcap IQ `.../company/{SYM}/shareholder` | Per holder its code, name, type, shares, %; state holders by code | None: today only (a filter, no history needed) | `publicDate` per holder, the last governance report (2026-06-30) | Not tested | Unofficial, no published terms | Not measured |
| 1.5 Shareholder structure (2nd) | KBS `kbbuddywts.kbsec.com.vn/iis-server/investment/stockinfo/profile/{SYM}` | Ownership by holder type (state, strategic, other) and the top holders: name, shares, %; charter capital history | None: today only (charter capital from listing) | `D` per row, the report date (2025-12-31) | Not tested | Unofficial, no published terms | Not measured |
| 1.5 Shareholder structure (3rd) | CafeF `du-lieu/Ajax/PageNew/CoCauSoHuu.ashx?Symbol={SYM}` | Per holder its code, name, shares, %; state holders by code only | None: today only | `UpdatedDate` per holder | Not tested | Unofficial; robots allows all | Not measured |

#### 1.1 Financial statements

**At least 3 providers, so each one can fall back on the next; crawling a website is accepted** (user, 2026-12-13). A fallback without dates still gives the figures, but **a figure's date always comes from the same provider's row** (PR #61 review: another provider's date may be older than the revision this one serves): the provider's own date (Vietcap `publicDate`, VNDirect `modifiedDate`); with none (CafeF, VNDirect before 2019-12), the legal-deadline estimate for a period that closed before the first sync, the fetch date for any later one (step 2, "Publication date of a statement"). Each provider needs its own map to the common fields (its codes, the bank layout apart), and providers may differ on restated figures.

Compared 2026-12-13 (`researcher` for the leads and the wrappers' source code; the endpoints below replayed live with curl or read in the browser's network log, for FPT and VCB):

| Provider | Live-verified? | Access | What it gives | Dates | Verdict |
|---|---|---|---|---|---|
| **Vietcap IQ** | Yes (200, FPT and VCB) | `GET https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/{SYM}/financial-statement?section=BALANCE_SHEET` (also `INCOME_STATEMENT`, `CASH_FLOW`, `NOTE`), header `Referer: https://trading.vietcap.com.vn/`, gzip; labels at `.../financial-statement/metrics` | Full statements, `quarters` (35, from 2018 Q1) and `years` (8, from 2018). FPT: net sales `isa3`, profit to parent `isa22`, OCF `cfa18`, cash `bsa2`, short-term investments `bsa5`, total assets `bsa53`, owner's equity `bsa78`, short-term borrowings `bsa56`, long-term `bsa71`. Banks use their own codes (`isb*`, VCB's `isa3` is 0): a second map. Shares outstanding: not in the statements (charter capital / 10,000), but per day as `totalShares` in `price-history` (found in 1.4: FPT 613,554,396 on 2019-01-02, changing on each issue) | `publicDate` per row, real from 2018 (FPT 2018Q1: 2018-05-02). Annual 2025: `createDate` 2026-01-27, `publicDate` and `updateDate` 2026-03-20, so it too keeps only the audited version, dated from when it was stored | **1st** |
| **VNDirect** | Yes | See below | Full statements, numeric `itemCode` with no labels | Real from 2019-12 only | **2nd** |
| **CafeF** | Yes (200, FPT and VCB) | `GET https://apiweb.cafef.vn/api/v1/BCTC/GetReportSummary?symbol=FPT&pageIndex=1&pageSize=4&reportType=ALL&TypeTime=QUY` (`TypeTime=NAM` for years); also `api/v2/BCTC/FinancialIndicators` | Summary only: 14 IS lines (net revenue `KQKD_2`, profit to parent `KQKD_14`, EPS) and 20 BS lines (cash `CDKT_18`, short-term investments `CDKT_19`, total assets `CDKT_27`, liabilities split short/long, equity `CDKT_31`, charter capital `CDKT_32`). No cash flow, no borrowings apart from other debt. 83 quarters (from about 2006), 21 years | None; years carry "Đã kiểm toán" | **3rd**, figures only |
| Yahoo Finance | Partly | `query2.finance.yahoo.com/ws/fundamentals-timeseries/...FPT.VN` | Net income for 3 quarters, revenue empty | `asOfDate` only | Rejected: too thin |
| Vietstock | Blocked | `finance.vietstock.vn/data/CDKT_GetListReportData` | — | — | Rejected: answers "RequestUpgradeAccount_Permission" (paid account) |
| TCBS | Blocked | `apipubaws.tcbs.com.vn/tcanalysis/v1/finance/{SYM}/incomestatement` | — | — | Rejected: 403, Cloudflare challenge |
| FireAnt | Blocked | `restv2.fireant.vn/symbols/{SYM}/fundamental` | — | — | Rejected: 401, needs a bearer token; robots disallows `/api/` |
| SSI, KBS, MBS, DNSE | No endpoint | — | KBS's wrappers call Vietcap IQ; the others serve market data only | — | Rejected |
| Simplize, 24HMoney | Not found | Endpoints not found | — | — | Leads, not checked further |
| SSC disclosure portal (`congbothongtin.ssc.gov.vn`) | No | Host does not resolve (curl and browser, 2026-12-13); may need a Vietnamese network | Filed PDFs; two dates per filing (received, disclosed) | Would be the true publication date before 2018 | Open: find its current address |

VNDirect, surveyed first (`researcher`, the dates re-checked by a live call). Source: VNDirect `https://api-finfo.vndirect.com.vn/v4/financial_statements?q=code:FPT~reportType:QUARTER`, already the host of the `events` call, no auth. Each row: `code, itemCode, reportType, modelType, numericValue, fiscalDate, createdDate, modifiedDate`; VCB has 178 items a quarter, FPT 189. `v4/financial_models` and the guessed label endpoints (`financial_statement_items`, `financial_items`, `items`) return nothing.

- [x] Quarterly and annual: served (QUARTER, ANNUAL). Revenue, profit attributable to the parent, operating cash flow, cash, short-term investments, total assets, equity, debt and shares outstanding are in there, but **under numeric codes**.
- [ ] **The `itemCode` map** (open): match one FPT quarter's codes against its published statements, then one VCB quarter (bank layout); securities firms and insurers too if their `modelType` differs. Only a guess so far: FPT `11000` ≈ 2.25e13 in 2020Q3, total assets.
- [x] **Publication date**: `createdDate` is real from 2019-12 on (FPT 2024Q1: created 2024-04-23; 2020Q3: 2020-10-26). Every row of an earlier period was created on 2019-12-01 (backfill), so the date is not usable there.
- [x] **Overwrites, a look-ahead trap**: FPT's ANNUAL 2025 was created 2026-01-27 (the unaudited Q4 report) and modified 2026-03-20 (the audited one); the value is overwritten, the first one is not kept. So a row's value is known from its `modifiedDate`, not its `createdDate`; history keeps only the last value.
- [x] **Legal deadlines** (Circular 96/2020/TT-BTC, from an unofficial English translation; the official text refused the fetch, check the separate vs consolidated split in Vietnamese): quarterly 20 days after the quarter end (art. 14.3.c; 30 days for a parent company); half-year reviewed 45 days (art. 14.2.c; parent 60); annual audited 90 days (art. 10.1.c via art. 14.1). A proxy publication date for periods before 2019-12: the period end plus the deadline.
- [ ] `vnstock` VCI (fallback): named fields (`total_assets`, `cash_and_equivalents`, `short_term_investments`, `short_term_debt`, `long_term_debt`, `total_equity`, `share_capital`, `total_revenue`, `net_income`, `operating_cash_flow`), **no publication date**; from vnstock 3.2.0 docs, its endpoint and history depth not checked. Licence (vnstocks.com): Community edition for personal, study and research use, no redistribution; the data's own terms are the source's.
- [ ] Delisted symbols, rate limits: not tested (with 1.8).

**Banks** (user, 2026-12-13: survey the banks too). A bank's statements have their own layout: no revenue line and no borrowings, and cash is its inventory, so 1b does not apply to it. The lines a bank screen needs, matched on VCB 2026 Q3 (billion VND) across the three providers (VNDirect's codes found by matching the values against Vietcap's; all three live-verified; the NPL and CASA lines also checked on MBB and ACB, from 2018 Q1):

| Line | VCB 2026 Q3 | Vietcap IQ | VNDirect `itemCode` | CafeF (bank template) |
|---|---|---|---|---|
| Net interest income | 20,386 | `isb27` | `421900` | `KQKD_2` |
| Total operating income (the bank's "revenue") | 25,431 | `isb38` | `421701` | Sum of `KQKD_2` to `KQKD_8` |
| Provision for credit losses | 6,184 | `isb41` | `422900` | `KQKD_11` |
| Profit attributable to the parent | 9,033 | `isa22` | `23000` | `KQKD_14` |
| Total assets | 2,682,409 | `bsa53` | `12700` | `CDKT_29` |
| Loans to customers, gross | 1,816,093 | `bsb104` | `412100` | — (net only, `CDKT_23`) |
| Deposits from customers | 1,781,703 | `bsb113` | `413300` | `CDKT_33` |
| Owner's equity | 253,761 | `bsa78` | `14000` | `CDKT_38` |
| Charter capital (shares = / 10,000 VND) | 83,557 | `bsa80` | `14110` | — |
| Operating cash flow | −49,548 | `cfa18` | `32000` | — |
| Loans by grade, groups 3, 4, 5 (NPL) | 2,571; 1,657; 8,589 | `nob42`, `nob43`, `nob44` (section `NOTE`) | Not found | — |
| Current (demand) deposits (CASA) | 566,126 | `nob66` (section `NOTE`) | Not found | — |

- [x] Vietcap IQ is the only one of the three with the notes (NPL by grade, CASA, deposits by term, interest income by source), from 2018 Q1. VNDirect and CafeF give the statements only.
- [x] **More NPL and CASA sources** (user, 2026-12-13; checked live the same day):
  - **Simplize**, a fallback for both, but short: `GET https://api2.simplize.vn/api/company/fi/ratio/{SYM}?period=Q&size=12`, header `Referer: https://simplize.vn/`, no login. `industryGroup` "BANK"; per quarter `op41` = NPL ratio (VCB 2026 Q3: 0.7058%, equal to groups 3 to 5 over gross loans from Vietcap) and `op40` = CASA share (31.77%, equal to `nob66` / `nob65`), next to NIM, CIR, ROE and the raw statement lines (`bs*`, `is*`). **Only the last 12 quarters** without login (`size` above 12, `period=Y` or a `page` answer 401 or repeat page 1); no publication date (`periodDate` only). Enough for a running check from today, not for history.
  - VNDirect `v4/ratios`: price and market ratios only (72 codes for VCB), no NPL or CASA; its statements have no notes.
  - CafeF `FinancialIndicators`: EPS, BVPS, P/E, P/B, ROE, ROA only (and zeros for VCB's 2025).
  - 24HMoney: its financial-report page fetched no statement data.
  - WiChart now redirects to WiData (widata.vn), which offers an MCP connection; not checked (likely paid).
  - Not reachable without an account: Vietstock (paid, checked); FiinTrade (a paid product, not checked). The banks' own quarterly reports (PDF notes) carry both, a last-resort source per bank.
- [ ] Securities firms and insurers: a third and fourth layout; not surveyed. (VCB's own rows carry `modelType` 101, 102 and 103, so that field does not mark a bank.)

#### 1.2 Dividends

**Vietcap IQ first, then CafeF, then VNDirect** (user, 2026-12-14). Each endpoint replayed live with curl on 2026-12-14 for FPT and VCB; Vietcap's found in the browser's network log (company page, "Tin Tức & Sự Kiện", "Trả cổ tức - Phát hành thêm").

- [x] **Vietcap IQ**: `GET https://iq.vietcap.com.vn/api/iq-insight-service/v1/events?ticker=FPT&fromDate=20160101&toDate=20261214&eventCode=DIV,ISS&page=0&size=100`, headers `Referer: https://trading.vietcap.com.vn/` and a browser `User-Agent` (without it the body did not parse as JSON). A `DIV` row (cash) carries `publicDate`, `exrightDate`, `recordDate`, `payoutDate`, `valuePerShare` (VND) and `exerciseRatio` (of the 10,000 VND par). An `ISS` row is a stock dividend, a bonus issue, an ESOP or a private placement, told apart by its title (`eventTitleEn`) only, with `exerciseRatio`. FPT: 50 events from 2016; VCB: 21.
- [x] **CafeF**: `GET https://cafef.vn/du-lieu/Ajax/PageNew/LichSuKien.ashx?Symbol=FPT`, no auth. Per event the ex-date (`Time`) and lines of text to parse: "Cổ tức bằng Tiền, tỷ lệ 10%" (cash per share = rate × 10,000 VND), "Cổ tức bằng Cổ phiếu, tỷ lệ 20:3", "Thưởng bằng Cổ phiếu, tỷ lệ 10:1", "Phát hành cho CBCNV …". No publication, record or payment date. FPT and VCB from about 2010.
- [x] **VNDirect** `v4/events?q=code:FPT~locale:VN` (already called): types `DIVIDEND` (cash), `STOCKDIV`, `KINDDIV` (bonus) and `schedDiv` (planned, no dates); `disclosureDate`, `effectiveDate` (the ex-date), `actualDate` (payment), `dividend` (VND per share), `ratio`. No record date. **History from 2022 only**: FPT's 2019 to 2021 dividends are missing.
- [x] Cross-check, FPT interim 1/2026: ex-date 2026-11-27, 1,000 VND per share on all three.
- [ ] Publication dates differ between providers: FPT interim 1/2025 was public on 2025-11-19 at Vietcap, 2025-11-14 at VNDirect. Which one a point-in-time check uses is settled in step 2.
- [ ] Delisted symbols, rate limits: not tested (with 1.8).

#### 1.3 Foreign trading

**Vietcap IQ first, then VNDirect, then Simplize; daily totals only, matched and put-through not split** (user, 2026-12-14). Replayed live on 2026-12-14 for FPT and VCB. The check: FPT on 2026-12-11, at Vietcap a buy of 3,796,812 shares for 181,546 million VND (matched 157,631, put-through 23,916) and a sell of 1,518,807 for 72,616 million.

- [x] **Vietcap IQ**: `GET https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/FPT/price-history?fromDate=20190101&toDate=20261214&page=0&size=1000` (1,000 rows a page at most), headers as in 1.2; found under "Thống Kê", "Nước ngoài". Per day `foreign{Buy,Sell,Net}{Volume,Value}{Total,Matched,Deal}`, `foreignCurrentRoom`, `foreignTotalRoom`, `foreignOwnedPercentage`, `foreignRoomPercentage` (the limit), next to OHLCV. From 2019-01-02 at least (earlier not tried).
- [x] **VNDirect**: `GET https://api-finfo.vndirect.com.vn/v4/foreigns?q=code:FPT~tradingDate:gte:2019-01-01&size=…`, no auth: `buyVol`, `sellVol`, `netVol`, `buyVal`, `sellVal`, `netVal` (totals, equal to Vietcap's), `currentRoom`, `totalRoom`. From 2018-08.
- [x] **Simplize**: `GET https://api2.simplize.vn/api/historical/quote/prices/FPT?page=0&size=1000`, header `Referer: https://simplize.vn/`, no login: `bfq`, `sfq`, `fnbsq` (buy, sell, net volume), `bfv`, `sfv`, `fnbsv` (value), `cfr` (current room), next to OHLCV. Volumes equal Vietcap's; values differ by about 0.005% (buy 181,556 million), likely volume × price. FPT has 4,982 sessions. On 2019-01-02 FPT reads 0 where Vietcap has 903 million each way (a put-through left out?); VCB that day matches.
- [x] Rejected: **CafeF** (`DataGDNN/GDNuocNgoai.ashx` by day, `DataHistory/GDKhoiNgoai.ashx` by symbol), matched trades only, no totals; the by-symbol one keeps one year, the by-day one misses symbols (VCB). **24HMoney** (`api-finance-t19.24hmoney.vn/v1/ios/stock/foreign-trading-history`), Simplize's figures but the last 25 sessions only. **SSI iBoard**, 404 or `data: null`.
- [x] Foreign room per day from all three, so not a today-only snapshot. FPT's room was 1 share in 2019 (at its 49% limit) on all three: a real value, not an error.
- [ ] Delisted symbols, rate limits: not tested (with 1.8).

#### 1.4 Fund holdings and flows

**Only the ETF flows have a history; every fund holding is today's snapshot** (2026-12-15: three `researcher` agents for the leads, the endpoints below replayed live with curl). So a criterion on holdings can only be checked forward, from the first snapshot stored; the ETF flows can be checked back to 2019.

- [x] **ETF flows, Vietcap IQ**: the 1.3 call on an ETF's symbol, `GET https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/E1VFVN30/price-history?fromDate=20190101&toDate=20261214&page=0&size=1000` (headers as in 1.2), carries `totalShares`, the units outstanding, per day. It moves in lots of 100,000 units as the ETF creates and redeems: E1VFVN30 295,600,000 on 2019-01-02, 180,000,000 on 2026-12-14, 1,322 changes over 1,983 sessions; FUEVFVND from its listing on 2020-05-12 (10,200,000), 1,169 changes. Net flow in VND = the change × NAV per unit (no NAV in the call; the close is a proxy, an ETF trades near its NAV). Next to it, the ETF's own foreign buy and sell (1.3 fields), so foreign money through the ETFs is visible too. Domestic ETFs only.
- [x] **The same field for every stock**: `totalShares` is in every symbol's `price-history`, so it is the shares outstanding per day that 1.1 lacked (FPT: 613,554,396 on 2019-01-02, 678,283,755 from 2019-05-17 after the stock dividend, 1,471,069,183 from 2024-10-15).
- [ ] **Foreign ETFs** (VanEck VNM, Xtrackers FTSE Vietnam, Fubon FTSE Vietnam): not found. VanEck's holdings page redirects curl to a cookie wall (`/row/disabled-cookies/`); its daily holdings file is a lead for the browser. Their flows show only as foreign trading in the symbols they hold (1.3).
- [x] **ETF holdings = their index**: the domestic ETFs replicate an index, so their holdings are its constituents. Today's list, live-verified: Vietcap `GET https://trading.vietcap.com.vn/api/price/symbols/getByGroup?group=VN30` (30 symbols, no weights) and SSI `GET https://iboard-query.ssi.com.vn/stock/group/VN30` (browser `User-Agent`). **No source of past constituents** was found: VNDirect `v4/indexes` gives the index's metadata only, the guessed constituent routes at VNDirect, Vietcap IQ, HOSE (`api.hsx.vn`) and Simplize answer 404. History would be rebuilt from each review's announcement: HOSE's notices, news (index.vn and Vietstock publish each change with its effective date, e.g. DGC out of VN30 and BSR in from 2026-05-13), FTSE Russell's notice PDFs (`research.ftserussell.com/products/index-notices/...`), MarketVector's reviews (VNM's index). Leads only, 2019 to 2025 not checked.
- [x] **Open-ended funds, Fmarket** (the source of `vnstock`'s `Fund` module): **the fit for "how fund portfolios move, monthly is enough"** (user, 2026-12-15), but top 10 only and no history, so a monthly snapshot stored from now on. `POST https://api.fmarket.vn/res/products/filter` (JSON body `{"types":["NEW_FUND","TRADING_FUND"],"page":1,"pageSize":100,"sortField":"navTo6Months","sortOrder":"DESC","isIncludeIpo":true,"fundAssetTypes":[],"issuerIds":[]}`) lists 73 active funds, about 40 of them equity or balanced (VEOF 20, VESAF 23, DCDE 25, DCDS 28, VMEEF 68, SSISCA 11, MBVF 47, MAGEF 35, VCBF-BCF 32, VCBF-MGF 46, …). `GET https://api.fmarket.vn/res/products/{id}` gives `productTopHoldingList`: per stock `stockCode`, `volume` (shares held), `assetValue`, `netAssetPercent` (VESAF: MWG 2,153,050 shares, 6.9%; HPG 6.86%; MBB 6.85%; …), plus the asset and industry split. Monthly: `reportTime` is the first day of the month reported, valued at its last close (2026-11-01 = November for 11 of 12 funds checked on 2026-12-15, VNDAF still October; VCBF-BCF's MBB 145,930,220,700 VND / 7,974,329 shares = 18,300, MBB's close on 2026-11-30), posted about a week after the month end (`updateAt` 2026-12-04 to 12-09); the previous month is replaced, not kept. `price` and `changeFromPrevious` are today's market price, not the report's. A change of `volume` from one month to the next is the fund buying or selling, within its top 10, once the earlier month's shares are scaled by any stock dividend, bonus issue or split with an ex-date between the two months (1.2's events; FPT's shares grew 10% on 2019-05-17 that way, 1.4 above), so such an event never reads as a purchase; a stock leaving the top 10 is not told apart from a sale. `POST https://api.fmarket.vn/res/product/get-nav-history` (`{"isAllData":1,"productId":23,"fromDate":null,"toDate":"20261215"}`) gives NAV per day, VESAF from 2017-04-25. Closed funds not listed.
- [x] **The managers' own reports**: also top 10. VinaCapital's monthly factsheets (VEOF, 2 pages, 2 to 3 weeks after the month end) and Dragon Capital's monthly reports (VEF, top 10, 60% of AUM) are PDFs, archived for some years, so a top-10 history could be parsed from them (depth not checked); SSIAM's VN30 ETF page (`https://ssiam.com.vn/en/ssiam/fund-information-vn30`) shows the **full basket** (30 stocks, shares and weight per creation unit) for today, beside daily and weekly NAV PDFs and monthly reports. DCVFM's site did not answer (curl, 2026-12-15). No full monthly holdings list of an open-ended fund was found public, though the monthly investment report (Circular 91/2019, appendix 34) is filed with the SSC.
- [x] **Funds among a symbol's holders**: Vietcap IQ `GET .../v1/company/FPT/shareholder` (headers as in 1.2): one row per holder, its latest known quantity and `publicDate`, no history (FPT: 67 holders; funds among them, e.g. VinaCapital Vietnam Opportunity Fund 1.55% and Schroder 1.32% at 2024-12-31, but also Vietnam Dragon Fund 0.90% at 2011-12-31, a stale row kept). VNDirect `GET https://api-finfo.vndirect.com.vn/v4/shareholders?q=code:FPT&size=500`: major holders with `effectiveDate`, from 2023-07 only. CafeF `CoCauSoHuu.ashx`: today only. Large holders only, so a fund under the disclosure line is missing. All three belong to 1.5 too.
- [ ] Not checked: the fund managers' own monthly reports (Dragon Capital's site answers; VinaCapital answers 403 to curl, SSIAM's domain did not resolve), whether one lists more than 10 holdings; licences, rate limits, delisted symbols (with 1.8).

#### 1.5 Shareholder structure

**Today's state share is known; its past is not** (2026-12-16: six `researcher` agents in two rounds, then each call replayed live with curl for FPT, VNM, VCB and GAS). **2a is a filter on today's list, never back-tested** (user, 2026-12-16), so today's snapshot is enough and no history is needed. Proposed order: **Vietcap IQ `shareholder`, then KBS, then CafeF**; VNDirect rejected. Each holder's own `percentage` is used, never a share count over today's total (below): Vietcap's comes from the last half-year governance report (2026-06-30), KBS's from the last annual one (2025-12-31), CafeF's VCB figure is wrong (63.34%). The state holders are told by a short list of codes and names (`SBVN`, `SCIC`, `PETROVN`, …, built in step 2), since no provider flags them. The check, VCB: the State Bank holds 6,250,338,579 shares, 74.8% of 8,355,675,094.

- [x] **Vietcap IQ**, headers as in 1.2 (and `--compressed` for curl). `GET https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/VCB/shareholder-structure`: `statePercentage` 0.748, `stateVolume`, `foreignPercentage`, `otherPercentage`, `institutionPercentage`, `bodPercentage`, `totalShares`; no date, and a `date=2019-12-31` parameter is ignored. VNM 36.0% (SCIC), GAS 95.76% (PVN), FPT 5.63% (understated, below). `GET .../company/VCB/shareholder`: per holder `ownerCode`, `ownerName`, `ownerType` (`INDIVIDUAL`, `CORPORATE`), `quantity`, `percentage`, `updateDate`, `publicDate`; no state flag, the state holder is told by its code (`SBVN`, `SCIC`, `PETROVN`). Stale rows stay (VNM: Deutsche Bank 2.19%, `publicDate` 2012-08-28), so a holder's row is only as fresh as its `publicDate`. 404: `/ownership`, `/ownership-structure`, `/major-shareholder`, `/shareholders`.
- [x] **CafeF** `GET https://cafef.vn/du-lieu/Ajax/PageNew/CoCauSoHuu.ashx?Symbol=VCB`, no auth: `Data.CoDongSoHuu[]`, per holder `Code` (`CEO_…` a person, `CORP_…` a company, or a short code), `Name`, `AssetVolume` and `AssetRate` (Vietnamese number format: `5.292.412.023`, `63,34`), `UpdatedDate` (dd/mm/yyyy). State holders by code or name only: `CORP_01176` the State Bank, `SCIC`, `PVN`. The totals `NhaNuoc`, `NuocNgoai`, `Khac` are useless for the state: `NhaNuoc` is 0 on every symbol checked. No history parameter.
- [x] **KBS** (KB Securities) `GET https://kbbuddywts.kbsec.com.vn/iis-server/investment/stockinfo/profile/VCB`, no auth, browser `User-Agent`: the company profile, with `Ownership` (per holder type: `NM` the type, `OR` %, `SH` shares, `D` the date; VCB "CĐ Nhà nước" 74.8%, 6,250,338,600, 2025-12-31; FPT's state row is SCIC itself, 5.67%, 96,585,637), `Shareholders` (top holders: `NM` name, `V` shares, `OR` %, `D`; no code, the state holder by name: "Ngân hàng Nhà nước Việt Nam", "Tổng Công ty Đầu tư và Kinh doanh vốn Nhà nước") and `CharterCapital` (`D`, `V` in VND, each change since listing: VCB 11 rows, FPT 27, so the share count per date). The ownership rows are as of the last annual report (2025-12-31), so FPT's 5.67% is before its 2026 bonus issues. A `date` parameter is ignored. Vietstock's page (`finance.vietstock.vn/FPT/co-dong-lon.htm`) shows the same figures (FPT's SCIC 96,585,637, 31/12/2025), its earlier years masked without an account.
- [x] **Share counts lag a bonus issue, at every provider** (KBS above): FPT's SCIC is 92,386,263 shares (4.9%) at CafeF, the count before the 15% bonus issue of 2025-07-21, and 106,244,200 (5.63%) at Vietcap, which is 92,386,263 × 1.15, before the 10% bonus issue of 2026-09-21, read against a `totalShares` (1,885,727,648) that includes it, so the share is understated. VCB's State Bank: 5,292,412,023 (63.34%) at CafeF, unexplained; 6,250,338,579 at Vietcap, the 2025-03-12 stock dividend (49.5%) included. A bonus issue goes to every holder alike, so a holder's own `percentage`, worked out at its report date, is still right; only a count read against a later total is wrong (Vietcap's `shareholder-structure` `statePercentage`, VNDirect's `state`). Vietcap's per-holder row for FPT's SCIC reads 0.0567, 96,585,637 shares, `publicDate` 2026-06-30, as KBS.
- [x] Rejected: **VNDirect** `v4/ownership_foreigns?q=code:VCB&size=100` gives `state`, `foreign`, `treasury` per quarter from 2021-06-30, the only series found, but wrong for the state: VCB 0.0 to 2023-06, 0.748 from 2023-09, then 0.5004 from 2025-03 (the old share count over the new total after the stock dividend); VNM steady at 0.360, which is right. `v4/shareholders?q=code:VNM&size=500`: per holder `shareholderName`, `shareholderType` (`COMPANY`, `PERSON`), `numberOfShares`, `ownershipPct` (a fraction), `effectiveDate`, from 2023-07; VCB's State Bank reads 50.04%. 404: `v4/ownerships`, `v4/major_shareholders`, `v4/ownership_structures`. **Simplize**: subsidiaries only on the company page, its shareholder API behind a login. **TCBS**: a Cloudflare challenge. **SSI**: `iboard-api.ssi.com.vn/statistics/company/ownership` 404, `fiin-core.ssi.com.vn` 403. **Vietcap GraphQL** (`trading.vietcap.com.vn/data-mt/graphql`): answers `{}`; the installed `vnstock` holds no shareholder query for it. **24HMoney**, **FireAnt**, **cophieu68**, **stockbiz**: no holder table on their public pages (foreign share only).
- [x] **History** (not needed for a filter): none found. Vietcap's major-holder events (`v1/events?ticker=VNM&eventCode=DDINS,DDIND`, 196 for VNM from 2019-01-04) are trade registrations ("Subscribe to Sell 1,450,000 VNM shares"), not results, and VNM's 25 SCIC events are its subsidiary SCIC Investment's small trades (from 2020-03-09), not SCIC's own stake; a stake rebuilt from them would be a guess. Leads for a yearly history, not checked further: a research dataset on Mendeley Data (`https://data.mendeley.com/datasets/8584zp8rtr/1`, CC BY 4.0, from Vietstock: `firm_year.csv` with `state_pct`, `foreign_pct`, `institutional_pct` per firm and year, 627 firms on HOSE, HNX and UPCoM, 2014 to 2024), but its tickers are anonymised (`VN001`), so each would be matched to a symbol by its daily closes (`daily_prices.csv`, same ids) against `vn_stock_prices`, the definition of `state_pct` is not given, and the year-end value became known only with the annual report (about April); the government's divestment list for 2022 to 2025 (Decision 1479/QĐ-TTg, 141 companies and the state share to keep); SCIC's yearly divestment lists (news only). State stakes rarely move, but a back test that reads today's stake in 2019 sees a divestment or a listing (BSR) that had not happened yet.
- [ ] Not checked: the Mendeley dataset's files (a `.rar`, not downloaded) and how many of its firms match a HOSE symbol; DNSE, MBS, VPS; SCIC's own portfolio list (`scic.vn` refused the connection, 2026-12-16); the yearly state share in annual and governance reports, a history source to parse; licences, rate limits, delisted symbols (with 1.8).

#### 1.6 ICB sector codes

- [ ] ICB level 3 and 4 for every symbol, and its history if a company changed sector.

#### 1.7 Audit opinion and warning status

- [ ] Audit opinion per annual and half-year statement (clean, qualified, adverse, disclaimer).
- [ ] Warning, control and suspension status per symbol, with dates.
- Lead (seen during 1.2, not surveyed): Vietcap IQ `iq-insight-service/v2/events?tickers=FPT&eventCodes=…` also serves `SUSP` (suspension), `MOVE` (exchange move), `RETU`, `AIS`, `NLIS` and insider deals (`DDINS`, `DDIND`); for 1.7 and 1.8.

#### 1.8 Delisted symbols

- [ ] A list of HOSE symbols delisted (or moved to HNX or UPCoM) since 2019, with the date, and whether their prices and statements are still served.

Done when: every dataset has its row, or is dropped with its criterion.

### 2. Open decisions (user)

Each one is settled and written into "Decisions" before any number is computed.

- [ ] **1a, 2d growth**: "each year" (every year-on-year change above the threshold) or a 3-year CAGR; profit = attributable to the parent, before or after one-off items; a guard against a low base (a bad year followed by a rebound).
- [ ] **1b cash share**: the threshold; cash alone, or cash plus term deposits; or **net cash** (cash minus debt) instead; banks have their own list (no 1b); securities firms and insurers excluded (cash is their inventory) or measured otherwise.
- [ ] **1c valuation**: P/E or P/B per sector (suggested: P/B for banks, securities, real estate; P/E for the rest); "low" = below the 5-year median, or below the median minus a margin.
- [ ] **1d dividend score**: the scale (a stock dividend is dilution, not cash: suggested cash 5, stock 1, both 6), or score by the cash dividend yield; what counts as a missed year; which date puts a dividend in a year (the payment date, else the ex-date for a CafeF row, which has no payment date; a December ex-date can pay in January; PR #62 review).
- [ ] **1e foreign flow**: "continuously" over which window (suggested: the 60-session net buy above 0 and at least 4 of the last 6 months net buying); a symbol at its foreign room limit passes (foreigners cannot buy it).
- [ ] **Publication date of a statement** (from 1.1; proposed): the date of the provider that served the figure, never another's: Vietcap's `publicDate` (from 2018), VNDirect's `modifiedDate` (from 2019-12). With no such date (CafeF; VNDirect before 2019-12; every period before 2018, which the 3-year growth screen needs), the period end plus the legal deadline (quarter 30 days, half-year 60, year 90: the parent's, the later one), **stored as an estimate** (a flag next to `published_on`). Its limit (PR #61 review): a filing later than its deadline, or a figure restated after it, looks known too early; accepted for the backfill only, because late filings are rare and dropping the estimates would empty the growth screen before 2021. From the first sync on, no estimate: a figure with no provider date gets its fetch date, and each pull is stored with its fetch date, so an overwrite never backdates a revised value. The report marks a list result that rests on an estimated date.
- [ ] **Bank list** (from 1.1; a list of its own, user, 2026-12-13): which banks (ICB banks, all on HOSE); the thresholds, proposed: total operating income and profit to the parent growing more than 10% a year over 3 years; NPL ratio (groups 3 to 5 over gross loans) under a ceiling (2%?); CASA share above a floor; equity over total assets above a floor; P/B under its own 5-year average; cash dividends in each of the last 3 years.
- [x] **The skip rule and the audited annual report** (from the weekly sync; decided by the user, 2026-12-13, as proposed): a symbol that has a period is skipped, but its annual report is first stored unaudited (FPT 2025: in January) and overwritten by the audited one (March), at both Vietcap and VNDirect. Decided: a symbol's annual report counts as present only once it is audited; until then the weekly run fetches it again. Amended after the PR #61 review (second pass), since Vietcap and VNDirect carry no audit flag (Vietcap's rows: `createDate`, `updateDate`, `publicDate` only; VNDirect's: `createdDate`, `modifiedDate`):
  - **Annual**: audited when CafeF marks the year "Đã kiểm toán" (its annual rows carry it, FPT and VCB 2018 to 2025); CafeF is then asked for that flag only, the figures still come from Vietcap first. Whether CafeF shows something else before the audit is not seen yet (every year checked was audited): check it on the 2026 annual reports, January to March 2027. With CafeF failing, the year counts as present once fetched after the 90-day deadline.
  - **Half-year**: no provider flags the review (CafeF's quarters carry an empty status): present once fetched after 60 days (the parent company's deadline, used for every symbol; 45 days for a stand-alone company).
  - **Late audits, late reviews, restatements**: the first run of each month refetches every symbol's last 4 quarters and last 2 years from the provider that served them, and stores any changed value as a new pull. Each symbol keeps the date of its last successful refresh; a refresh that fails stays due and is retried on every weekly run until it succeeds (PR #61 review, third pass). The limit: a screen can use the earlier figure for up to a month after the revision, plus however long the providers stay down.
- [ ] **Funds** (added by the user, 2026-12-13): what fund data says, and where it goes: a criterion of a list (funds adding to a symbol), a part of 1e (foreign flow net of the ETFs), or only a column of the report.
- [ ] **2a state owner**: the threshold (50%? 20%?).
- [ ] **2b industry top 3**: ranked by revenue within ICB level 3 or 4; how to treat conglomerates.
- [ ] **2e policy fit**: the sector list, kept by the user in `data/policy_sectors.csv` and reviewed yearly.
- [ ] **Exclusions** (any one removes a symbol; proposed): qualified audit opinion; operating cash flow negative two years running; shares outstanding growing more than 10% a year; warning or control status; turnover under 5 billion VND a day.
- [ ] **Buy condition** (when, not which; proposed): on a list, valuation under its 5-year average, **close above its MA200** (no falling knife); buy in 2 or 3 tranches; optionally the market above its MA200.
- [ ] **Sell condition** (proposed, no technical stop): off the list two reporting periods running, an exclusion hits, or valuation above the 5-year average plus one standard deviation.
- [ ] **Calendar** (statements synced weekly, user, 2026-12-13): lists refreshed after the audited annual reports (April) and the reviewed half-year reports (August); daily only the foreign flow and the buy condition.

### 3. Tables and sync jobs

- [ ] Migrations (names `vn_stock_<thing>`; fixed value sets as `CHECK` constraints, CLAUDE.md): `vn_stock_financials` (per symbol, period, statement line; `published_on`, the provider, the fetch time), `vn_stock_bank_asset_quality` (per bank and quarter: NPL ratio and groups, CASA share; the provider, the fetch time, and the date it became known: Vietcap's `publicDate` of the `NOTE` row, else the fetch date, never the period date, since Simplize gives only that; each pull kept, as for the statements; PR #61 review), `vn_stock_dividends` (ex-date, payment date (none from CafeF), kind, cash per share, stock ratio; the provider, its publication date, the fetch time; PR #62 review), `vn_stock_foreign_flows` (date, symbol, buy and sell, room; the provider, the fetch time), `vn_stock_companies` (ICB codes, state ownership, as of a date).
- [ ] Sync jobs: financials **weekly** (a cron workflow; the due quarter worked out per run, symbols that have every needed period and field skipped, Vietcap > VNDirect > CafeF, the first run of each month refetching the last 4 quarters and 2 years; "Decisions", "Data sources"); bank NPL and CASA weekly in the same run, Vietcap > Simplize; dividends Vietcap > CafeF > VNDirect (the existing events call last; PR #62 review); foreign flows daily, Vietcap > VNDirect > Simplize (each row keeps its provider; a row from a fallback stays due and is replaced once Vietcap serves that day, as the financials retry; when two providers' totals for a day differ by more than 0.1%, a zero against a non-zero included, the sync keeps the one higher in the order and lists the day in its log, never deciding which is right; PR #62 review); backfill from 2018 (Vietcap's history; earlier years of statements from VNDirect or CafeF if 3-year growth needs them; dividends from 2016 instead, Vietcap's first year, so a screen in 2019 already sees 3 earlier years; before 2022 from Vietcap or CafeF only, VNDirect has none; PR #62 review).
- [ ] **Fund holdings sync** (user, 2026-12-15: the shares held and the price, weekly is enough; 1.4): a table `vn_stock_fund_holdings`, one row per fund, month reported and symbol: the fund's code (Fmarket `shortName`), the month (`reportTime`), the symbol, the shares held (`volume`), the price at the report (`assetValue` / `volume`, not Fmarket's `price`, which is today's); the provider and the fetch time. A weekly job (with the financials' cron) lists the equity and balanced funds (`products/filter`), fetches each one's `products/{id}` and stores its top 10 when its month is not stored yet; a fund whose month has not moved is skipped. Fmarket only, no fallback: a failed fund stays due and is retried the next week. No backfill (Fmarket keeps no past month), so the first change is seen in the second month stored. A month the fund failed on every run until the next month was posted (about 4 weeks running) is lost: the gap shows as a missing month among the stored ones, and a change is computed only between two consecutive months, never across a gap. A fund that fails 2 weekly runs running is listed in the job's log (PR #63 review).
- [ ] `data/policy_sectors.csv` (step 2's list).

### 4. Screening logic

- [ ] Pure functions over the stored rows, every criterion tested without a database: the three lists, the exclusions, the dividend score, the buy condition. **Point in time**: a statement counts from its publication date, never from its period end.

### 5. Report

- [ ] A report of the three lists after each reporting season, and the symbols that meet the buy condition, on the Telegram channel like the daily report.

### 6. Evaluation

- [ ] Written down before any number: what "works" means. Eight years of data give about 6 to 7 yearly rebalances, too few for a t-statistic, so a historical backtest only checks the code (and is biased by the missing delisted symbols). The lists are a **watchlist** checked forward, as Phases 2 and 6 do.
