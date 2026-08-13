"use client";

import { useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, AgentCycle } from "@/lib/api";
import { formatMoney, formatPercent } from "@/lib/format";

export default function AgentsPage() {
  const { currentBusinessId } = useApp();
  const [cycle, setCycle] = useState<AgentCycle | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runAgents() {
    if (!currentBusinessId) return;
    setBusy(true);
    setError(null);
    setCycle(null);
    try {
      const c = await api.agentPropose({
        business_id: currentBusinessId,
        number_of_runs: 800,
        duration_days: 365,
      });
      setCycle(c);
    } catch (e) {
      setError(e instanceof Error ? e.message : "agents failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell>
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Agents</h1>
        <p className="muted text-sm">
          The Operations and Finance agents propose changes, but every approved proposal is simulated
          before anything is claimed. Rankings come from measured results, not confidence.
        </p>
      </div>

      <button className="btn btn-primary" onClick={runAgents} disabled={busy || !currentBusinessId}>
        {busy ? "Agents are simulating…" : "Run agent cycle"}
      </button>
      {error && <div className="card" style={{ borderColor: "var(--bad)", color: "var(--bad)" }}>{error}</div>}

      {cycle && (
        <div className="space-y-4">
          <div className="card">
            <div className="label">Current network baseline</div>
            <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
              <Stat label="Annual profit" value={formatMoney(cycle.baseline.profit, { currency: cycle.currency })} />
              <Stat label="Annual cost" value={formatMoney(cycle.baseline.total_cost, { currency: cycle.currency })} />
              <Stat label="Avg delivery" value={`${cycle.baseline.average_delivery_time.toFixed(1)}h`} />
              <Stat label="Late deliveries" value={formatPercent(cycle.baseline.late_delivery_rate)} />
            </div>
            <div className="muted mt-2 text-xs">{cycle.note}</div>
          </div>

          {cycle.proposals.map((p, i) => (
            <div key={i} className="card space-y-2">
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-semibold">{p.title}</div>
                  <div className="muted text-xs">{p.agent} · {p.goal}</div>
                </div>
                {p.finance_verdict === "vetoed" ? (
                  <span className="chip" style={{ color: "var(--warn)" }}>Vetoed by Finance</span>
                ) : (
                  <span className="chip badge-good">
                    {p.rank ? `#${p.rank} ` : ""}approved & simulated
                  </span>
                )}
              </div>
              <p className="text-sm muted">{p.rationale}</p>
              {p.finance_verdict === "vetoed" && (
                <div className="text-sm" style={{ color: "var(--warn)" }}>Finance: {p.finance_reason}</div>
              )}
              {p.measured && (
                <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
                  <Stat label="Profit" value={formatMoney(p.measured.profit, { currency: cycle.currency })} delta={p.delta_vs_baseline?.profit} cur={cycle.currency} />
                  <Stat label="Cost" value={formatMoney(p.measured.total_cost, { currency: cycle.currency })} delta={p.delta_vs_baseline?.total_cost} cur={cycle.currency} />
                  <Stat label="Delivery" value={`${p.measured.average_delivery_time.toFixed(1)}h`} delta={p.delta_vs_baseline?.average_delivery_time} />
                  <Stat label="Late" value={formatPercent(p.measured.late_delivery_rate)} delta={p.delta_vs_baseline?.late_delivery_rate} />
                </div>
              )}
              {p.measured && (
                <div className="muted text-xs">
                  Profit improved in {formatPercent(p.probability_profit_improves ?? 0, 0)} of paired futures.
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
    </AppShell>
  );
}

function Stat({ label, value, delta, cur }: { label: string; value: string; delta?: number; cur?: string }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="text-lg font-semibold tabular-nums">{value}</div>
      {delta !== undefined && (
        <div className={`text-xs ${delta < 0 ? "badge-good" : "badge-bad"}`}>
          {delta >= 0 ? "+" : ""}
          {cur ? formatMoney(Math.abs(delta), { currency: cur, compact: true }) : delta.toFixed(0)}
        </div>
      )}
    </div>
  
  );
}