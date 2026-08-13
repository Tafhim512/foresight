# Foresight — Logistics Decision Simulation Platform

Turn a business decision into **thousands of simulated years** of operation and see,
with honest uncertainty, what would actually happen. Ask it in plain words
(*"what if I open a warehouse in Gazipur?"*), and the platform simulates the
decision, compares it to today, shows the risks, and explains the result — every
number traced back to the simulation engine, never invented.

> **Demo data notice.** The bundled business, **Nova Distribution**, is **fictional
> and generated deterministically**. It is always flagged `is_demo = true` and
> labelled **"DEMO DATA"** in the UI. The platform contains **no real customer
> data** and makes **no real-world claims**.

---

## Why this exists

A logistics manager knows the decision (*add a warehouse, add vehicles, raise
prices*) but not the outcome: cost, service, delivery time, and the things that
go wrong. Spreadsheets give one deterministic guess; reality is stochastic
(demand swings, supplier disruptions, fuel shocks). This platform runs the
decision as a **Monte Carlo simulation** — tens of thousands of possible futures —
and reports the distribution, not a single lucky draw.

## The honesty contract (the core design constraint)

The brief was explicit and this codebase enforces it:

1. **No real data required.** A fictional demo business is provided so the
   product is usable instantly.
2. **The simulation engine is the single source of truth.** Every metric the UI
   shows comes from simulated runs. Nothing is hardcoded toward a predetermined
   answer.
3. **Natural language is interpreted, not executed blindly.** Free text is parsed
   by a **deterministic rule-based interpreter** into a bounded set of validated
   change objects. Untrusted text can never reach the engine in an unsafe form
   because the vocabulary is a fixed, typed schema.
4. **AI explains, it does not invent.** Explanations are built from a fact pack
   derived solely from simulation results. When an LLM is used, any number it
   cites that the simulation did not produce causes an automatic **fallback** to
   the built-in explainer.
5. **Uncertainty is reported honestly.** We report *Monte Carlo sampling error*
   (2 × standard error), never a misleading "confidence interval" about the real
   world. Risk findings state the **share of futures** in which they occurred.

---

## Architecture

```
frontend/            Next.js 15 (App Router, React 19, Tailwind, Recharts)
  └─ Decide, Signals, My Decisions, My Data, Agents, Simulation
  └─ Self-contained SVG map of Bangladesh (no external tiles / API key)

backend/             FastAPI + SQLAlchemy + NumPy
  ├─ sim/           Pure simulation (no framework deps, fully unit-tested)
  │   ├─ engine.py      Vectorised daily logistics model + independent
  │   │                 scalar reference engine used to validate it
  │   ├─ network.py     Assignment, fleet allocation, distance binning
  │   ├─ montecarlo.py Monte Carlo orchestration (common random numbers)
  │   ├─ risk.py        Tornado charts, disruption + threshold analysis
  │   └─ stats.py       Distributions, percentiles, probabilities
  ├─ ai/            Deterministic NL interpreter + gazetteer + grounded explainer
  ├─ agents/        Operations & Finance agents (propose → simulate → rank)
  ├─ decide/        Verdict engine, alternatives, assumption sweeps, break-even
  │                 boundaries, signals — the decision product
  ├─ jobs/          Background simulation + analysis runners (in-process pool)
  └─ data/          Resilient CSV import with header auto-mapping
```

**Why the engine is split from the web layer:** `app/sim` has no FastAPI or
SQLAlchemy imports. That separation is what makes the correctness gate tests
possible and the model auditable.

---

## Run it locally

### Backend (Terminal 1)
```bash
cd backend
python -m venv .venv && .venv\Scripts\activate      # or: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                  # optional; LLM is optional
uvicorn app.main:app --reload --port 8000
```
On first boot the API seeds the **Nova Distribution** demo business automatically.
Open `http://localhost:8000/docs` for the interactive API.

### Frontend (Terminal 2)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` → the dashboard. Select the demo business (or click
**Load Nova Distribution demo**), then **▶ Live demo** to watch the Gazipur
what-if run end-to-end.

### Try the flagship question
1. Dashboard → **▶ Live demo** (or Builder → type *"open a warehouse in Gazipur
   with 25,000 units capacity"* → **Interpret** → **Create scenario & simulate**).
2. Watch live progress; results land in ~10–30 s (2,000 futures).
3. See profit / cost / delivery / late-delivery vs the current network, a profit
   histogram, a cost-movement chart, and a Bangladesh map.
4. Open **What could go wrong** for the risk view.
5. Ask **"Why is this better?"** — the explanation is grounded in the results
   (and, if configured, refined by an LLM that is numeral-checked).

---

## Enabling the optional LLM (Inception / Mercury 2)

The product is fully functional **without** an LLM. When one is configured it is
a quality upgrade to the natural-language explanation only.

```bash
# backend/.env
LLM_PROVIDER=openai_compatible
LLM_API_KEY=sk-...
LLM_BASE_URL=https://api.inceptionlabs.ai/v1
LLM_MODEL=mercury-2
LLM_TEMPERATURE=0.75     # Inception Mercury requires temperature in [0.5, 1.0]
```

Any OpenAI-compatible endpoint works (`openai`, `openrouter`, `groq`, local
`llama.cpp`). If the key is missing or the call fails, the app silently uses the
built-in deterministic explainer — there is no hard dependency.

---

## What "simulate" actually models

A discrete-daily stochastic logistics network, vectorised across Monte Carlo runs:
per day it samples **customer demand** (run-level regime × seasonality × weekday ×
per-customer noise), receives **supplier deliveries** (lead-time pipeline, blocked
during disruptions), ships what stock allows (**stockout = lost sale + penalty**),
dispatches what the **fleet allows** (volume → vehicle-days; shortfall = backlog,
delivered late), derives **delivery times** from real road distance, speed and
traffic, and accrues **costs** (transport, fleet fixed, warehouse opex, holding,
stockout, late penalty) and **revenue**. Outcomes are annualised so runs of
different horizons stay comparable.

All model assumptions live in one auditable place (`app/sim/types.py`,
`SimParams`) so they can be reviewed and, if real data ever exists, calibrated.

### Calibration
The demo is tuned so the baseline is a *plausible business with a real problem* —
its primary Dhaka DC is space-constrained and runs near 100% throughput while
serving a northern corridor that is ~34% of demand. Opening a Gazipur DC is then
genuinely beneficial (validated: **+20% profit, −2% cost, −28% late deliveries**
on a 2,000-future run; the benefit was verified to hold across multiple random
seeds in the test suite). If a calibration ever fails, the fix is the demo data
or the documented assumptions — **never the simulation results.**

---

## API surface (selected)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/demo/reset` | Load / recreate the fictional demo |
| POST | `/api/ai/interpret` | Plain text → validated scenario changes |
| POST | `/api/scenarios` | Save a scenario |
| POST | `/api/runs` | Queue a Monte Carlo run (background) |
| GET | `/api/runs/{id}/status` | Poll progress |
| GET | `/api/runs/{id}/results` | Aggregated statistics |
| POST | `/api/ai/explain` | Grounded explanation of a result |
| POST | `/api/agents/propose` | Agents propose + simulate changes |
| GET | `/api/health` | Liveness + feature status |

---

## Testing & verification

```bash
cd backend && pytest -q
```
- **55 tests pass.** Including:
  - A **correctness gate** for the engine (conservation of units, cost-component
    summation, inventory never negative / over capacity, stockout behaviour,
    determinism) and a check that the fast vectorised engine agrees with an
    **independent scalar per-customer reference implementation** within 3%.
  - The **demo calibration gate** (baseline within plausible bounds; the Gazipur
    scenario improves outcomes on every tested seed).
  - The **Monte Carlo benchmark**: 10,000 futures of the demo network complete in
    **~27 s** on a laptop (4 workers), proving the "thousands of simulated years"
    requirement is met in practice.
  - The **decision-analysis pipeline** (verdict rule, alternatives, assumption
    sensitivity sweeps, break-even boundaries) is exercised end-to-end through the
    API, and the proactive **signals** detector is checked against the demo network.

Frontend: `cd frontend && npx tsc --noEmit && npm run build`.

---

## How it satisfies the brief's success criteria

| # | Criterion | Where |
| --- | --- | --- |
| 1 | Understandable dashboard on open | `frontend/src/app/dashboard` |
| 2 | Describe a decision in plain words | Decide + `ai/interpreter.py` |
| 3 | Decision recognised as a real network change | typed change schema, validated |
| 4 | Visual representation of the change | Decide verdict view + `BDMap` SVG |
| 5 | Monte Carlo over thousands of years | `sim/montecarlo.py` (10k futures in ~27s) |
| 6 | Live progress | analysis status polling |
| 7 | Clear results + a verdict | `decide/verdict.py` + Decide result view |
| 8 | Compared to current state | baseline paired comparison |
| 9 | Risks ("what could go wrong") | `sim/risk.py` + Risk view |
| 10 | "Why?" grounded in real results | `ai/factpack.py` + numeral-checked explainer |
| 11 | Proactive decisions + works with no real data | Signals + Nova Distribution demo |

---

## Security notes
- Uploaded CSV is parsed with the standard library against a strict column
  allowlist; content is **never executed or evaluated**.
- Scenario changes are validated against a fixed schema; impossible scenarios
  (closing the last warehouse, renaming a non-existent site) are rejected at
  creation time, not at simulation time.
- The NL interpreter only places warehouses at a **closed gazetteer** of known
  coordinates — it never guesses a location.
- The LLM never sees the raw network and is constrained to rephrase facts from
  the verified fact pack.

---

## Status
Single-process, single-tenant, SQLite, in-process job pool — runs the whole
product locally with no external services. The job-runner seam (`jobs/runner.py →
dispatch_run`) is the single place to swap in a distributed backend (Celery /
Ray) later without touching the engine or API.
