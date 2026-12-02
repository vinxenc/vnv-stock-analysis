# vnv-stock-analysis

Fetch the latest daily price of Vietnamese stocks from free public endpoints (no API key).

## What's implemented

| Path | What |
|---|---|
| `libs/prices/` | `DNSE`, `VPS`, `VNDirect` classes. Each has `get_history(symbol, start, end)` (every daily bar of the span, ascending, adjusted as of the fetch, one bar per date; empty when the source has none); `VNDirect.get_ex_rights(day)` lists the symbols whose ex-rights date (GDKHQ) is that day for a cash or stock dividend, bonus shares or a rights issue (`/v4/events`, `effectiveDate`). `Price` is a pydantic model (symbol, source, date, open, high, low, close, volume; thousand VND). |
| `libs/logger/` | `Logger` interface (`debug/info/warning/error`), `LogxideLogger` (adapter over [logxide](https://github.com/Indosaram/logxide), logs to stderr) and `GithubActionsLogger` (writes GitHub Actions annotations to stdout). |
| `scripts/vn_stock_dividend_history.py` | Runs before the retrieval, on the sessions due (`$SESSIONS`, `first..last`, default today). Asks VNDirect (2 retries) which symbols of `data/hose_symbols.csv` have an ex-rights date (GDKHQ) on a working day from the first session to today (a day after the last session counts: the sources adjust the history from midnight on its eve), and re-stores the whole history of each from 2019-01-01 to the last session: one request per symbol and year (DNSE, else VNDirect for every year, 1 retry each, 1 s between requests; not VPS, whose bars before mid-2021 ignore the older corporate actions), upserted in one transaction per symbol that also deletes the symbol's stored rows the source no longer has between the first and last bar of each year it returned (a row past the last bar is kept: a lagging source must not delete it), so the stored history is the source's own, adjusted as of the run (a run after the sessions, a catch-up say, carries the corporate actions up to its own day). Needs `$DATABASE_URL`. Exit 0 also when no symbol has an ex-rights date; a symbol no source can fetch crashes the job, and the retrieval waits for it. See `docs/plans/phase-1-sql-screens.md`, "Adjusted prices skew the history". |
| `scripts/vn_stock_price_sync_session.py` | The sessions the price sync is due to fetch: from the first working day (weekends and public holidays skipped, `scripts/vn_holiday.py`) after the newest row of `vn_stock_price_sync_history` to the newest session HOSE has closed (14:45 Vietnam time), not the wall-clock day, so a run GitHub delays past midnight still fetches the right session and a run after a failed or missed one catches every session up (an empty history: the newest closed session). Writes `sessions=YYYY-MM-DD..YYYY-MM-DD` to `$GITHUB_OUTPUT`; the workflow passes it as `SESSIONS` to the dividend history and the retrieval. Needs `$DATABASE_URL`, only reads. Exits 0 without the output when nothing has closed since the newest stored session: a day off empties it only once the sessions before it are stored (a Saturday run after a stored Thursday still takes Friday). |
| `scripts/vn_stock_latest_price_retrieval.py` | Fetches the daily bars of the sessions due (`$SESSIONS`, `first..last`, default today) of every symbol in `data/hose_symbols.csv`, one request per symbol (DNSE → VNDirect → VPS, VPS last since its old bars are not adjusted, 1 retry per source, 1 s between symbols; a bar outside the span is dropped), and writes one JSON array. A symbol that fails everywhere is skipped. A session is written when at least 90% of the symbols (`MIN_COVERAGE`) have a bar on it; one below that after the newest written session is left out and stays due, so a partial outage never reaches the database, and one before it is asked again for that day alone, one request per missing symbol through every source (a span request stops at the first source with any bar), then: a source failing there (network, HTTP 5xx) keeps that day and the later ones due; a day no source has a bar of any symbol on is dropped as a closure missing from `CLOSURES`; a day some symbols have bars on is a trading day, stored as the sources have it. A working day without any bar is logged as a closure missing from `CLOSURES` and passed over. Exit 4 if no session has enough bars: no file is written. |
| `libs/db/` | `models.py`: `Price`, the `vn_stock_prices` table (primary key `symbol` + `date`), also the model the price sources return (`libs.prices.Price` reuses it). Create it with `Price.model_validate(data)`: SQLModel skips validation in `Price(**data)`. `ScreenHistory`, the `vn_stock_screen_history` table (primary key `date`): the sessions `vn_stock_screen` has screened. `PriceSyncHistory`, the `vn_stock_price_sync_history` table (primary key `date`): the sessions the price sync has stored. `Ranking`, the `vn_stock_rankings` table (primary key `date` + `timeframe` + `symbol`): the scores of every screened session, upserted by `vn_stock_analyze`, only for symbols with a score above 0 (insufficient data and 0 points stay in the JSON and the job summary); `themes`, `flags`, `indicators` (with their raw values) and `metadata` (the weights the score used, `scoring.metadata()`; the attribute is `meta`, `metadata` is taken by SQLModel) are JSONB. No rank column: order by `score DESC NULLS LAST, turnover DESC`. `timeframe` is the Postgres enum of `Timeframe` (`libs/analysis/models.py`: `daily`, `weekly`, `monthly`); only `daily` is written, a new value needs an `ALTER TYPE` migration. `DecisionRecord`, the `vn_stock_decisions` table (primary key `date` + `symbol` + `model_name`): one buy / skip answer of one model per symbol and session, with its probability, its exact `input` (JSONB), `model_name` (free text, "anthropic/claude-opus-5.5") and `decider`, the kind of model, `created_at` (set by Postgres) and the outcome 20 sessions later, null until known (Phase 6 step 1, migration `0012`): `return_20` (open of t+1 to close of t+20), `percentile_20` (0 to 1, a `CHECK`), `hit` (the label `top20_20`) and `hit10_20` (close of t+20 ≥ 1.10 × close of t). `decider`, `decision`, `probability` and `percentile_20` are `CHECK` constraints, not an enum (rule in `CLAUDE.md`); a new model of a known kind needs no migration. |
| `scripts/vn_stock_daily_price_store.py` | Reads the JSON above and upserts it into the `vn_stock_prices` table (`ON CONFLICT (symbol, date) DO UPDATE`, 5,000 rows per statement), and records every session it holds in `vn_stock_price_sync_history` (one row each), in one transaction. Needs `$DATABASE_URL`. Exit 4 if the file holds no price. A repeated (symbol, date) in the file: the last row wins. 10 s connect and 60 s statement timeouts. |
| `scripts/vn_stock_screen.py` | Reads `vn_stock_prices` and writes `out/liquid_symbols.csv` (a `code` column): the symbols that traded on the session screened and whose average turnover (`close × volume`) over their last 20 sessions is at least 20 billion VND (a symbol with fewer rows is averaged over the rows it has). Needs `$DATABASE_URL`. The session screened is the first working day (weekends and public holidays skipped, `scripts/vn_holiday.py`) after the newest row of `vn_stock_screen_history`, not the wall-clock day, so a cron run that GitHub delays past midnight still screens the right session; it writes that session to `out/screen_session.txt` next to the CSV, and `vn_stock_analyze` records it in the history together with the ranking, so a run that fails before the ranking is stored leaves the session due. An empty history screens today. Exit 5 (`NOT_DUE`, nothing written) when that session is after today: a day off, or the session is already done. Crashes (exit 1) when `vn_stock_prices` has no bar on the session screened, so a late or failed sync is never reported as fresh data, and when fewer than 90% of the previous session's symbols have a bar on it (a partial sync would silently shrink the shortlist); the history stays as it was, so the next run retries. Exit 4 if nobody is liquid enough (a failure to look at: the session stays due). The history is a high-water mark: to redo the newest session, delete its row; deleting an older row changes nothing. |
| `scripts/vn_stock_get_history.py` | For each symbol in `out/liquid_symbols.csv`, one query reads its last 260 sessions (`HISTORY_SESSIONS`, `libs/constants.py`) from `vn_stock_prices` and writes `out/vn_stock_history/<SYMBOL>.json` (a JSON array of `Price` rows, ascending date). The folder is emptied first and is the input of the next job. Needs `$DATABASE_URL`, only reads. A symbol with fewer rows is logged, never fatal; a symbol with no row gets no file. Exit 4 if no symbol has a row. |
| `scripts/vn_stock_analyze.py` | Reads `out/vn_stock_history/*.json` (the previous job's artifact) and `data/hose_symbols.csv`, scores each symbol with the 24 indicators of `libs/analysis` (see `docs/plans/phase-1-sql-screens.md`, "Scoring design"), and writes `out/vn_stock_analysis.json` (the contract in `libs/analysis/models.py`, input of Phase 2) plus a ranked markdown table to `$GITHUB_STEP_SUMMARY` (the log when it is unset), and then upserts the symbols with a score above 0 into `vn_stock_rankings` (needs `$DATABASE_URL`; after the summary, so a database error never hides the table): a rerun of a session overwrites the rows of the symbols it scores again and deletes the row of a symbol it now scores null or 0, a symbol that left the shortlist keeps its older row. The same transaction records the session (the report's `as_of`) in `vn_stock_screen_history`, also when no symbol has a score, so the next run screens the next session; recording it twice is harmless. Running it by hand against a database therefore marks that session done there. No network. Exit 4 when there is no history. |
| `scripts/vn_stock_decision_filter.py` | Phase 2. `python -m scripts.vn_stock_decision_filter`: reads `out/vn_stock_analysis.json` and `out/vn_stock_history/` (the artifacts of `vn_stock_analyze` and `vn_stock_get_history`), keeps the symbols scored 40 or more (`MIN_SCORE`) with their last 60 bars up to the session, their last 52 completed weeks, their entry setup and their score on each of the last 20 sessions (replayed from `vn_stock_prices`, Phase 6 step 3), and writes `out/vn_stock_decision_input.json` (`{"session", "symbols"}`, an empty list when nobody reaches 40), the file the deciders read. The day is the report's `as_of`. Reads the database (needs `DATABASE_URL` when there is a candidate), writes nothing to it; no network. The job summary shows counts only. |
| `scripts/vn_stock_llm_decision.py` | Phase 2, happy case first. `python -m scripts.vn_stock_llm_decision`: reads `out/vn_stock_decision_input.json`, asks the LLM decider (`LlmDecider` in `libs/decision/llm.py` on the `OpenRouter` provider of `libs/llm/`, one API call per candidate, 8 at a time, `$OPENROUTER_API_KEY`, the model from `$LLM_MODEL`; the script itself only knows the `BaseDecider` interface) buy or skip with a probability and a reason, then upserts the answers into `vn_stock_decisions` on (`date`, `symbol`, `model_name`) (`$DATABASE_URL`): a rerun overwrites the symbols it answers again, with a new `created_at` and an empty outcome, and a symbol it does not answer keeps its older row. No candidate: nothing is called or stored. The decisions go to the database only; the job summary and the log show counts and token totals. Not built yet: the newest-session guard and the handling of one failed symbol (any failure crashes the run and nothing is stored), see `docs/plans/phase-2-llm-decision.md`. |
| `scripts/vn_stock_jev_decision.py` | Phase 2 step 4. `python -m scripts.vn_stock_jev_decision`: `vn_stock_llm_decision` with `JevDecider` (`libs/decision/jev.py`): TypeSafe's Jev (`typesafe/jev-1.14`, pinned in the code) answers one typed `choice` question per candidate, buy or skip with the probability of each, through OpenRouter's Decisions API (`/api/alpha/decisions`) with the same `$OPENROUTER_API_KEY`; no reason. Upserts into `vn_stock_decisions` as `decision_model`, counts only in the job summary. |
| `scripts/vn_stock_{logistic,lightgbm,tabicl,chronos,tirex,kronos}_decision.py` | Phase 2 step 5b, six **experimental** deciders (user, 2026-11-29: they run although each failed or was dropped by its own test). Each is `vn_stock_llm_decision.main` with one configuration of `MODELS` in `libs/decision/tabular.py` (logistic, LightGBM, TabICL on the panel's 44 inputs since Phase 6 step 3, the 35 of Phase 3 and `panel.SETUP`, rebuilt from `vn_stock_prices` up to the session) or `libs/decision/forecast.py` (Chronos-2, TiRex-2, Kronos-base on the run's `vn-stock-history`), through `scripts/model_decision.py`; buy when P ≥ `BUY_THRESHOLD` (0.35, `libs/decision/base.py`, the same for every decider, the LLM and Jev included) (the tabular ones on `top20_20` since Phase 6 step 1; the forecast ones on `hit10_20`, +10% in 20 sessions, since its step 3). Dependency groups `tabular`, `tabicl`, `forecast` (`uv run --group <group> python -m scripts.vn_stock_<model>_decision`). Kronos's `model/` is vendored in `libs/vendor/kronos/` (`VENDORED.md`). |
| `scripts/vn_stock_decision_notify.py` | Phase 2 step 7. `python -m scripts.vn_stock_decision_notify [input_json] [--console]`: reads `out/vn_stock_decision_input.json` and the session's rows of `vn_stock_decisions`, sends one overview of the candidates, then one message per buy call (at least one decider answered buy; it shows every decider's answer), its reason written by the LLM (`$LLM_MODEL`, `$OPENROUTER_API_KEY`). Channels behind `libs/channel/` (Telegram: `$TELEGRAM_BOT_TOKEN`, `$TELEGRAM_CHAT_ID`); `--console` prints instead. Run by the job `vn_stock_decision_notify`. |
| `libs/channel/` | Where messages go, as an interface, like `LLMProvider`. `base.py`: `Channel` (`send(text)`, plain text of any length), `ChannelError`, `send_all` (every channel, one failure does not stop the others), `Console`; `telegram.py`: `Telegram` (Bot API `sendMessage`, split, paced, one retry). A new channel (email) is a new subclass. |
| `libs/llm/` | The LLM provider as an interface, like `PriceSource`. `base.py`: `LLMProvider` (one method, `complete(model, system, user, schema)`: the answer validated against a pydantic model, the model that answered, the token counts), `Completion`, `LLMError` (never quotes the answer: the job logs are public). `openrouter.py`: `OpenRouter`, the first provider (`decide(model, state, questions)` also calls its Decisions API for a decision model such as Jev; chat completions of openrouter.ai with a JSON schema `response_format`, `niquests`, `$OPENROUTER_API_KEY`, a 5-minute deadline per call from the request to the last byte, one retry after a network error or an error whose status or code in the body is 408, 429 or 5xx, waiting what `Retry-After` says up to 60 s, no fallback model). Another provider is a new subclass exported in `__init__.py`. |
| `libs/decision/` | `base.py`: the decider as an interface, `BaseDecider` (`kind`, `model_name`, `decide_all(session, candidates)`) and `Decision` (what a decider answers about one symbol); `llm.py`: `LlmDecider`, the first decider, one model on any `LLMProvider` (the prompt `SYSTEM` and its `PROMPT_VERSION`, `Answer`); `jev.py`: `JevDecider`, Jev on OpenRouter's Decisions API (`MODEL`, `QUESTIONS` and its `QUESTION_VERSION`), `LlmDecider`'s loop with its own question; `models.py`: the `Decider` kinds (`llm`, `decision_model`, `tabular`, `forecast`) and `Verdict` (`buy`, `skip`) enums, the values the CHECK constraints of `vn_stock_decisions` accept; `candidates.py`: `MIN_SCORE`, `Candidate` (a symbol of the analysis with its bars), `DecisionInput`, `build_input` / `write_input` / `read_input` (Phase 2, see `docs/plans/phase-2-llm-decision.md`); `outcome.py`: the label (`HORIZON`, `TOP_SHARE`, `BIG_MOVE`, `TARGET_FORECAST`, `MAX_MOVE`, `REFRESH_SESSIONS`), as SQL for the decisions (`fill_outcomes`) and as Python for the panel (`outcome` and `rank`), checked equal by a test; `panel.py`: the feature panel of Phase 3 step 1 (`build_panel`: replays the screen and the scoring on every past session the screen would accept (a working day, not a partial sync) over the live 260-bar window, the 21 raw inputs, `score` and the forward labels; `lookahead_check`: replays every session of `vn_stock_rankings` and compares the stored raw values), main dependencies only. |
| `research/export_features.py` | Phase 3 step 1. `DATABASE_URL=... uv run python -m research.export_features [out/features.csv]`: writes the panel (the 21 inputs and, since step 4, the 14 of `panel.EXTRA`) from the 70th stored session since `BACKFILL_START` (2025-01-02) to the newest as a CSV, logs its sanity statistics (rows, `top20_20` share on the whole universe and on the candidates, candidates per session) and runs the look-ahead check, leaving out the sessions of `EXPLAINED` (differences already explained by a bar re-stored after the live run); exit 1 when the check finds a difference or has no stored ranking to compare with, and when fewer than 70 sessions are stored. Reads only. `research/` is never installed or tested by CI; its libraries (pandas, scikit-learn, ...) go in the `research` dependency group (pandas since step 2), installed with `uv sync --group research`. |
| `research/tabicl_backtest.py` | Phase 2 step 5. `uv run --group research --group tabicl python -m research.tabicl_backtest [features_csv] [output_md]`: TabICL on `top20_20` (its 2026-11-29 run was on `hit_3pct_5`) over the walk-forward of `research/walk_forward.py` (context: the last 90 sessions of each training window, 35 raw inputs, CPU, KV cache), against the two baselines, with the plan's go / no-go; writes `out/tabicl_backtest.md` and `out/tabicl_predictions.csv`. About 35 minutes on 2 threads. Its run of 2026-11-29 was a no-go (`docs/plans/phase-2-llm-decision.md`, step 5). The `tabicl` group (torch, the CPU build on Linux) is for this script only. |
| `research/walk_forward.py`, `research/baselines.py` | Phase 3 step 2. `walk_forward.py`: the walk-forward shared by steps 2 to 4 and the TabICL backtest (monthly test folds from 2025-11, an expanding training window, a gap of `HORIZON` sessions (20 since Phase 6 step 1), the hold-out from 2026-09-01 never used; `python -m research.walk_forward` checks it on known answers), `zscore` per session and `evaluate` (AUC, rank IC, top minus bottom fifth, precision lift, Brier skill, with non-overlapping t-stats, on the whole universe and on the candidates). `uv run --group research python -m research.baselines [out/features.csv] [out/baselines.md]`: the two baselines (`score`, the equal-weight mean of the 21 standardised inputs) as a Markdown table. Reads only the CSV. |
| `research/models.py` | Phase 3 steps 3 and 4. `uv run --group research python -m research.models [--extra] [out/features.csv] [out/models.md]`: L2 logistic and LightGBM on the 21 inputs (with `--extra`, step 4, also on the 21 + 14, each compared with the primary; defaults `out/features_step4.csv` and `out/models_step4.md`), trained on `beat_median` and on `top20_20` (`hit_3pct_5` in the runs of steps 3 and 4), on the walk-forward of step 2 (inner walk-forward for `C` and LightGBM's rounds, isotonic calibration), with the baselines' numbers to compare, per-fold coefficients and gain importance, and calibration tables; `--check` runs both on shuffled and planted labels. Reads only the CSV. macOS: LightGBM needs OpenMP, `brew install libomp` (uv cannot install it). |
| `libs/constants.py` | Shared by the libs and scripts: `VN_TZ`, the exit codes `NO_DATA` (4) and `NOT_DUE` (5), `MIN_COVERAGE` (0.9); the screen's `MIN_TURNOVER` and `TURNOVER_SESSIONS` and the history's `HISTORY_SESSIONS`, which the feature panel replays. |
| `migrations/` | Alembic migrations (`alembic.ini` at the root); the database comes from `$DATABASE_URL`. `0001` creates `prices`, `0002` adds the index on `prices.date` (`max(date)` cannot use the primary key), `0003` seeds the history up to 2026-11-06, `0004` seeds the session of 2026-11-09 that the sync missed, `0005` creates `vn_stock_screen_history` and inserts 2026-11-10 as its baseline, `0006` creates `vn_stock_rankings`, `0007` renames `prices` to `vn_stock_prices` (with its primary key and `date` index). `0008` deletes the unscored rankings and makes `vn_stock_rankings.score` NOT NULL. `0009` creates `vn_stock_decisions`. `0010` creates `vn_stock_price_sync_history`, seeded with 2026-11-20 (the first run syncs the sessions since then again, with their ex-rights symbols). Tables are named `vn_stock_<thing>` (rule in `CLAUDE.md`). A migration that already ran is never edited, not even reformatted (`ruff format` skips `0001`). |
| `docker-compose.yml` | Local Postgres 17 (user, password and database all `vnv`). |
| `.github/workflows/cd.yml` | `CD`: on a push to `master` that changes `migrations/`, `data/seeds/`, this workflow or the `setup-env` action (or by hand), job `migrate` runs `alembic upgrade head` (schema and seed migrations alike). Needs the `DATABASE_URL` secret of the `production` environment. |
| `data/hose_symbols.csv` | The 406 stocks listed on HOSE (as of 2026-10-23). |
| `tests/` | Unit tests, same layout as `libs/`, plus opt-in live tests. |
| `scripts/vn_holiday.py` | The market calendar: `off_reason(day)` (a weekend, a VN public holiday, or a closure of `CLOSURES`), `next_session(day)`: the first working day after `day` (the screen and the price sync); `working_days(first, last)`. |
| `scripts/pipeline_state.py`, `scripts/notification.py`, `.github/actions/pipeline-state/` | Pipeline state files and the notification that reads them (see below). |
| `.github/actions/setup-env/` | Composite action shared by all workflows: install uv with the cache settings and run `uv sync --locked` (see the uv cache rule below). |
| `.github/workflows/vn-stock-prices-sync.yml` | `VN Stock Prices Sync`: weekday cron (14:45 Vietnam time; not on the hour, scheduled runs on the hour are delayed most), one run at a time (`concurrency`: an overlapping run could store bars fetched before another re-stored an ex-rights history). Jobs: `start-analyze` → `install` → `next_session` (the sessions due, output `sessions`, `first..last`; empty when nothing has closed since the newest stored session, which skips the rest) → `dividend_history` (re-stores the history of the ex-rights symbols from the first session to today) → `retrieve_prices` (the sessions' bars) → `vn_stock_daily_price_store` (downloads the JSON artifact and runs the store script with the `production` environment's `DATABASE_URL` secret), then `notification`. See "Pipeline state and notification" below. |
| `scripts/vn_stock_decision_outcome.py` | Phase 2 step 6, 20 sessions since Phase 6 step 1. `python -m scripts.vn_stock_decision_outcome`: fills `return_20` (open of t+1 to close of t+20), `percentile_20`, `hit` (the label `top20_20`: above the 80th percentile of the screen's universe of `t`, or at least +20%) and `hit10_20` (close of t+20 ≥ 1.10 × close of t, the forecast deciders' event) of every decision in `vn_stock_decisions` whose twentieth market session is stored (`fill_outcomes` in `libs/decision/outcome.py`, one UPDATE, `$DATABASE_URL`). `t+20` is the twentieth distinct date after `t` in `vn_stock_prices`, never calendar days, so holidays and a late run are covered. A row stays empty when the symbol moves beyond 7.5% in one session between `t` and `t+20` (an ex-rights date on adjusted prices) or is not in the universe, and until stored when it misses a bar or a working day of `scripts/vn_holiday.py` has no stored session (a sync that missed a day). Every symbol decided on `t` is ranked in its universe. The decisions of the last 40 stored sessions are recomputed on every run, so a bar stored late updates its session's ranking (`refreshed`); older ones are final. The outcome is set for `skip` rows too: it says what the price did. Idempotent; counts only in the job summary. |
| `.github/workflows/vn-stock-analysis.yml` | `VN Stock Analysis`: weekday cron (15:45 Vietnam time) plus manual run. It only reads `vn_stock_prices` (stored by `VN Stock Prices Sync` one hour earlier), never fetches. Jobs so far: `start-analyze` → `install` → `vn_stock_screen` (decides the session, see the script above: when the next session is after today it ends with a warning and the later jobs are skipped; otherwise it uploads the `vn-stock-screen` artifact, with the `production` environment's `DATABASE_URL` secret; there is no `is_holiday` job here, the screen skips a day off by itself), and beside it `vn_stock_decision_outcome` (`needs: install`, fills the outcomes that are due, same secret; it runs on every run, also when nothing is screened) → `vn_stock_get_history` (downloads that artifact, uploads `vn-stock-history`, same secret) → `vn_stock_analyze` (downloads the history, uploads `vn-stock-analysis`, writes the ranked table to the job summary, then upserts the scores into `vn_stock_rankings` and records the session in `vn_stock_screen_history` in one transaction, same secret) → `vn_stock_decision_filter` (downloads the analysis and the history, reads the stored prices for the score history, uploads `vn-stock-decision-input`, same secret; the session is already recorded, so a problem here never leaves it due) → `vn_stock_llm_decision` (downloads `vn-stock-decision-input`, upserts the LLM decider's buy / skip answers into `vn_stock_decisions`, Claude through OpenRouter, with the `production` environment's `DATABASE_URL` and `OPENROUTER_API_KEY` secrets and its `LLM_MODEL` variable, the model id as OpenRouter names it: `gh variable set LLM_MODEL --env production --body anthropic/claude-opus-5.5`) and beside it `vn_stock_jev_decision` and the six experimental deciders `vn_stock_{logistic,lightgbm,tabicl,chronos,tirex,kronos}_decision` (each `needs: vn_stock_decision_filter` only, so every decider runs in parallel; `setup-env` installs each one's dependency group through its `groups` input, the torch ones cache the Hugging Face weights) → `vn_stock_decision_notify` (once all eight deciders have ended, also when one failed, never when the filter did not succeed: sends the overview and the buy calls to Telegram with the `production` environment's `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` and `OPENROUTER_API_KEY` secrets and its `LLM_MODEL` variable), then `notification`. A run that starts while `CD` is still applying a new migration fails on the missing table after writing the job summary; the session stays due and the next run redoes it. Design: `docs/plans/phase-1-sql-screens.md`. |

The endpoints are undocumented and may change or block without notice.

## Develop locally

Needs [uv](https://docs.astral.sh/uv/) (`brew install uv`). [lefthook](https://lefthook.dev/) is a dev dependency (PyPI `lefthook`), so `uv sync` installs it, and `lefthook.yml` makes the hook call `uv run lefthook`: no global install. `.python-version` pins Python 3.12, the version CI and the pipelines run, so `uv sync` builds the same environment everywhere.

```bash
uv sync                  # create .venv and install deps (incl. dev tools)
uv run lefthook install  # one-time: enable the pre-commit hook
```

### Database and migrations

```bash
docker compose up -d --wait                                            # local Postgres on :5432
export DATABASE_URL=postgresql+psycopg://vnv:vnv@localhost:5432/vnv    # alembic reads this
uv run alembic upgrade head                                            # create / update the tables
```

After changing `libs/db/models.py`, generate the migration and review it before committing:

```bash
uv run alembic revision --autogenerate -m "what changed"
uv run alembic upgrade head                                            # apply it to the local database
uv run alembic check                                                   # fails if models and migrations differ
```

`docker compose down -v` throws the local database away. Alembic is a dev dependency, so `uv sync` installs it.

In production the `CD` workflow (`cd.yml`) applies the migrations on every push to `master` that changes `migrations/`, `data/seeds/`, `cd.yml` or the `setup-env` action (a merged PR or a direct push; with nothing pending the run does nothing). The job uses the `production` environment, so `DATABASE_URL` must be an environment secret there (Settings → Environments → production), e.g. `postgresql+psycopg://user:pass@host:5432/db`. A provider URL starting with `postgres://` also works (`libs.db.database_url` rewrites it); keep `?sslmode=require` if the host needs SSL and URL-encode special characters in the password.

### Commands

| Command | What it does |
|---|---|
| `uv run pytest` | Unit tests (no network, but **needs the local Postgres**, see below) with coverage on `libs/` and `scripts/`. Fails if coverage is under 95%. |
| `uv run pytest -m live --no-cov` | Live smoke tests against the real endpoints. Not run by default. |
| `uv run ruff check libs scripts tests research` | Lint. Add `--fix` to auto-fix. |
| `uv run ruff format libs scripts tests` | Format. The pre-commit hook does this for the staged files; CI does not check formatting. |
| `uv run lefthook run pre-commit` | Run the pre-commit checks by hand. |
| `uv run python -m scripts.vn_stock_price_sync_session` | Log the sessions the price sync is due to fetch (`$DATABASE_URL`). |
| `SESSIONS=YYYY-MM-DD..YYYY-MM-DD uv run python -m scripts.vn_stock_dividend_history [symbols_csv]` | Re-store the history (from 2019 to the last session) of the symbols whose ex-rights date falls from the first session to today (default today), in the database named by `$DATABASE_URL`. |
| `uv run python -m scripts.vn_stock_daily_price_store [input_json]` | Upsert `out/vn_stock_latest_prices.json` into the database named by `$DATABASE_URL`. |
| `uv run python -m scripts.vn_stock_screen [output_csv]` | Write the liquid symbols (20-session average turnover) to `out/liquid_symbols.csv` (needs `$DATABASE_URL`). |
| `SESSIONS=YYYY-MM-DD..YYYY-MM-DD uv run python -m scripts.vn_stock_latest_price_retrieval [symbols_csv] [output_json]` | Fetch the bars of those sessions (default today) of all symbols (default `data/hose_symbols.csv`, takes about 20 min) and write `out/vn_stock_latest_prices.json`. |

### Code graph (graphify)

> **Warning:** run `graphify update .` before every Claude session. The `researcher` agent (`.claude/agents/researcher.md`) answers codebase questions from `graphify-out/graph.json`, and it never rebuilds the graph itself. A stale graph is skipped and the agent falls back to grep, so you lose the speed-up and risk a thinner answer.

```bash
graphify update .   # re-extracts the code (AST only), no LLM, no API cost
```

`graphify-out/` is generated and git-ignored. Install the CLI once with `uv tool install graphifyy`, then `graphify install --platform claude`.

### Pipeline state and notification

Every job of `VN Stock Prices Sync` and `VN Stock Analysis` before `notification` ends with the `.github/actions/pipeline-state` composite action. It runs even when the job failed, writes `state/<pipeline>.json` and uploads it as the artifact `pipeline-state-<pipeline>`:

```json
{"level": "info", "message": "Stored the prices in the database", "pipeline": "vn_stock_daily_price_store"}
```

| Job result | `level` | `message` |
|---|---|---|
| success | `info` (`next_session` with nothing due, `vn_stock_screen` with nothing to screen yet: `warning`) | the job's success message |
| failed | `error` | the job's failure message |
| cancelled | `warning` | `<pipeline> was cancelled` |

`notification` (`if: always()`) downloads every `pipeline-state-*` artifact into `state/` and runs `python3 -m scripts.notification state` (system Python, no `uv sync`), which logs one annotation per file through `GithubActionsLogger`, titled with the pipeline: `info` → notice, `warning` → warning, `error` → error. A job that was skipped (everything after `next_session` when nothing is due, or after a failed job) writes no file, so it shows nothing. A job whose final result its file does not report is caught by the fallback: the workflow passes `toJSON(needs)` as `$NEEDS`, and a `failure` job is logged as an error unless its state is already `error`, a `cancelled` job as a warning unless its state is already `warning` or `error`. That covers a job that died before writing its file (failed checkout, lost runner) and one that failed or was cancelled after it (a post step such as the uv cache save). A file that cannot be read is logged as an error and the script exits 1. `pipeline_state.py` and `notification.py` use only the standard library (plus `GithubActionsLogger`, which does not import the third-party `logxide`: `libs.logger` loads `LogxideLogger` lazily), so both work even when `uv sync` is the step that failed. To add a pipeline job, end it with the action and name it; `notification` needs the job in its `needs`.

```bash
python3 scripts/pipeline_state.py state install success info "Dependencies installed" "install failed"   # write one
python3 -m scripts.notification state                                                                     # log them
```

### Testing locally

The database tests run against a real Postgres (the one in `docker-compose.yml`), not a fake:

```bash
docker compose up -d --wait   # start Postgres on 127.0.0.1:5432 (skip if it is already up)
uv run pytest                 # unit tests + coverage gate
```

- `tests/conftest.py` drops and recreates a separate `vnv_test` database at the start of every run, applies the real Alembic migrations to it (not `create_all`), and truncates `vn_stock_prices`, `vn_stock_screen_history` and `vn_stock_rankings` before every test, so the tests run on the schema production gets and your dev database `vnv` is never touched. `tests/migrations/` also runs downgrade to nothing, upgrade, and `alembic check`.
- No Postgres running: the DB tests fail with "Postgres is not reachable; run `docker compose up -d --wait`".
- Different server: set `TEST_DATABASE_SERVER` to a `postgresql+psycopg://user:pass@host:port/postgres` URL (a role that can `CREATE DATABASE`).
- The same applies to the pre-commit hook, which runs `pytest`: start Postgres first.
- To try the real script against your dev database: `export DATABASE_URL=postgresql+psycopg://vnv:vnv@localhost:5432/vnv`, `uv run alembic upgrade head`, then `uv run python -m scripts.vn_stock_daily_price_store`.

The pre-commit hook (`lefthook.yml`) formats the staged Python files (and re-stages them), runs the lint, then the unit tests with the coverage gate. A commit is blocked if the lint or the tests fail.

Settings for pytest, coverage and ruff live in `pyproject.toml`.

#### See the SQL

Set `SQL_LOG_ENABLE=1` to log every SQL statement with its parameters (through the project's logger, to stderr). It works for all three: `SQL_LOG_ENABLE=1 uv run alembic upgrade head`, `SQL_LOG_ENABLE=1 uv run python -m scripts.vn_stock_daily_price_store` and `SQL_LOG_ENABLE=1 uv run pytest -s` (`-s`, or `-rP` on a passing test, because pytest hides the output otherwise). SQLAlchemy's own `echo=True` is not used: logxide swallows it. In CI the `test` job sets it in the workflow (`env:` of the job, with `pytest -s`), so the log shows there without anything typed; locally `export SQL_LOG_ENABLE=1` once per shell instead of prefixing every command. Build every engine with `libs.db.connect()`, which wires the logging.

#### Seed the database

Migration `0003_seed_prices` loads `data/seeds/prices_2025_2026.json.gz` (real DNSE history, adjusted, of the 406 symbols in `data/hose_symbols.csv`, 2025-01-02..2026-11-06, 171,578 rows, about 20 s) with `INSERT ... ON CONFLICT (symbol, date) DO NOTHING` (it fills missing rows, it never replaces a price the daily sync stored). So `alembic upgrade head` gives any new database, CI's included, a year and a half of prices:

```bash
export DATABASE_URL=postgresql+psycopg://vnv:vnv@localhost:5432/vnv
uv run alembic upgrade head
```

`ENVIRONMENT=test` makes every seed migration do nothing (never set it on a database that must be seeded: the revision would be recorded as applied without its rows); `tests/conftest.py` sets it for the migrations the unit tests run, so only CI's `alembic upgrade head` on the `vnv` database (and your local one) loads the data. An applied migration never runs again, so the seed file is frozen: to load more history add a new revision with a new file, never edit this one. The daily sync keeps the table current from there. Two later migrations follow the same rules: `0004_seed_prices_2026_11_09` loads `data/seeds/prices_2026_11_09.json.gz` (381 real bars of the session the sync missed on 2026-11-09, taken from that day's retrieval artifact), and `0005_create_vn_stock_screen_history` creates the screen history table and inserts 2026-11-10 (the unit tests empty the table in their `engine` fixture).

The unit tests do not use the seed: `tests/data/prices_hpg_aam.json` holds real history of two stocks (HPG, very liquid; AAM, almost untraded), and the `before_test` fixture of `test_screen` stores it in the empty test database before the screen runs.

#### Run the analysis pipeline locally

`vn_stock_screen` screens the working day after the newest row of `vn_stock_screen_history` (the seed migration `0005` inserts 2026-11-10, so a new database screens 2026-11-11 first) and fails unless `vn_stock_prices` has that day's bars. So run the real sync on a trading day first (it fetches the latest bar of every symbol, about 20 min) and then the analysis jobs:

```bash
docker compose up -d --wait
export DATABASE_URL=postgresql+psycopg://vnv:vnv@localhost:5432/vnv
uv run alembic upgrade head                                  # schema + seed
uv run python -m scripts.vn_stock_latest_price_retrieval     # fetch today's bars
uv run python -m scripts.vn_stock_daily_price_store          # upsert them into vn_stock_prices
uv run python -m scripts.vn_stock_screen && uv run python -m scripts.vn_stock_get_history
uv run python -m scripts.vn_stock_analyze  # upserts the scores into vn_stock_rankings and records the session
uv run python -m scripts.vn_stock_decision_filter  # Phase 2 input: out/vn_stock_decision_input.json (reads DATABASE_URL)
LLM_MODEL=anthropic/claude-opus-5.5 uv run python -m scripts.vn_stock_llm_decision  # paid: one LLM call per candidate ($OPENROUTER_API_KEY), stored in vn_stock_decisions
uv run python -m scripts.vn_stock_jev_decision  # paid: one Jev call per candidate through OpenRouter (same key)
uv run python -m scripts.vn_stock_decision_outcome  # fills the outcome of the decisions whose twentieth session is stored
```

Without a real bar for the session due (weekend, holiday, before the close, or no time for the sync), copy the newest session to it instead (no code switch, production is unchanged; replace `CURRENT_DATE` with the session the screen names in its error, if it is not today):

```bash
docker compose exec -T postgres psql -U vnv -d vnv -c "INSERT INTO vn_stock_prices (symbol, date, source, unit, open, high, low, close, volume) SELECT symbol, CURRENT_DATE, source, unit, open, high, low, close, volume FROM vn_stock_prices WHERE date = (SELECT max(date) FROM vn_stock_prices) ON CONFLICT (symbol, date) DO NOTHING"
```

A copied bar means a 0% change and the same volume as the last session: fine for a smoke run, useless for judging scores. On a weekend `CURRENT_DATE` is not a session, so put the date by hand. The real sync overwrites the copy (same `(symbol, date)`); to remove it, `DELETE FROM vn_stock_prices WHERE date = CURRENT_DATE`.

**One Postgres at a time.** Every worktree has its own compose project (named after the folder) but they all publish `127.0.0.1:5432`, so only one can run. When you start working in a new worktree, stop the others first, then recreate this one (an old container created while the port was taken has no port mapping, so `--force-recreate`) and re-seed:

```bash
docker ps -q --filter publish=5432 | xargs -r docker stop
docker compose up -d --force-recreate --wait
DATABASE_URL=postgresql+psycopg://vnv:vnv@localhost:5432/vnv uv run alembic upgrade head
```

`TA-Lib` (indicators) is a runtime dependency, so the `install` job's `uv sync --locked` fetches its wheel (the C library is bundled; no system package needed) and numpy.

### CI

`.github/workflows/ci.yml` runs on every pull request to `master`. The jobs run in order, and each one needs the previous one to pass.

| Job | Runs |
|---|---|
| `install` | `uv sync --locked`, and saves the uv cache (keyed on `uv.lock`) |
| `lint` | `ruff check libs scripts tests research` |
| `test` | On the Postgres 17 service container (same credentials as `docker-compose.yml`): `alembic upgrade head` (which also seeds the prices), `alembic check`, then `pytest` with the 95% coverage gate (which itself migrates a fresh `vnv_test` database) |
| `audit` | `pip-audit` on the locked runtime dependencies |

Later jobs restore the cache from `install`, so their own `uv sync --locked` only has to link the packages. Commit `uv.lock` whenever you change dependencies, or `--locked` makes CI fail.

**uv cache rule** (`ci.yml`, `cd.yml`, `vn-stock-prices-sync.yml` and `vn-stock-analysis.yml`): every job installs through the `.github/actions/setup-env` composite action, whose `astral-sh/setup-uv` step sets `prune-cache: false`, and only the `install` job saves the cache (`save-cache: true`; the action's default is `false`). By default `setup-uv` runs `uv cache prune --ci` before saving, which deletes pre-built wheels; all our dependencies are wheels, so the saved cache was about 1 KB and every job downloaded the packages again. `prune-cache` is part of the cache key (`...-pruned-...` or not), so a job that restores must use the same value as `install`, or it looks up a different cache and misses. Every job except `install` restores the cache, and runs its own `uv sync --locked` to link the packages. The two pipeline workflows install with `--no-dev` (fewer wheels), so the action sets `cache-suffix: runtime` for them and `dev` when called with `dev: true` (`ci.yml`, `cd.yml`); otherwise they would share one cache key. They share the `runtime` cache with each other, which is fine: both install the same set. A cache entry can't be overwritten, so if the runtime cache is saved first, `ci.yml` restores it without the dev wheels (pytest, ruff, pip-audit) and downloads them on every run. The reverse is harmless: a full cache saved first also contains the runtime wheels.

### Code rules

- Always add type hints: every function parameter and return type, and class fields (use pydantic models for data that crosses a function boundary). It makes the code easier to read and understand. Ruff's `ANN` rules enforce this, so the lint (and the pre-commit hook) fails on a missing hint.
- Give variables clear, descriptive names: no single-letter or cryptic names (`r`, `d`, `e`, `p`, `i`). Write `result`, `data`, `error`, `price`, `index` instead.
- No `print()` anywhere in `libs/` and `scripts/`. Log through the `Logger` interface (`libs/logger`): a library function takes a `Logger` or creates a `LogxideLogger(__name__)`, a script creates one at module level like `scripts/vn_stock_latest_price_retrieval.py`. `LogxideLogger` writes to stderr. To write GitHub Actions annotations use `GithubActionsLogger(title)` (it writes the `::notice::` / `::warning::` / `::error::` commands to stdout, where the runner reads them). Ruff's `T20` rule enforces this in `libs`, `scripts` and `migrations`; only `tests/` is exempt.
- Use UPPER_CASE only for constants (fixed values such as `NO_DATA`, `UA`, `SYMBOL_RE`). Anything else, like a logger, a client or a session, is lower case. Create it inside a function or as a lower-case variable, not as an upper-case global.
- File formats: CSV for a flat list of codes (`data/hose_symbols.csv`, `out/liquid_symbols.csv`; read with `read_symbols`), JSON for typed or nested records (prices, pipeline state, the analysis output; validate with the pydantic models). Do not mix the two for the same kind of data.

### Layout

```
libs/constants.py   VN_TZ, exit codes, MIN_COVERAGE
libs/prices/   base.py (Price, PriceSource, PriceNotFoundError, helpers), dnse.py, vps.py, vndirect.py
tests/libs/prices/   test_base.py, test_dnse.py, test_vps.py, test_vndirect.py, test_live.py
libs/indicators/   base.py (`Indicators` interface), talib_engine.py (`TalibIndicators`: the only TA-Lib / numpy import; the analysis gets an engine injected, a new library = a new subclass)
libs/analysis/   models.py (the `vn_stock_analyze` output contract: AnalysisReport, SymbolResult, IndicatorResult), gates.py (coverage gate, uptrend gate, flags), scoring.py (the 24-row scoring table, curves, percentile rank), report.py (build and rank the report), summary.py (markdown table), features.py (raw features), patterns.py (#22 divergence, #23 candle patterns, #24 trendline)
tests/libs/indicators/   test_contract.py (cases every engine must pass)
libs/channel/   base.py (Channel, ChannelError, send_all, Console), telegram.py (Telegram)
tests/libs/channel/   test_base.py, test_telegram.py (mocked HTTP)
libs/llm/   base.py (LLMProvider, Completion, LLMError), openrouter.py (OpenRouter)
tests/libs/llm/   test_openrouter.py (mocked HTTP)
libs/decision/   models.py (the `Decider` and `Verdict` enums), base.py (BaseDecider, Decision), llm.py (LlmDecider), report.py (the overview and buy-call messages), jev.py (JevDecider), tabular.py (TabularDecider: logistic, LightGBM, TabICL), forecast.py (ForecastDecider: Chronos-2, TiRex-2, Kronos), outcome.py (the label: `HORIZON`, `top20_20`, `hit10_20`, `fill_outcomes`, `outcome`, `rank`), candidates.py (the day's candidates: `MIN_SCORE`, `Candidate`, `DecisionInput`, `build_input`, `write_input`, `read_input`)
tests/libs/decision/   test_candidates.py, test_report.py, test_outcome.py, test_llm.py (the LLM decider on a fake provider), test_llm_live.py (one paid call, `pytest -m live`), test_jev.py, test_jev_live.py (one paid Jev call), test_tabular.py, test_forecast.py, test_models_live.py (the four torch models on real weights, `pytest -m live`), fakes.py (a symbol, a report and a history file for the filter tests)
tests/libs/analysis/   test_models.py (example JSON in tests/data/analysis_example.json), test_gates.py, test_scoring.py, test_features.py, test_patterns.py, test_report.py, test_summary.py, fakes.py (a stub engine)
libs/logger/   base.py (Logger), logxide.py (LogxideLogger, stderr), github_actions.py (GithubActionsLogger, workflow commands on stdout)
tests/libs/logger/   test_logxide.py, test_github_actions.py
tests/migrations/   test_migrations.py (downgrade, upgrade, alembic check)
scripts/   vn_holiday.py, vn_stock_price_sync_session.py, vn_stock_dividend_history.py, vn_stock_latest_price_retrieval.py, vn_stock_daily_price_store.py, vn_stock_screen.py, vn_stock_get_history.py, vn_stock_analyze.py, vn_stock_decision_filter.py, vn_stock_llm_decision.py, vn_stock_jev_decision.py, model_decision.py, vn_stock_{logistic,lightgbm,tabicl,chronos,tirex,kronos}_decision.py, vn_stock_decision_outcome.py, pipeline_state.py, notification.py
tests/   conftest.py (Postgres fixtures: `pg_url`, `engine`), data/prices_hpg_aam.json (real DNSE history of HPG and AAM, 2026-09-15..2026-10-29, test data of the screen)
tests/scripts/   test_vn_holiday.py, test_vn_stock_price_sync_session.py, test_vn_stock_dividend_history.py, test_vn_stock_latest_price_retrieval.py, test_vn_stock_daily_price_store.py, test_vn_stock_screen.py, test_vn_stock_get_history.py, test_vn_stock_analyze.py, test_vn_stock_decision_filter.py, test_vn_stock_llm_decision.py, test_vn_stock_jev_decision.py, test_model_decisions.py, test_vn_stock_decision_outcome.py, test_pipeline_state.py, test_notification.py
```

Every source raises `PriceNotFoundError` for an invalid ticker, and DNSE for one it does not know (HTTP 400); VPS and VNDirect answer an unknown ticker with no bar. Other failures (network, HTTP 5xx) propagate as they are. `Price` rejects non-positive prices, and a negative volume.

**Adding a price source:** before it is used, compare it with the existing sources (DNSE, VPS, VNDirect) on the same symbols and sessions: `open`/`high`/`low`/`close` (adjusted, thousand VND) and `volume` (matched shares, put-through trades excluded) must be identical, because `vn_stock_prices` mixes whichever source answered and `scripts/vn_stock_screen.py` multiplies `close × volume`. Checked on 2026-10-29 for HPG, VCB and AAM over 8 sessions: the three sources were identical.

To add a source, subclass `PriceSource` in `libs/prices/`, export it in `__init__.py`, and add a matching `tests/libs/prices/test_<name>.py`.

## Future work

- [ ] **Keep the dependencies and actions current.** Add `.github/dependabot.yml` (the `uv` and `github-actions` ecosystems): the actions are pinned by SHA, so nothing updates them today. Run `pip-audit` on a weekly schedule too: it only runs on pull requests, so a new CVE in an unchanged `uv.lock` is never reported.
- [ ] **Batch the upsert before the history backfill.** `store()` in `scripts/vn_stock_daily_price_store.py` sends every row in one `INSERT ... VALUES`, and Postgres allows at most 65535 bind parameters per statement (about 8000 rows of 8 columns). A backfill of hundreds of thousands of rows fails; pass the rows as a list of dicts to `connection.execute(statement, rows)` (SQLAlchemy batches it) or chunk them.
