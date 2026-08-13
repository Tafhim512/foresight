"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, DecisionOut } from "@/lib/api";
import { formatMoney, formatPercent, formatNumber } from "@/lib/format";

const METRICS: Array<{ key: string; label: string; fmt: (v: number, c: string) => string }> = [
  { key: "profit", label: "Profit", fmt: (v, c) => formatMoney(v, { currency: c }) },
  { key: "cost", label: "Cost", fmt: (v, c) => formatMoney(v, { currency: c }) },
  { key: "delivery_time", label: "Delivery time", fmt: (v) => `${v.toFixed(1)}h` },
  { key: "late_rate", label: "Late deliveries", fmt: (v) => formatPercent(v) },
];

export default function DecisionsPage() {
  const { currentBusinessId, businesses } = useApp();
  const [decisions, setDecisions] = useState<DecisionOut[]>([]);
  const [loading, setLoading] = useState(false);

  const business = businesses.find((b) => b.id === currentBusinessId);
  const cur = business?.currency || "USD";

  async function load() {
    if (!currentBusinessId) return;
    setLoading(true);
    try {
      setDecisions(await api.listDecisions(currentBusinessId));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentBusinessId]);

  return (
    <AppShell>
      <div className="p-6 space-y-6">
        <div>
          <h1 className="text-2xl font-semibold">Decisions</h1>
          <p className="muted text-sm">
            Every simulated decision you save lives here. Later, record what actually happened and
            Foresight shows the gap between prediction and reality — the foundation of calibration.
          </p>
        </div>

        {!currentBusinessId && (
          <div className="card muted text-sm">Select a business to see its decision history.</div>
        )}

        {currentBusinessId && decisions.length === 0 && (
          <div className="card muted text-sm">
            No saved decisions yet. Run a simulation and click “Save this decision” to start your
            decision history.
          </div>
        )}

        <div className="space-y-4">
          {decisions.map((d) => (
            <DecisionCard key={d.id} d={d} cur={cur} onRecorded={load} />
          ))}
        </div>
      </div>
    </AppShell>
  );
}

function DecisionCard({ d, cur, onRecorded }: { d: DecisionOut; cur: string; onRecorded: () => void }) {
  const [open, setOpen] = useState(false);
  const [actual, setActual] = useState({ cost: "", profit: "", delivery_time: "", late_rate: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function record() {
    setBusy(true);
    setErr(null);
    try {
      const payload: Record<string, number> = {};
      (["cost", "profit", "delivery_time", "late_rate"] as const).forEach((k) => {
        const v = actual[k as keyof typeof actual].trim();
        if (v) payload[`recorded_${k}`] = parseFloat(v);
      });
      await api.recordActual(d.id, payload);
      setOpen(false);
      onRecorded();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card space-y-3">
      <div>
        <div className="font-semibold">{d.question}</div>
        <div className="muted text-xs">{new Date(d.created_at).toLocaleString()}</div>
        <Link className="text-xs underline" href={`/decisions/${d.id}`}>View report</Link>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left muted">
              <th className="py-1 pr-4">Metric</th>
              <th className="py-1 pr-4">Predicted</th>
              <th className="py-1 pr-4">Actual</th>
              <th className="py-1 pr-4">Error</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((m) => {
              const p = d.predicted?.[m.key];
              const a = d.actual?.[m.key];
              const e = d.error_pct?.[m.key];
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

      {!d.actual && (
        <div>
          {!open ? (
            <button className="btn" onClick={() => setOpen(true)} disabled={!d.predicted}>
              Record actual outcome
            </button>
          ) : (
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                <input className="input" placeholder="Cost" value={actual.cost} onChange={(e) => setActual({ ...actual, cost: e.target.value })} />
                <input className="input" placeholder="Profit" value={actual.profit} onChange={(e) => setActual({ ...actual, profit: e.target.value })} />
                <input className="input" placeholder="Delivery h" value={actual.delivery_time} onChange={(e) => setActual({ ...actual, delivery_time: e.target.value })} />
                <input className="input" placeholder="Late %" value={actual.late_rate} onChange={(e) => setActual({ ...actual, late_rate: e.target.value })} />
              </div>
              {err && <div className="text-xs" style={{ color: "var(--bad)" }}>{err}</div>}
              <div className="flex gap-2">
                <button className="btn btn-primary" onClick={record} disabled={busy}>Save actual</button>
                <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
