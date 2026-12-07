# Finance Tracker

A locally hosted personal finance tracker for an Indian household: bank accounts,
credit cards, mutual funds (Kuvera and NJ India), Zerodha stocks and alternative
investments, with portfolio analysis, capital gains tax estimates and AI advisor
chats. Everything runs on your own machine; your data stays in a local SQLite file.

Owners supported: Dhara, Yashvi, Jisha (switch with the owner selector in the app).

---

## Contents

- [Tech stack](#tech-stack)
- [Setup](#setup)
- [Running the app](#running-the-app)
- [First-time data load](#first-time-data-load)
- [Monthly workflow](#monthly-workflow)
- [Features](#features)
- [API reference](#api-reference)
- [Project structure](#project-structure)
- [Development](#development)
- [Troubleshooting (Windows)](#troubleshooting-windows)
- [Conventions](#conventions)

---

## Tech stack

| Layer      | Technology |
|------------|------------|
| Backend    | Python 3.13, FastAPI, Uvicorn, SQLAlchemy 2.x, Pydantic 2 / pydantic-settings |
| Database   | SQLite (`data/finance_tracker.db`, WAL mode) |
| Frontend   | React 19, Vite 8, Tailwind CSS 4, axios, Plotly (analysis charts) |
| AI         | Anthropic Claude (`claude-sonnet-5-5`, default) or Groq for advisor chats and rebalancing, chosen with `LLM_PROVIDER`; optional local Ollama (`llama3.2`) for transaction categorisation |
| Market data| Yahoo Finance (stock prices, Nifty 50), mfapi.in and AMFI (mutual fund NAVs) |
| Tooling    | Poetry, pytest, ruff, mypy |

---

## Setup

Requirements: Windows with PowerShell, Python 3.13, Poetry, Node.js 22 LTS (Vite 8 needs
Node 20.19+), Git. Optional: Ollama.

```powershell
# 1. Clone
git clone <your-repo-url> C:\finance_tracker\finance_tracker
cd C:\finance_tracker\finance_tracker

# 2. Install Poetry (skip if installed)
(Invoke-WebRequest -Uri https://install.python-poetry.org -UseBasicParsing).Content | python -

# 3. Backend dependencies
poetry install

# 4. Environment file
copy .env.example .env
#    then edit .env and set ANTHROPIC_API_KEY (from https://console.anthropic.com)

# 5. Seed reference data (safe to re-run)
poetry run python scripts/seed_categories.py
poetry run python scripts/seed_rules.py
poetry run python scripts/seed_corporate_actions.py

# 6. Frontend dependencies
cd frontend
npm install
cd ..
```

### `.env` settings

| Key            | Example                                   | Purpose |
|----------------|-------------------------------------------|---------|
| `DATABASE_URL` | `sqlite:///./data/finance_tracker.db`     | Database location (relative to the project root) |
| `APP_ENV`      | `development`                             | `development` echoes SQL to the console |
| `LOG_LEVEL`    | `INFO`                                    | Logging level |
| `LLM_PROVIDER` | `anthropic`                               | AI provider for the advisor chats and the Rebalance page: `anthropic` or `groq` |
| `ANTHROPIC_API_KEY` | `sk-ant-api03-...`                   | Claude Console API key (needed when `LLM_PROVIDER=anthropic`) |
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5`                    | Optional. `claude-haiku-5-5` is much cheaper |
| `GROQ_API_KEY` | `gsk_...`                                 | Only needed when `LLM_PROVIDER=groq` |
| `GROQ_MODEL`   | `openai/gpt-oss-120b`                     | Optional Groq model |
| `STOCK_AGENT_WEB_SEARCH` | `true`                          | Stock Rebalance agent researches online with Anthropic's web search (your Anthropic organisation must allow it; set `false` to skip) |
| `STOCK_AGENT_WEB_SEARCH_MAX_USES` | `5`                    | Most web searches per review (each one adds pages of results to every later request) |
| `STOCK_AGENT_CHAT_WEB_SEARCH_MAX_USES` | `2`               | Most web searches per chat answer on the Stock Rebalance page (0 = none) |

The database and tables are created automatically on first start (`init_db()`), and
new tables added by later versions are created the same way.

### AI provider

Credit usage: every request uses automatic prompt caching (`ANTHROPIC_AUTO_CACHE` in
`constants/llm.py`), so the parts an agent re-sends each round (tools, instructions,
earlier tool results and web pages) are read from cache at a fraction of the input
price. Tool results are sent as compact JSON. Token use per answer is logged
("Anthropic usage") and shown under the Stock Rebalance report. The cheapest levers are
fewer web searches (settings below) and `ANTHROPIC_MODEL=claude-haiku-5-5`.

The advisor chats and the Rebalance report use Anthropic Claude by default
(`LLM_PROVIDER=anthropic`). Create an API key at https://console.anthropic.com
(billed per use; a typical advisor question is roughly 10K input tokens), put it in
`ANTHROPIC_API_KEY`, and restart the backend. To use Groq instead, set
`LLM_PROVIDER=groq` and `GROQ_API_KEY`. The provider layer is
`finance_tracker/services/llm_client.py`.

### Optional: local categorisation model

The import pipeline falls back to a local LLM for transactions that no rule matches.
Install Ollama from https://ollama.com, then run `ollama pull llama3.2`. Without it,
those transactions are simply left uncategorised.

---

## Running the app

Two terminals, both from the project root:

```powershell
# Terminal 1: backend on http://localhost:8000 (Swagger UI at /docs)
poetry run python main.py

# Terminal 2: frontend on http://localhost:5173
cd frontend
npm run dev
```

Open http://localhost:5173. The Vite dev server proxies `/api` to the backend on port 8000.

Production build of the frontend: `npm run build` (output in `frontend/dist`).

---

## First-time data load

1. **Accounts** page: create your accounts. Imports depend on these:
   - one account per bank account / credit card (owner, institution, last 4 digits)
   - a `Kuvera` account (institution `Kuvera`) for mutual funds
   - an `NJ India Invest` account for NJ redemptions
   - a demat account (type `demat`, institution `Zerodha`) for stocks
2. **Import** page: upload bank and credit card statements (CSV, XLS/XLSX or PDF).
   The parser is detected automatically and every transaction is categorised.
3. **Mutual Funds** page:
   - Import the Kuvera transactions CSV (use an "All time" export).
   - Import the NJ India Invest XLS.
   - Click **Refresh NAV**, then refresh fund metadata (`POST /api/mf/metadata/refresh`).
4. **Stocks** page: pick the Zerodha account and import the Console tradebooks
   (Reports > Tradebook, segment Equity, CSV). Select all yearly files at once; overlaps
   are skipped.
5. **Risk profile** (used by Rebalance and the advisors): `POST /api/profile` in
   Swagger with age, risk tolerance and horizon (targets are derived if not given).
6. **Stock Analysis** or **MF Portfolio Analysis** page: click **Refresh market data**
   (first run takes a minute or two).

---

## Monthly workflow

1. Download new bank / credit card statements and upload them on **Import**.
2. Fix any wrong categories on **Bank Transactions** (corrections are learned as rules).
3. Re-import the latest Kuvera export and NJ India XLS; click **Refresh NAV**.
4. Import the latest Zerodha tradebook.
5. Click **Refresh market data** on an analysis page.
6. Record alternative-investment payouts (e.g. SpeedForce rentals).
7. Review the Dashboard, analysis pages and capital gains; ask the advisors.

All imports are duplicate-safe, so re-importing an overlapping file is harmless.

---

## Features

### Bank and credit cards

- **Statement parsers**: ICICI Bank, Axis Bank, Yes Bank, ICICI Credit Card (CSV and PDF),
  Axis Credit Card (CSV and PDF).
- **Three-layer categorisation**: regex rules per bank, then learned rules from your
  corrections, then the optional local Ollama model. Every decision is logged.
- **Bank Transactions**: filter by account, owner, date, category; correct one or many
  categories at once; bulk delete.
- **Categories**: two-level hierarchy (for example Redemption > Stock Refund) with
  types expense, income, transfer and investment.
- **Rules**: view, add and delete learned rules; see the correction log.
- **Dividends**: dividend credits from bank statements.

### Mutual funds

- **Kuvera CSV import**: duplicate-safe even for genuinely repeated transactions
  (same folio, date, type and units); holdings are rebuilt from all transactions.
- **NJ India Invest XLS import**: redemptions mapped to the right Kuvera scheme
  (`NJ_FOLIO_SCHEME_MAP` in `services/mf_import_service.py`).
- **Mutual Funds page** with tabs (`/mutual-funds?tab=<key>` opens one directly):
  - Holdings: invested, current value, P&L and XIRR, sortable columns, category,
    allocation pies, and the date of the NAVs shown.
  - Transactions: history with a date filter.
  - Investment Tracker: monthly investments (MF buys above Rs 10,000 plus alternative
    investments) against redemptions. The old `/mf-investment` link opens this tab.
  - Tax: capital gains tax for the financial year and the tax position by fund.
  - Target: asset allocation against the risk profile targets, and category targets
    inside Indian equity (Small, Mid, Large Cap, Flexi/ELSS/Focused, Sectoral) with the
    current share, gap and an editor. Multi Cap funds count a third each toward large, mid
    and small; Large & Mid Cap half each. API: `GET` / `PUT /api/profile/{owner}/category-targets`.
    Seed the agreed targets with `poetry run python scripts/seed_category_targets.py`.
- **NAV refresh** (Refresh NAV button): updates the verified AMFI NAVs that the Mutual
  Funds, MF Analysis and advisor pages all use, and the Nifty 50 benchmark (about a minute),
  then the older NAV table. It also saves each fund's NAV on 31 Jan 2018 for grandfathering.
  A fund that will not match AMFI automatically can be pinned in `SCHEME_CODE_OVERRIDES`
  (`constants/portfolio_analysis.py`); the two Motilal Oswal funds are pinned there.
- **Capital gains rules**: tax class comes from the shared category lookup (funds whose name
  shows they invest abroad are International and taxed as non-equity). Equity units bought
  before 1 Feb 2018 use grandfathered cost: higher of actual cost and the lower of the
  31 Jan 2018 NAV and the sale value.
- **Fund metadata**: AMFI code, fund house, category and asset class from mfapi.in.
- **Rebalance** (agent): Run Analysis starts a tool-calling agent (Anthropic only) that
  1. reads the targets (`get_allocation_targets`, `get_category_targets`),
  2. reads the holdings (`get_holdings`),
  3. refreshes NAVs (`refresh_fund_navs`) when the newest AMFI NAV is more than a day old,
  4. reads the FIFO tax position (`get_tax_position`),
  5. reads fund performance against the Nifty 50 (`get_fund_performance`),
  and then writes a report: fund actions with tax notes, allocation actions and an advisor
  note. While it runs the page shows each step (waiting, in progress, done, skipped) with
  what it found, Claude's summarized thinking, and an elapsed timer; Stop ends the run.
  Progress comes from `POST /api/mf/rebalance/stream` (one JSON event per line);
  `POST /api/mf/rebalance` returns only the final report. Takes three to six minutes. The
  rules are in `constants/rebalancing.py`, the agent in `services/rebalancing_agent.py`.
- **MF Analysis (advisor chat)**: holdings snapshot, FIFO capital
  gains tax position for the financial year, tax position per fund, and a chat with an
  AI investment adviser that sees all of it. A Stop button cancels an answer in progress.
- **Advisor tools** (Anthropic only): besides the summary in its prompt, the MF advisor
  can look data up while it answers. `find_fund_holdings` finds a fund by part of its
  name in every portfolio and folio, with units, invested amount, latest NAV (date and
  source, same NAV as the MF Analysis page), current value and gain. Ask, for example,
  "In which portfolio do I have Kotak Small Cap Fund, how many units, and what is it
  worth?". It names the portfolio and platform (Kuvera, NJ India) and the fund category.
  Two tools change data and are offered to the AI only when your message asks for that
  change (checked in code, not left to the AI): `set_fund_category` ("set Kotak Small Cap
  to Small Cap"; "Automatic" removes your choice) and `refresh_fund_navs` ("refresh the
  NAVs", funds only, about a minute). Each answer lists the tools it used.
  Portfolio-wide read tools: `get_holdings`, `list_fund_categories`,
  `get_allocation_targets` (asset classes) and `get_category_targets` (inside equity).
  New tools go in `finance_tracker/services/advisor_tools/`.
- **One category and NAV for each fund everywhere**: the MF Analysis page, the advisor
  summary and the tools use the same lookups. Category: your choice, then the AMFI
  category, then fund metadata, then a guess from the name
  (`services/fund_categories.py`). NAV: cached AMFI NAV, then Kuvera's last NAV, then
  stored NAV history (`services/fund_navs.py`).

### Stocks

- **Sector Allocation tab** (Stocks page): the planned allocation per sector (15 sectors,
  including GoldBEES, SilverBEES and JuniorBEES) against the current one. Targets and gaps
  are on the invested amount (quantity x average buy price); current value is shown too.
  Targets are editable on the tab (they must add up to 100%), and so is the sector of each
  stock (suggested sectors are in `constants/stock_sectors.py`). The agreed plan is saved
  at startup if none exists. API: `GET /api/stocks/sector-allocation`,
  `PUT /api/stocks/sector-targets`, `PUT /api/stocks/sector-assignments/{symbol}`.

- **Zerodha tradebook import**: several CSVs at once, duplicate-safe on
  (account, exchange, trade date, trade ID), float-noise tolerant, non-equity segments
  skipped, conflicting trades flagged, report per file.
- **External trades** (buybacks, IPO allotments, OFS, transfers): download Console >
  Reports > Tradebook with segment "Equity (external trades)" and import it the same way.
  Those rows have words instead of trade numbers (e.g. BUYBACK), so the importer gives
  each a stable id from its symbol, quantity, price and time; re-imports are still
  skipped. Buyback sales close the holding and are taxed by date: up to 30 Sep 2024 the
  gain is exempt (the company paid the tax); from 1 Oct 2024 the proceeds are dividend
  income and the cost is a capital loss. The Stock Analysis gains table shows them apart.
- **Holdings across NSE and BSE**: one holding per ISIN, whichever exchange each trade used.
- **Holdings cost matches Zerodha**: invested amounts use FIFO (a sale uses up the
  oldest shares first), and a buy and sale of the same stock on the same day are netted:
  the matched quantity is intraday and never touches older shares, only the net is a
  delivery trade. Stock Analysis uses the same rules, and shows intraday sales as
  short-term gains held for zero days.
- **Corporate actions**: splits, bonuses, ISIN changes, mergers (fractions paid in cash),
  demergers (cost split as published; one row per new company, so Vedanta's
  five-way split is four rows on one date) and symbol changes (LTIM to LTM). Seeded for Tata Steel, Bajaj Finance,
  Adani Power, RITES, VST Industries, CONCOR, eClerx, Wipro, BPCL, Redington, NMDC, Mazagon Dock, Kirloskar Pneumatic, Goodluck India, ITC Hotels, Tata Motors (TMPV / TMCV), Vedanta (VAML, VEDPOWER, VOGL, VISL), LTIMindtree (LTM),
  HDFC Bank, Tata Motors DVR and Dr. Agarwal's Eye Hospital (into AGARWALEYE)
  (`poetry run python scripts/seed_corporate_actions.py`
  adds any missing ones and rebuilds holdings). Bonus issues credit whole shares only;
  for tax the bonus shares are a nil-cost lot dated the ex-date. Bonus shares do not
  appear in Zerodha's tradebooks, so they must be recorded here. Add new ones with
  `POST /api/stocks/corporate-actions`; holdings rebuild automatically.
- **Stocks page** tabs: Holdings (P&L, XIRR per stock, sector filter), Transactions,
  Sector Allocation, Analysis (the Stock Analysis page, below) and Reinvestment Tracker
  (monthly stock purchases against money received: bank credits categorised Dividends,
  Interest and Redemption > Stock Refund). The old `/stock-analysis` and
  `/stock-reinvestment` links open the matching tab.
- **Stock Rebalance page** (agent, Anthropic only): Run review starts a tool-calling
  agent, the Indian equity portfolio strategist from your brief. Its prompt holds the
  principles and the method, never your numbers: holdings, sector targets, the portfolio
  baseline, performance, tax and cash all come from its tools, so changing a target on
  the Sector Allocation tab changes the next review.
  - Tools (`services/advisor_tools/stock_tools.py`, data in `services/stock_rebalance_data.py`):
    `get_stock_portfolio`, `get_sector_allocation` (saved targets; target amount = target %
    of the baseline, or of the market value when no baseline is saved; gap = target amount
    minus market value), `get_stock_performance` (1M to 3Y against the Nifty 50, 1-year
    volatility and drawdown, corporate actions that distort the price change),
    `get_stock_tax_position`, `get_investable_cash` (the amount you enter for the review
    and the Reinvestment Tracker's pending amount), `refresh_stock_prices` (only when prices
    are older than the last trading day) and `set_stock_sector` (chat only, when you ask).
  - Web research: Anthropic's web search tool, for results, filings, valuations and market
    news, with sources and dates. If your organisation has not enabled it, the review runs
    on tracker data alone and says so.
  - The report follows the brief's sections A to G (summary, sector dashboard, stock
    review, market trends, actions, deployment plan, risks and sources). Every figure on
    the page (values, weights, sector gaps, returns, whole-share amounts) is filled in by
    the app from the same tools, not copied from the model's text.
  - Reinvest sale proceeds now (on by default): every reduce or sell comes with a number of
    shares; the app values them at the latest price and adds the money to the deployment
    plan, which says where it goes. Turn it off to keep the proceeds as cash.
  - The progress panel shows each step, the searches and Claude's thinking; Stop ends it.
  - The chat on the right is the same agent. Data-changing tools are offered only when
    your message asks (for example "refresh prices", "move SIYSIL to Consumer sector").
  - Baseline: set it on the page (saved per owner, `stock_plan_settings`); empty means
    the current market value. Prompt and report format: `constants/stock_rebalance.py`.

### Portfolio analysis pages (Stock Analysis, MF Portfolio Analysis)

Ported from `Dhara_portfolio.py`, using the tracker's own data:

- Summary: value, invested, realised gains, XIRR, and the Nifty 50 for the same cash flows.
- Biggest movers for any period (1 day to 1 year, YTD, FY to date), by % or Rs impact,
  with an optional comparison period and a bubble chart of all positions.
- Allocation by holding, category / type and fund house.
- Holding period vs annualised return, with the Nifty 50 on the same dates.
- Mutual funds only: which fund categories trail the Nifty 50.
- Price / NAV history against your FIFO average cost and open purchases.
- Capital gains by financial year with a tax estimate, unrealised short vs long term,
  and lots turning long term soon.
- Observations, data checks (stale prices, unmatched funds, unrecorded splits) and
  a full holdings table.
- **Ask the advisor** side panel on each page: a stock advisor and a mutual fund advisor
  that see everything on the page plus your risk profile.

Market data is cached in the database (`market_series`, `market_price_history`).
Funds are matched to AMFI codes only when the NAV agrees with a NAV you transacted at.

### Alternative investments

- **SpeedForce EV**: investment terms, expected monthly rentals, payments received and
  shortfall. Record payouts with `POST /api/alt-investments/{id}/payments`.

### Tax rules used

Listed equity shares and equity funds, sales from 23 July 2024: STCG 20%, LTCG 12.5% above
Rs 1.25 lakh a financial year (shared by stocks and equity funds); earlier years use
15% / 10% above Rs 1 lakh. Debt funds bought from April 2023 are taxed at slab rate;
gold and international funds are long term after 24 months. Estimates exclude cess,
surcharge and 2018 grandfathering. They are for planning only: check with a chartered
accountant before acting.

---

## API reference

Interactive docs: http://localhost:8000/docs. Main route groups:

| Prefix                     | Purpose |
|----------------------------|---------|
| `/api/accounts`            | Accounts, institutions, owners |
| `/api/import`              | Bank / credit card statement upload, available parsers |
| `/api/transactions`        | Bank transactions, bulk correct / delete, dividends |
| `/api/categories`, `/api/rules` | Categories, learned rules, correction log |
| `/api/mf`                  | MF import (Kuvera, NJ India), holdings, transactions, NAV, metadata, investment summary, rebalance |
| `/api/mf/advisor`          | MF Analysis snapshot, advisor context, chat |
| `/api/stocks`              | Tradebook import, holdings, transactions, prices, corporate actions, holdings rebuild |
| `/api/stocks/advisor`      | Stock advisor context and chat |
| `/api/stocks/rebalance`    | Stock Rebalance agent: settings (baseline), streamed review, chat |
| `/api/stock-reinvestment`  | Monthly reinvestment summary |
| `/api/analysis`            | Market data refresh / status, Stock and MF analysis, price history |
| `/api/alt-investments`     | Alternative investments and payments |
| `/api/profile`             | Risk profile per owner |

---

## Project structure

```
finance_tracker/                 project root (pyproject.toml, main.py)
    main.py                      starts Uvicorn on port 8000
    finance_tracker/
        api/
            main.py              FastAPI app, CORS, router registration
            routers/             one router per domain (see API reference)
        constants/               prompts, tax rules, thresholds, messages
        models/                  SQLAlchemy models (one file per domain)
        parsers/                 statement and tradebook parsers, registry
        repositories/            data access helpers
        services/                business logic: imports, categorisation, NAV, XIRR,
                                 FIFO tax lots, market data, portfolio analytics,
                                 advisor chats and their tools, rebalancing
        utils/                   dates, fund classification
        ui/                      legacy Streamlit UI (superseded by the React frontend)
        config.py                settings from .env
        database.py              engine, sessions, init_db()
    frontend/
        src/pages/               one folder per area (accounts, import, transactions,
                                 mutualfunds, stocks, analysis, alternative, ...)
        src/components/          layout, advisor chat panel, analysis charts
        src/api/, src/constants/ API clients and UI constants
    scripts/                     seed_categories, seed_rules, seed_corporate_actions
    tests/                       test_models, test_parsers, test_services
    data/                        SQLite database (git-ignored)
    fix_mf_unique.py,            one-time migrations for databases created before
    fix_stock_unique.py          those fixes; safe to re-run (they do nothing if done)
```

---

## Development

```powershell
poetry run pytest                          # all tests with coverage
poetry run pytest tests/test_services -v --no-cov
poetry run ruff check .
poetry run mypy finance_tracker
cd frontend; npm run lint
```

Useful checks in Swagger:
- `GET /api/mf/advisor/context` and `GET /api/stocks/advisor/context`: the exact text the
  advisors see. Chat replies also list `tools_used`, the tools the advisor called.
- `GET /api/analysis/market-data/status`: what market data is cached.
- `POST /api/stocks/holdings/rebuild?account_id=<id>`: rebuild stock holdings and list
  warnings (for example sells without matching buys).

---

## Troubleshooting (Windows)

- **Always use `poetry run python`**: plain `python` is a different interpreter.
- **PowerShell**: use single-line commands; multi-line `python -c`, here-strings and `&&`
  fail. For anything longer, create a `.py` file and run it with `poetry run python`.
- **New routes return 404**: an old Python process is still serving port 8000.
  `Stop-Process -Name python -Force`, then check `netstat -ano | findstr :8000` and
  `taskkill /PID <pid> /F` if needed.
- **Advisor errors**: check `LLM_PROVIDER` and the matching key in `.env`, then restart the
  backend. "The 'anthropic' package is not installed" means run `poetry add anthropic`.
  An Anthropic key must be a Console API key (`sk-ant-api03-...`); Claude.ai subscription
  tokens are not accepted. On Groq's free tier the advisor context (about 9K tokens) can
  exceed the 8K tokens-per-minute limit ("Request too large"); use Anthropic instead.
- **Analysis pages show no prices**: click **Refresh market data**; check Data checks for
  funds that did not match an AMFI code (fix with `SCHEME_CODE_OVERRIDES` in
  `constants/portfolio_analysis.py`) and tickers Yahoo did not find (`TICKER_OVERRIDES`).
- **Stock quantities look wrong**: a split, bonus or merger is probably missing; see the
  Yahoo split notes under Data checks and add it with `POST /api/stocks/corporate-actions`.
- **Back up before big changes**: copy `data\finance_tracker.db` (stop the backend first).

---

## Conventions

- OOP / SOLID; literals live in `finance_tracker/constants/`.
- No emojis or icons in code, comments or UI.
- One commit per feature:

```
feat: add HDFC bank statement parser
fix: handle missing date in ICICI CSV
refactor: extract base parser interface
chore: bump sqlalchemy
docs: update setup instructions
```
