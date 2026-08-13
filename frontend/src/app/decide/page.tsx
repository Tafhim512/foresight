"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, UUID } from "@/lib/api";
import { useApp } from "@/lib/store";
import { CHANGE_LABELS } from "@/lib/changes";
import { formatMoney, formatHours, formatPercent } from "@/lib/format";

type Step = "describe" | "review" | "running" | "done";

const EXAMPLES = [
  "Should I open a warehouse in Gazipur?",
  "What if demand increases 30%?",
  "Should I add 10 delivery vehicles?",
  "What happens if fuel costs rise 20%?",
  "What if I move 30% of my inventory?",
];

function fmtMoney(v: number, currency: string): string {
  return formatMoney(v, { currency });
}
function fmtPct(v: number): string {
  return `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
}

export default function DecidePage() {
  const { currentBusinessId, businesses, setCurrentBusiness, refresh } = useApp();
  const [step, setStep] = useState<Step>("describe");
  const [question, setQuestion] = useState("");
  const [locations, setLocations] = useState<string[]>([]);
  const [currency, setCurrency] = useState("USD");

  const [interpreted, setInterpreted] = useState<any>(null);
  const [assumptions, setAssumptions] = useState<any[]>([]);
  const [readiness, setReadiness] = useState<any>(null);
  const [changeText, setChangeText] = useState<string[]>([]);

  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [status, setStatus] = useState<any>(null);
  const [analysis, setAnalysis] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Auto-select the demo business so the user is never stuck on "select a business".
  useEffect(() => {
    if (!currentBusinessId && businesses.length) {
      const demo = businesses.find((b) => b.is_demo) || businesses[0];
      setCurrentBusiness(demo.id);
    }
  }, [currentBusinessId, businesses, setCurrentBusiness]);

  useEffect(() => {
    if (!currentBusinessId) return;
    api
      .getNetwork(currentBusinessId)
      .then((n) => {
        if (n.business?.currency) setCurrency(n.business.currency);
      })
      .catch(() => {});
    api.locations().then((r) => setLocations(r.locations || [])).catch(() => {});
  }, [currentBusinessId]);

  async function interpret() {
    if (!currentBusinessId) {
      // Fall back to the demo business instead of dead-ending.
      const demo = businesses.find((b) => b.is_demo) || businesses[0];
      if (demo) {
        setCurrentBusiness(demo.id);
      } else {
        setError("No business is loaded. Loading the demo business…");
        try {
          await refresh();
          const d = (await api.resetDemo());
          await refresh();
          setCurrentBusiness(d.id);
        } catch {
          setError("Could not load a business. Please select one from the sidebar.");
          return;
        }
      }
    }
    if (!question.trim()) return;
    setError(null);
    setBusy(true);
    const bid = currentBusinessId;
    if (!bid) {
      setError("No business selected. Please choose one from the sidebar.");
      setBusy(false);
      return;
    }
    try {
      const interp = await api.interpret({
        business_id: bid,
        text: question,
      });
      if (!interp.understood || !interp.changes.length) {
        // Recoverable: keep the user on the describe screen with examples.
        setError(
          interp.summary ||
            "We couldn't turn that into a testable decision. Try one of the examples below — or rephrase it as a clear action (open / add / increase / close)."
        );
        setBusy(false);
        return;
      }
      setInterpreted(interp);
      // Move straight to the assumption/review step.
      const prep = await api.prepareDecision({
        business_id: bid,
        question,
        decision_kind: "network_change",
        changes: interp.changes,
      });
      setAssumptions(prep.assumptions);
      setReadiness(prep.readiness);
      setChangeText(prep.change_text || []);
      setStep("review");
    } catch (e: any) {
      setError(e?.message || "Failed to interpret");
    } finally {
      setBusy(false);
    }
  }

  function editAssumptionValue(key: string, value: number) {
    setAssumptions((prev) => prev.map((a) => (a.key === key ? { ...a, value } : a)));
  }

  async function runAnalysis() {
    const bid = currentBusinessId;
    if (!bid || !interpreted) return;
    setError(null);
    setBusy(true);
    setStep("running");
    try {
      const r = await api.analyzeDecision({
        business_id: bid,
        question,
        title: question || changeText.join(", "),
        decision_kind: "network_change",
        changes: interpreted.changes,
        assumptions,
      });
      setAnalysisId(r.analysis_id);
    } catch (e: any) {
      setError(e?.message || "Failed to start analysis");
      setStep("review");
      setBusy(false);
    }
  }

  useEffect(() => {
    if (step !== "running" || !analysisId) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const s = await api.analysisStatus(analysisId);
        setStatus(s);
        if (s.status === "completed") {
          const full = await api.getAnalysis(analysisId);
          setAnalysis(full);
          setStep("done");
          clearInterval(timer);
        } else if (s.status === "failed") {
          setError(s.error || "Analysis failed");
          setStep("review");
          clearInterval(timer);
        }
      } catch {
        /* ignore */
      }
      if (cancelled) clearInterval(timer);
    }, 700);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [step, analysisId]);

  if (!currentBusinessId) {
    return (
      <div className="p-8">
        <div className="card max-w-md">
          <h1 className="text-xl font-semibold">Loading your business…</h1>
          <p className="muted mt-2 text-sm">If this hangs, select or reset the demo business from the sidebar.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl p-6">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold">What are you deciding?</h1>
        <p className="muted text-sm">
          Test important business decisions against thousands of possible futures before committing real
          money. Describe it in plain words — Foresight does the rest.
        </p>
      </div>

      <Stepper step={step} />

      {error && (
        <div className="my-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-300">
          {error}
        </div>
      )}

      {step === "describe" && (
        <div className="card space-y-4">
          <div className="label">Your decision</div>
          <textarea
            className="input"
            rows={3}
            placeholder="e.g. Should I open a warehouse in Gazipur to serve growing northern demand?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                className="chip"
                disabled={busy}
                onClick={() => {
                  setQuestion(ex);
                  setStep("describe");
                  // Auto-run the example so the user sees results immediately.
                  setTimeout(() => interpret(), 0);
                }}
              >
                {ex}
              </button>
            ))}
          </div>
          <div className="flex justify-end">
            <button
              className="btn btn-primary"
              disabled={busy || !question.trim()}
              onClick={interpret}
            >
              {busy ? "Interpreting…" : "Understand my decision →"}
            </button>
          </div>
        </div>
      )}

      {step === "review" && (
        <ReviewStep
          question={question}
          changeText={changeText}
          interpreted={interpreted}
          readiness={readiness}
          assumptions={assumptions}
          onEdit={editAssumptionValue}
          onBack={() => setStep("describe")}
          onRun={runAnalysis}
          busy={busy}
          currency={currency}
        />
      )}

      {step === "running" && (
        <div className="card p-8 text-center">
          <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-2 border-[var(--border)] border-t-[var(--accent)]" />
          <div className="font-medium">Simulating thousands of futures…</div>
          <div className="muted text-sm">
            {status ? `${Math.round((status.progress || 0) * 100)}% complete` : "Starting…"}
          </div>
          <div className="muted mt-2 text-xs">{status?.stage}</div>
        </div>
      )}

      {step === "done" && analysis && (
        <ResultView
          analysis={analysis}
          currency={currency}
          onReset={() => {
            setQuestion("");
            setInterpreted(null);
            setAnalysis(null);
            setStep("describe");
          }}
        />
      )}
    </div>
  );
}

function Stepper({ step }: { step: Step }) {
  const steps = ["describe", "review", "running", "done"];
  const labels = ["Describe", "Review assumptions", "Simulate", "Verdict"];
  const idx = steps.indexOf(step);
  return (
    <div className="mb-6 flex items-center gap-2 text-xs">
      {labels.map((l, i) => (
        <div key={l} className="flex items-center gap-2">
          <span
            className={`rounded-full px-2 py-0.5 ${i <= idx ? "bg-[var(--accent)] text-black" : "bg-[var(--panel-2)] muted"}`}
          >
            {i + 1}
          </span>
          <span className={i <= idx ? "text-[var(--text)]" : "muted"}>{l}</span>
          {i < labels.length - 1 && <span className="muted">→</span>}
        </div>
      ))}
    </div>
  );
}

function ReviewStep(props: any) {
  const r = props.readiness || {};
  const editable = (props.assumptions || []).filter((a: any) => a.editable);
  return (
    <div className="space-y-5">
      <div className="card">
        <div className="text-sm font-medium">{props.question || "(no question entered)"}</div>
        <div className="mt-2 text-sm muted">Foresight understood your decision as:</div>
        <ul className="mt-2 space-y-1">
          {(props.changeText || []).map((ct: string, i: number) => (
            <li key={i} className="flex items-center gap-2 text-sm">
              <span className="chip">change</span>
              {ct}
            </li>
          ))}
        </ul>
        {props.interpreted?.warnings?.length > 0 && (
          <div className="mt-3 rounded-lg p-3 text-xs" style={{ background: "#2a2410", color: "var(--warn)" }}>
            {props.interpreted.warnings.map((w: string, i: number) => (
              <div key={i}>⚠ {w}</div>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        <div className="mb-2 flex items-center justify-between">
          <div className="font-medium">Data readiness</div>
          <div className="text-2xl font-semibold tabular-nums">
            {Math.round(r.score ?? 0)}
            <span className="muted text-base">/100</span>
          </div>
        </div>
        <div className="h-2 w-full overflow-hidden rounded bg-[var(--panel-2)]">
          <div className="h-full bg-[var(--accent)]" style={{ width: `${r.score ?? 0}%` }} />
        </div>
        <div className="mt-2 flex flex-wrap gap-3 text-xs muted">
          <span>Known/estimated: {Math.round(r.known_pct ?? 0)}%</span>
          <span>Assumed: {Math.round(r.assumed_pct ?? 0)}%</span>
          <span>Unknown: {Math.round(r.unknown_pct ?? 0)}%</span>
        </div>
        {(r.findings || []).map((f: string, i: number) => (
          <div key={i} className="mt-2 rounded border border-[var(--border)] bg-[var(--panel-2)] p-2 text-xs">
            {f}
          </div>
        ))}
        {r.can_run === false && (
          <div className="mt-2 rounded border border-red-500/40 bg-red-500/10 p-2 text-xs text-red-300">
            The simulation cannot run until the missing inputs above are supplied.
          </div>
        )}
      </div>

      {editable.length > 0 && (
        <div className="card">
          <div className="mb-2 font-medium">Assumptions you can edit</div>
          <div className="grid gap-3 md:grid-cols-2">
            {editable.map((a: any) => (
              <div key={a.key}>
                <div className="label flex items-center justify-between">
                  <span>{a.label}</span>
                  <span className={`chip ${a.classification === "assumed" ? "text-[var(--warn)]" : ""}`}>
                    {a.classification}
                  </span>
                </div>
                <input
                  className="input"
                  type="number"
                  value={a.value}
                  onChange={(e) => props.onEdit(a.key, Number(e.target.value))}
                />
                {a.note && <div className="mt-1 text-xs muted">{a.note}</div>}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex justify-between">
        <button className="btn" onClick={props.onBack} disabled={props.busy}>
          ← Back
        </button>
        <button
          className="btn btn-primary"
          disabled={props.busy || r.can_run === false}
          onClick={props.onRun}
        >
          Run the simulation →
        </button>
      </div>
    </div>
  );
}

function ResultView({ analysis, currency, onReset }: { analysis: any; currency: string; onReset: () => void }) {
  const v = analysis.verdict || {};
  const toneColor =
    v.tone === "good" ? "var(--good)" : v.tone === "bad" ? "var(--bad)" : "var(--warn)";
  const comp = analysis.comparison?.rows || [];
  return (
    <div className="space-y-5">
      <div className="card border-l-4" style={{ borderColor: toneColor }}>
        <div className="flex items-center gap-2">
          <span
            className="rounded-full px-3 py-1 text-sm font-semibold"
            style={{ background: toneColor, color: "#04130c" }}
          >
            {v.answer}
          </span>
        </div>
        <div className="mt-3 text-lg font-medium">{v.headline}</div>
        {v.cautions?.length > 0 && (
          <ul className="mt-3 space-y-1 text-sm muted">
            {v.cautions.map((c: string, i: number) => (
              <li key={i}>• {c}</li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <div className="mb-2 font-medium">Today vs proposed</div>
        <table className="w-full text-sm">
          <thead>
            <tr className="muted text-left text-xs">
              <th className="py-1">Metric</th>
              <th className="py-1 text-right">Today</th>
              <th className="py-1 text-right">Proposed</th>
              <th className="py-1 text-right">Δ</th>
            </tr>
          </thead>
          <tbody>
            {comp.map((r: any) => (
              <tr key={r.metric} className="border-t border-[var(--border)]">
                <td className="py-1 capitalize">{r.metric.replace(/_/g, " ")}</td>
                <td className="py-1 text-right tabular-nums">
                  {r.metric === "average_delivery_time"
                    ? formatHours(r.baseline)
                    : r.metric === "late_delivery_rate" || r.metric === "stockout_rate"
                    ? formatPercent(r.baseline)
                    : fmtMoney(r.baseline, currency)}
                </td>
                <td className="py-1 text-right tabular-nums">
                  {r.metric === "average_delivery_time"
                    ? formatHours(r.proposed)
                    : r.metric === "late_delivery_rate" || r.metric === "stockout_rate"
                    ? formatPercent(r.proposed)
                    : fmtMoney(r.proposed, currency)}
                </td>
                <td
                  className={`py-1 text-right tabular-nums ${
                    r.improved ? "text-[var(--good)]" : "text-[var(--bad)]"
                  }`}
                >
                  {fmtPct(r.delta_pct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {analysis.outcome_range && (
          <div className="mt-3 grid grid-cols-2 gap-3 text-xs muted md:grid-cols-4">
            <div>
              <div className="label">Expected profit Δ</div>
              <div className="font-medium text-[var(--text)]">
                {fmtMoney(analysis.outcome_range.expected_profit_delta ?? 0, currency)}
              </div>
            </div>
            <div>
              <div className="label">Likely range</div>
              <div className="font-medium text-[var(--text)]">
                {fmtMoney(analysis.outcome_range.p10_profit_delta ?? 0, currency)} –{" "}
                {fmtMoney(analysis.outcome_range.p90_profit_delta ?? 0, currency)}
              </div>
            </div>
            <div>
              <div className="label">Prob. improvement</div>
              <div className="font-medium text-[var(--text)]">
                {formatPercent(analysis.comparison?.probability_profit_improves ?? 0)}
              </div>
            </div>
            <div>
              <div className="label">Prob. loss</div>
              <div className="font-medium text-[var(--text)]">
                {formatPercent(1 - (analysis.comparison?.probability_profit_improves ?? 0))}
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        <div className="card">
          <div className="mb-2 font-medium">Alternatives</div>
          <div className="space-y-2 text-sm">
            {(analysis.alternatives || []).map((a: any) => (
              <div key={a.key} className="rounded border border-[var(--border)] p-2">
                <div className="font-medium">{a.label}</div>
                {!a.is_baseline && a.profit_delta_mean !== undefined && (
                  <div
                    className={`text-xs ${
                      a.profit_delta_mean >= 0 ? "text-[var(--good)]" : "text-[var(--bad)]"
                    }`}
                  >
                    Profit Δ {fmtMoney(a.profit_delta_mean, currency)}/yr
                  </div>
                )}
                {a.rationale && <div className="mt-1 text-xs muted">{a.rationale}</div>}
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="mb-2 font-medium">Decision boundary</div>
          {(analysis.boundaries || []).map((b: any, i: number) => (
            <div key={i} className="text-sm">
              <div className="muted text-xs">{b.knob_label}</div>
              {b.break_even_value != null ? (
                <div>
                  Break-even at{" "}
                  <b>
                    {b.knob_unit === "multiplier" ? `x${b.break_even_value}` : b.break_even_value}
                  </b>{" "}
                  ({b.crossing_direction === "worse" ? "below this it hurts" : "above this it helps"})
                </div>
              ) : (
                <div className="muted">No crossing found in the tested range.</div>
              )}
            </div>
          ))}
          {(analysis.boundaries || []).length === 0 && (
            <div className="muted text-xs">No decision boundary in this analysis.</div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="mb-2 font-medium">What if the assumptions are wrong?</div>
        <div className="space-y-2 text-sm">
          {(analysis.sensitivity || []).map((g: any) => (
            <div key={g.key} className="rounded border border-[var(--border)] p-2">
              <div className="flex items-center justify-between">
                <span className="font-medium">{g.label}</span>
                {g.flips_sign && <span className="chip text-[var(--warn)]">changes the answer</span>}
              </div>
              <div className="mt-1 flex flex-wrap gap-2 text-xs muted">
                {g.points.map((p: any, i: number) => (
                  <span key={i} className="rounded bg-[var(--panel-2)] px-2 py-0.5">
                    {p.factor}x → {fmtMoney(p.profit_delta_mean, currency)}
                  </span>
                ))}
              </div>
            </div>
          ))}
          {(analysis.sensitivity || []).length === 0 && (
            <div className="muted text-xs">No sweepable assumptions in this decision.</div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="mb-2 font-medium">Risk warnings</div>
        <div className="space-y-2 text-sm">
          {(analysis.risk?.warnings || []).map((w: any, i: number) => (
            <div key={i} className="rounded border border-[var(--border)] p-2">
              <div className="font-medium">{w.title}</div>
              <div className="text-xs muted">{w.detail}</div>
              {typeof w.share_of_runs === "number" && (
                <div className="mt-1 text-xs muted">
                  Affects {formatPercent(w.share_of_runs)} of simulated futures.
                </div>
              )}
            </div>
          ))}
          {(analysis.risk?.warnings || []).length === 0 && (
            <div className="muted text-xs">No material risk warnings.</div>
          )}
        </div>
      </div>

      <div className="flex justify-between">
        <button className="btn" onClick={onReset}>
          Analyze another decision
        </button>
      </div>
    </div>
  );
}
