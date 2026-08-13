"""Explanation generation, grounded in simulation output.

Two modes, both real:

* deterministic - composes a narrative directly from the fact pack by ranking
  cost deltas, naming the dominant cause, stating the trade-off and the
  probability of improvement.  Always available, no API key, no network.
* llm - when a provider is configured, the same fact pack (and nothing else) is
  sent to the model.  The reply is then screened: any number it mentions that
  the simulation did not produce causes a fall back to the deterministic text.

The AI never sees the raw network or invents figures; it only rephrases facts.
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.factpack import COST_LABELS, METRIC_LABELS, RATE_METRICS, collect_allowed_numbers
from app.ai.provider import LLMError, get_provider
from app.config import settings
from app.logging_conf import get_logger

log = get_logger(__name__)

SYSTEM_PROMPT = """You are a logistics analyst explaining the result of a Monte Carlo simulation to a business owner.

ABSOLUTE RULES:
- Use ONLY the numbers in the JSON provided. Never estimate, extrapolate or invent a figure.
- Never introduce a number that is not present in the JSON.
- Do not describe the simulation method, Monte Carlo, or your own reasoning process.
- Do not use the word "confidence". Uncertainty here is Monte Carlo sampling error only.
- Write 3 short paragraphs, plain business English, no bullet lists, no markdown headers.
- Explain WHY the outcome happened by naming the cost components that moved most.
- State the main risk honestly, including how often it occurred in the simulated futures.
"""


def _fmt_money(v: float, currency: str) -> str:
    symbol = {"BDT": "Tk", "USD": "$", "EUR": "EUR ", "GBP": "GBP "}.get(currency, f"{currency} ")
    a = abs(v)
    if a >= 1_000_000_000:
        return f"{symbol}{v / 1_000_000_000:.2f}B"
    if a >= 1_000_000:
        return f"{symbol}{v / 1_000_000:.2f}M"
    if a >= 1_000:
        return f"{symbol}{v / 1_000:.0f}K"
    return f"{symbol}{v:,.0f}"


def _fmt_metric(key: str, value: float, currency: str) -> str:
    if key in RATE_METRICS:
        return f"{value * 100:.1f}%"
    if key == "average_delivery_time":
        return f"{value:.1f}h"
    return _fmt_money(value, currency)


def build_deterministic_explanation(facts: dict[str, Any], question: str = "") -> str:
    """Compose a real explanation from the simulation facts."""
    cur = facts.get("currency", "USD")
    runs = facts.get("runs", 0)
    outcome = facts.get("outcome", {})
    comparison = facts.get("comparison")
    paragraphs: list[str] = []

    # --- Paragraph 1: the headline outcome -------------------------------
    if comparison:
        metrics = comparison.get("metrics", {})
        cost = metrics.get("total_cost", {})
        profit = metrics.get("profit", {})
        verdict = "better" if profit.get("improved") else "worse"
        p1 = (
            f"Across {runs:,} simulated futures, this decision came out {verdict} "
            f"than the current network. Annual cost moves from "
            f"{_fmt_money(cost.get('baseline', 0), cur)} to "
            f"{_fmt_money(cost.get('proposed', 0), cur)} "
            f"({cost.get('delta_pct', 0):+.1f}%), and annual profit from "
            f"{_fmt_money(profit.get('baseline', 0), cur)} to "
            f"{_fmt_money(profit.get('proposed', 0), cur)} "
            f"({profit.get('delta_pct', 0):+.1f}%). "
            f"Profit improved in "
            f"{comparison.get('probability_profit_improves', 0) * 100:.0f}% of the paired futures."
        )
    else:
        p1 = (
            f"Across {runs:,} simulated futures this network produces an expected annual "
            f"profit of {_fmt_money(outcome.get('profit', 0), cur)} on "
            f"{_fmt_money(outcome.get('revenue', 0), cur)} of revenue, with an average "
            f"delivery time of {outcome.get('average_delivery_time', 0):.1f} hours and "
            f"{outcome.get('late_delivery_rate', 0) * 100:.1f}% of deliveries arriving late."
        )
    paragraphs.append(p1)

    # --- Paragraph 2: why, from the cost components ----------------------
    drivers = facts.get("cost_drivers", [])
    if drivers:
        top = [d for d in drivers if abs(d["delta"]) > 1e-6][:3]
        if top:
            savers = [d for d in top if d["delta"] < 0]
            adders = [d for d in top if d["delta"] > 0]
            bits: list[str] = []
            if savers:
                bits.append(
                    "the biggest saving comes from "
                    + ", ".join(
                        f"{d['label']} costs falling by {_fmt_money(abs(d['delta']), cur)}"
                        for d in savers
                    )
                )
            if adders:
                bits.append(
                    "this is partly offset by "
                    + ", ".join(
                        f"{d['label']} costs rising by {_fmt_money(d['delta'], cur)}"
                        for d in adders
                    )
                )
            p2 = "Breaking the change down, " + "; and ".join(bits) + "."
            svc = (comparison or {}).get("metrics", {}).get("late_delivery_rate")
            if svc:
                p2 += (
                    f" On service, late deliveries move from "
                    f"{svc['baseline'] * 100:.1f}% to {svc['proposed'] * 100:.1f}% "
                    f"({svc['delta_pct']:+.1f}%)."
                )
            paragraphs.append(p2)
    else:
        cost_parts = [
            (k, v) for k, v in outcome.items() if k.startswith("cost_") and isinstance(v, (int, float))
        ]
        if cost_parts:
            biggest = max(cost_parts, key=lambda kv: kv[1])
            paragraphs.append(
                f"The largest single cost component is "
                f"{COST_LABELS.get(biggest[0], biggest[0])} at "
                f"{_fmt_money(biggest[1], cur)} per year."
            )

    # --- Paragraph 3: risk, grounded in observed frequencies --------------
    risk = facts.get("risk", {})
    spread = facts.get("spread", {})
    risk_bits: list[str] = []
    prob_loss = facts.get("probability_of_loss", 0.0)
    if prob_loss > 0:
        risk_bits.append(f"the network loses money in {prob_loss * 100:.1f}% of futures")
    warnings = risk.get("warnings", [])
    for w in warnings[:2]:
        if w.get("title") != "Loss-making futures":
            risk_bits.append(w["detail"].rstrip("."). lower())
    top_driver = (risk.get("top_drivers") or [None])[0]
    if top_driver:
        risk_bits.append(
            f"{top_driver['label'].lower()} is the single biggest source of variation, "
            f"swinging annual profit by about {_fmt_money(top_driver['impact'], cur)}"
        )

    p3 = (
        f"Outcomes vary: profit lands between "
        f"{_fmt_money(spread.get('profit_p10', 0), cur)} and "
        f"{_fmt_money(spread.get('profit_p90', 0), cur)} in the middle 80% of futures. "
    )
    if risk_bits:
        p3 += "The things to watch are that " + "; ".join(risk_bits) + "."
    paragraphs.append(p3)

    return "\n\n".join(paragraphs)


_NUMBER_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _extract_numbers(text: str) -> list[float]:
    out: list[float] = []
    for m in _NUMBER_RE.finditer(text):
        raw = m.group(0).replace(",", "").rstrip(".")
        if not raw or raw == "-":
            continue
        try:
            out.append(float(raw))
        except ValueError:
            continue
    return out


def _is_number_supported(value: float, allowed: set[float]) -> bool:
    """Allow a number if it matches a fact, or a plain rounding of one.

    Prose legitimately says "14%" for 0.1432 or "3.6M" for 3,612,004, so we
    accept scaled and rounded forms of real facts, but nothing else.
    """
    if abs(value) < 1e-9:
        return True
    for base in allowed:
        if abs(base) < 1e-12:
            continue
        for scale in (1.0, 0.01, 100.0, 1e-3, 1e-6, 1e-9, 1e3, 1e6, 1e9):
            for cand in (base, abs(base)):
                target = cand * scale
                if abs(target) < 1e-12:
                    continue
                if abs(value - target) <= max(abs(target) * 0.02, 0.05):
                    return True
    return False


def verify_llm_text(text: str, facts: dict[str, Any]) -> tuple[bool, list[float]]:
    """Reject prose that cites numbers the simulation never produced."""
    allowed = collect_allowed_numbers(facts)
    # Small integers are ordinary prose ("three warehouses", "80%").
    allowed |= {float(i) for i in range(0, 101)}
    bad = [v for v in _extract_numbers(text) if not _is_number_supported(v, allowed)]
    return (not bad), bad


async def explain(
    facts: dict[str, Any], question: str = "Why did this perform better?"
) -> tuple[str, str, str]:
    """Return (text, mode, mode_detail)."""
    deterministic = build_deterministic_explanation(facts, question)

    if not settings.llm_enabled:
        return deterministic, "deterministic", "No LLM provider configured; using the built-in explainer."

    provider = get_provider()
    if provider is None:
        return deterministic, "deterministic", "No LLM provider available."

    import json

    user_prompt = (
        f"Question from the business owner: {question}\n\n"
        f"Simulation results (the ONLY numbers you may use):\n"
        f"{json.dumps(facts, indent=2, default=str)[:14000]}"
    )
    try:
        text = await provider.complete(SYSTEM_PROMPT, user_prompt)
    except LLMError as exc:
        log.warning("LLM explanation failed: %s", exc)
        return deterministic, "llm_fallback", f"LLM call failed ({exc}); used the built-in explainer."

    text = (text or "").strip()
    if len(text) < 40:
        return deterministic, "llm_fallback", "LLM returned an empty answer; used the built-in explainer."

    ok, bad = verify_llm_text(text, facts)
    if not ok:
        log.warning("Rejected LLM explanation citing unverified numbers: %s", bad[:5])
        return (
            deterministic,
            "llm_fallback",
            "The model cited figures the simulation did not produce, so the verified "
            "built-in explanation is shown instead.",
        )
    return text, "llm", f"Generated by {settings.llm_model}, every figure checked against the simulation."
