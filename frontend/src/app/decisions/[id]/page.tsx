"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, DecisionOut } from "@/lib/api";
import { formatMoney, formatHours, formatPercent } from "@/lib/format";

const METRICS: Array<{ key: string; label: string; fmt: (v: number, c: string) => string }> = [
  { key: "profit", label: "Profit", fmt: (v, c) => formatMoney(v, { currency: c }) },
  { key: "cost", label: "Cost", fmt: (v, c) => formatMoney(v, { currency: c }) },
  { key: "delivery_time", label: "Delivery time", fmt: (v) => formatHours(v) },
  { key: "late_rate", label: "Late deliveries", fmt: (v) => formatPercent(v) },
];

export default function DecisionReportPage({ params }: { params: { id: string } }) {
  const { currentBusinessId, businesses } = useApp();
  const [decision, setDecision] = useState<DecisionOut | null>(null);
  const [analysis, setAnalysis] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actual, setActual] = useState({ cost: "", profit: "", delivery_time: "", late_rate: "" });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const business = businesses.find((b) => b.id === currentBusinessId);
  const cur = business?.currency || "USD";

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.id]);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const d = await api.getDecision(params.id);
      setDecision(d);
      if (d.analysis_id) {
        try {
          setAnalysis(await api.getAnalysis(d.analysis_id));
        } catch {
          setAnalysis(null);
        }
      }
    } catch (e: any) {
      setError(e?.message || "Could not load this decision.");
    } finally {
      setLoading(false);
    }
  }

  async function record() {
    if (!decision) return;
    setBusy(true);
    setError(null);
    try {
      const payload: Record<string, number> = {};
      (["cost", "profit", "delivery_time", "late_rate"] as const).forEach((k) => {
        const v = actual[k as keyof typeof actual].trim();
        if (v) payload[`recorded_${k}`] = parseFloat(v);
      });
      await api.recordActual(decision.id, payload);
      setSaved(true);
      await load();
    } catch (e: any) {
      setError(e?.message || "Could not save actual outcome.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <AppShell><div className="p-8 muted">Loading report…</div></AppShell>;
  if (error && !decision)
    return (
      <AppShell>
        <div className="p-8">
          <div className="card" style={{ borderColor: "var(--bad)", color: "var(--bad)" }}>{error}</div>
          <Link className="mt-4 inline-block underline" href="/decisions">← Back to decisions</Link>
        </div>
      </AppShell>
    );
  if (!decision) return null;

  const comp = analysis?.comparison?.rows || [];

  return (
    <AppShell>
      <div className="p-6 space-y-6">
        <div>
          <Link className="text-xs underline" href="/decisions">← All decisions</Link>
          <h1 className="mt-2 text-2xl font-semibold">Decision report</h1>
          <p className="muted text-sm">{decision.question}</p>
          <p className="muted mt-1 text-xs">{new Date(decision.created_at).toLocaleString()}</p>
        </div>

        {analysis ? (
          <>
            <div className="card border-l-4" style={{ borderColor: "var(--accent)" }}>
              <div className="text-lg font-medium">{analysis.verdict?.headline}</div>
              {analysis.verdict?.cautions?.length > 0 && (
                <ul className="mt-2 space-y-1 text-sm muted">
                  {analysis.verdict.cautions.map((c: string, i: number) => (
                    <li key={i}>• {c}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="mb-2 font-medium">Current state vs proposed (simulated)</div>
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left muted text-xs">
                    <th className="py-1">Metric</th>
                    <th className="py-1 text-right">Today</th>
                    <th className="py-1 text-right">Proposed</th>
                    <th className="py-1 text-right">Δ</th>
                  </tr>
                </thead>
                <tbody>
                  {comp.map((r: any) => (
                    <tr key={r.metric} className="border-t" style={{ borderColor: "var(--border)" }}>
                      <td className="py-1 capitalize">{r.metric.replace(/_/g, " ")}</td>
                      <td className="py-1 text-right tabular-nums">
                        {r.metric === "average_delivery_time"
                          ? formatHours(r.baseline)
                          : r.metric === "late_delivery_rate" || r.metric === "stockout_rate"
                          ? formatPercent(r.baseline)
                          : formatMoney(r.baseline, { currency: cur })}
                      </td>
                      <td className="py-1 text-right tabular-nums">
                        {r.metric === "average_delivery_time"
                          ? formatHours(r.proposed)
                          : r.metric === "late_delivery_rate" || r.metric === "stockout_rate"
                          ? formatPercent(r.proposed)
                          : formatMoney(r.proposed, { currency: cur })}
                      </td>
                      <td
                        className="py-1 text-right tabular-nums"
                        style={{ color: r.improved ? "var(--good)" : "var(--bad)" }}
                      >
                        {`${r.delta_pct >= 0 ? "+" : ""}${r.delta_pct.toFixed(1)}%`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="grid gap-5 md:grid-cols-2">
              <div className="card">
                <div className="mb-2 font-medium">Alternatives considered</div>
                <div className="space-y-2 text-sm">
                  {(analysis.alternatives || []).map((a: any) => (
                    <div key={a.key} className="rounded border border-[var(--border)] p-2">
                      <div className="font-medium">{a.label}</div>
                      {!a.is_baseline && a.profit_delta_mean !== undefined && (
                        <div className={a.profit_delta_mean >= 0 ? "text-[var(--good)] text-xs" : "text-[var(--bad)] text-xs"}>
                          Profit Δ {formatMoney(a.profit_delta_mean, { currency: cur })}/yr
                        </div>
                      )}
                    </div>
                  ))}
                  {(analysis.alternatives || []).length === 0 && (
                    <div className="muted text-xs">No alternatives simulated.</div>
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
                    </div>
                  ))}
                  {(analysis.risk?.warnings || []).length === 0 && (
                    <div className="muted text-xs">No material risk warnings.</div>
                  )}
                </div>
              </div>
            </div>

            {(analysis.sensitivity?.length > 0 || analysis.boundaries?.length > 0) && (
              <div className="card">
                <div className="mb-2 font-medium">Sensitivity & decision boundaries</div>
                <div className="space-y-2 text-sm">
                  {(analysis.sensitivity || []).map((g: any) => (
                    <div key={g.key}>
                      <span className="font-medium">{g.label}</span>
                      {g.flips_sign && <span className="chip text-[var(--warn)] ml-2">changes the answer</span>}
                    </div>
                  ))}
                  {(analysis.boundaries || []).map((b: any, i: number) => (
                    <div key={i} className="text-xs muted">
                      {b.knob_label}: break-even at{" "}
                      {b.knob_unit === "multiplier" ? `x${b.break_even_value}` : b.break_even_value}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="card">
              <div className="mb-2 font-medium">Assumptions (as simulated)</div>
              <ul className="space-y-1 text-xs muted">
                {(decision.assumptions || []).map((a: any, i: number) => (
                  <li key={i}>
                    {a.label || a.key}: <b className="text-[var(--text)]">{a.value}</b>{" "}
                    <span className="chip">{a.classification}</span>
                  </li>
                ))}
                {(decision.assumptions || []).length === 0 && <li>No assumptions recorded.</li>}
              </ul>
            </div>
          </>
        ) : (
          <div className="card muted text-sm">
            This decision was saved without a full analysis. Predicted vs actual is shown below where available.
          </div>
        )}

        <div className="card">
          <div className="mb-2 font-medium">Predicted vs actual</div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left muted text-xs">
                  <th className="py-1 pr-4">Metric</th>
                  <th className="py-1 pr-4">Predicted</th>
                  <th className="py-1 pr-4">Actual</th>
                  <th className="py-1 pr-4">Error</th>
                </tr>
              </thead>
              <tbody>
                {METRICS.map((m) => {
                  const p = decision.predicted?.[m.key];
                  const a = decision.actual?.[m.key];
                  const e = decision.error_pct?.[m.key];
                  return (
                    <tr key={m.key} className="border-t" style={{ borderColor: "var(--border)" }}>
                      <td className="py-1 pr-4">{m.label}</td>
                      <td className="py-1 pr-4">{p != null ? m.fmt(p, cur) : "—"}</td>
                      <td className="py-1 pr-4">{a != null ? m.fmt(a, cur) : "—"}</td>
                      <td
                        className="py-1 pr-4"
                        style={{ color: e == null ? "var(--muted)" : e > 0 ? "var(--bad)" : "var(--good)" }}
                      >
                        {e == null ? "—" : `${e > 0 ? "+" : ""}${e.toFixed(1)}%`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {!decision.actual && (
            <div className="mt-4 space-y-2">
              <div className="label">Record the actual outcome once it is known</div>
              {saved ? (
                <div className="text-sm" style={{ color: "var(--good)" }}>
                  Actual outcome saved. The error is now shown above.
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                    <input className="input" placeholder="Cost" value={actual.cost} onChange={(e) => setActual({ ...actual, cost: e.target.value })} />
                    <input className="input" placeholder="Profit" value={actual.profit} onChange={(e) => setActual({ ...actual, profit: e.target.value })} />
                    <input className="input" placeholder="Delivery h" value={actual.delivery_time} onChange={(e) => setActual({ ...actual, delivery_time: e.target.value })} />
                    <input className="input" placeholder="Late %" value={actual.late_rate} onChange={(e) => setActual({ ...actual, late_rate: e.target.value })} />
                  </div>
                  <button className="btn btn-primary" onClick={record} disabled={busy}>
                    {busy ? "Saving…" : "Save actual outcome"}
                  </button>
                </>
              )}
            </div>
          )}
        </div>

        {error && (
          <div className="card" style={{ borderColor: "var(--bad)", color: "var(--bad)" }}>{error}</div>
        )}
      </div>
    </AppShell>
  );
}
