# Due Diligence Copilot

![CI](https://github.com/Rubhesh-Subramanian/due-diligence-copilot/actions/workflows/ci.yml/badge.svg)

**Live demo:** _add your Render URL here after deploying (see below)_

Type in any UK company and get a risk report in seconds. The app pulls the official Companies House register, extracts figures from the filed accounts, runs auditable risk checks, and writes a summary in which every claim links to its source.

![Report for a fictional demo company](docs/screenshot.png)

**Stack:** Python · FastAPI · httpx · Companies House Public Data and Document APIs · iXBRL parsing · Anthropic / OpenAI APIs · SQLite · Docker · Render · pytest · GitHub Actions

## Who it's for
Credit, procurement, onboarding and compliance teams check counterparties every day. Before extending credit to a customer or signing a supplier, they ask the same questions: is the company filing on time, is it solvent, are the directors stable, who has security over its assets? This tool answers those questions in one screen.

## How it works
```
company number ─► Companies House API ──► facts ──► risk rules ──► flags [F1..] ─┐
                  profile, officers,      (+ iXBRL                                  ├─► AI summary ─► verify citations ─► report
                  filings, charges,        financials)          sources [S1..] ─────┘   (or template)   (append any omitted
                  filed accounts                                                                          high-risk flags)
```

## Key design decision: rules decide, AI explains
In due diligence, a risk assessment has to be **repeatable and auditable**. If you run the same company twice, you must get the same flags, and each one has to point to evidence. So:
- **Plain rules raise the flags.** They read register data: overdue accounts, net liabilities, consecutive losses, cash more than halved, 3+ officer resignations in 24 months, repeated registered-office moves, young company, outstanding charges.
- **The LLM only writes the narrative.** It sees only the extracted facts and flags, never raw web content, and must cite `[F#]` and `[S#]`.
- **The output is checked.** Citations to IDs that don't exist are reported. Any high-severity flag the model leaves out is appended automatically, so a well-written summary can never hide a serious risk.

## Production features
| Feature | Why |
|---|---|
| **Response caching** | Repeat lookups don't spend the Companies House rate limit |
| **Retry with backoff** on 429/5xx, honouring `Retry-After` | The API stays usable under load |
| **Graceful fallback** | If the LLM is down or not configured, a template writer produces the report; it never errors |
| **Daily LLM cap** (`DAILY_LLM_CAP`) | A public demo can't run up an API bill |
| **Cost and latency log** | Each report records tokens, estimated cost, latency and API calls; `/api/stats` summarises them |
| **Demo mode** | Two fictional companies (`DEMO0001`, `DEMO0002`) are served through the *same* client code, so the site and the tests work without any keys |
| **Data minimisation** | Officer names are used only to count appointments and resignations, and nothing is stored |

## Run it locally
```bash
pip install -e ".[dev,anthropic]"
uvicorn ddcopilot.app:app --reload        # open http://localhost:8000 and search "demo"
```
To use real data:
1. Get a free API key: register on the [Companies House Developer Hub](https://developer.company-information.service.gov.uk/), create an application and add a REST API key.
2. Set the keys:
   ```bash
   export CH_API_KEY=your-key
   export LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=...   # optional: AI-written summaries
   ```

## Deploy free on Render
1. Sign in to [render.com](https://render.com) with your GitHub account.
2. Click **New > Blueprint** and choose this repository. Render reads `render.yaml` and builds the Docker image.
3. Add `CH_API_KEY`, and optionally `LLM_PROVIDER` and `ANTHROPIC_API_KEY`, in the dashboard. Leave them empty to run in demo mode.
4. Copy your `https://….onrender.com` URL into the **Live demo** line at the top of this README.

On Render's free plan, the app sleeps when idle, so the first visit after a break takes a few seconds to load.

## API
| Endpoint | Returns |
|---|---|
| `GET /api/search?q=` | Matching companies |
| `GET /api/report/{number}` | Rating, flags, financials, narrative, sources, cost and latency |
| `GET /api/stats` | Report count, total and average cost, latency |
| `GET /api/health` | Mode and LLM provider |

## Back-test
`scripts/backtest.py` measures whether the warning signs actually precede failure. It takes a labelled list of failed and active companies, **excludes status-based flags** (a liquidation status would give the answer away), and reports precision and recall. The script's docstring explains how to build the list from Companies House advanced search, and its limitations.

## Tests
`pytest -q` (20 tests) runs offline against the demo companies and covers:
- Basic auth, retry and give-up, and caching
- iXBRL financial extraction and every risk rule, including back-test mode
- Citation verification, appending omitted high-risk flags, LLM failure fallback and the daily cap
- Cost logging, and the API end to end, including error cases

CI also builds the Docker image and smoke-tests a real report from the running container.

## Limitations
- Register data shows what a company has *filed*, not how it's trading today. Small companies file abbreviated accounts, and some only as PDFs (these are reported as a data gap).
- The thresholds (24 months, 3 resignations, 50% cash fall) are sensible defaults, not calibrated. The back-test is how to tune them.
- This is a screening tool, not credit advice.

## What I'd do next
- Add persons with significant control, and flag circular ownership
- Watchlists: re-check saved companies daily and alert on new flags
- Calibrate the thresholds with the back-test on a few thousand companies

*Data: Companies House public register, Crown copyright, Open Government Licence v3.0.*
