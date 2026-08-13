"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, NetworkSummary, ResultOut, ScenarioOut } from "@/lib/api";
import BDMap from "@/components/BDMap";
import { formatMoney, formatNumber, formatPercent } from "@/lib/format";

export default function DashboardPage() {
  const router = useRouter();
  const { currentBusinessId, businesses, setRun, refresh } = useApp();
  const [network, setNetwork] = useState<NetworkSummary | null>(null);
  const [latest, setLatest] = useState<ResultOut | null>(null);
  const [loadingLatest, setLoadingLatest] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const business = businesses.find((b) => b.id === currentBusinessId) || null;

  useEffect(() => {
    if (!currentBusinessId) {
      setNetwork(null);
      return;
    }
    api.getNetwork(currentBusinessId).then((n) =>
      setNetwork({
        warehouses: n.warehouses.map((w) => ({
          warehouse: w.name,
          latitude: w.latitude,
          longitude: w.longitude,
          customer_count: 0,
          assigned_demand: 0,
          mean_distance_km: 0,
          max_distance_km: 0,
          vehicles: 0,
          capacity: w.capacity,
        })),
        customer_count: n.customers.length,
        vehicle_count: n.vehicles.length,
        total_daily_demand: n.customers.reduce((s, c) => s + c.daily_demand, 0),
        total_capacity: n.warehouses.reduce((s, w) => s + w.capacity, 0),
      })
    );
  }, [currentBusinessId]);

  useEffect(() => {
    loadLatestResult();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentBusinessId]);

  if (!currentBusinessId || !business) {
    return (
      <div className="p-8">
        <div className="card max-w-md">
          <h1 className="text-xl font-semibold">No business loaded</h1>
          <p className="muted mt-2 text-sm">
            Load the fictional Nova Distribution demo to explore the platform, or create your own
            business.
          </p>
          <button className="btn btn-primary mt-4" onClick={async () => {
            await api.resetDemo();
            await refresh();
          }}>
            Load Nova Distribution demo
          </button>
        </div>
      </div>
    );
  }

  async function loadLatestResult() {
    if (!currentBusinessId) return;
    setLoadingLatest(true);
    try {
      const scenarios = await api.listScenarios(currentBusinessId);
      const baseline = scenarios.find((s) => s.is_baseline);
      if (!baseline) return;
      const runs = await api.listRuns(currentBusinessId);
      const lastForBaseline = runs.find(
        (r: any) => r.scenario_id === baseline.id && r.status === "completed"
      );
      if (lastForBaseline) {
        const res = await api.getResults(lastForBaseline.id);
        setLatest(res);
      }
    } finally {
      setLoadingLatest(false);
    }
  }

  async function runBaseline() {
    if (!currentBusinessId || !business) return;
    setBusy(true);
    setMsg(null);
    try {
      const scenarios = await api.listScenarios(currentBusinessId);
      const baseline = scenarios.find((s) => s.is_baseline);
      if (!baseline) return;
      const run = await api.createRun({
        scenario_id: baseline.id,
        compare_to_baseline: false,
        number_of_runs: 2000,
        duration_days: 365,
        seed: 12345,
        label: "Current network",
      });
      setRun(run.id, baseline.id);
      router.push("/simulation");
    } finally {
      setBusy(false);
    }
  }

  async function liveDemo() {
    if (!currentBusinessId || !business) return;
    setBusy(true);
    setMsg(null);
    try {
      const text =
        "what if I open a new warehouse in Gazipur with 25000 units of capacity";
      const interp = await api.interpret({ business_id: currentBusinessId, text });
      if (!interp.understood || !interp.changes.length) {
        setMsg("Could not interpret the demo question.");
        setBusy(false);
        return;
      }
      const scenario: ScenarioOut = await api.createScenario({
        business_id: currentBusinessId,
        name: interp.scenario_name || "Open Gazipur DC",
        description: interp.summary,
        changes: interp.changes,
        source: "nl",
      });
      const run = await api.createRun({
        scenario_id: scenario.id,
        compare_to_baseline: true,
        number_of_runs: 2000,
        duration_days: 365,
        seed: 12345,
        label: scenario.name,
      });
      setRun(run.id, scenario.id);
      router.push("/simulation");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "demo failed");
    } finally {
      setBusy(false);
    }
  }

  const cur = business.currency;

  return (
    <AppShell>
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{business.name}</h1>
          <p className="muted text-sm">
            {business.is_demo ? "Fictional demo data — for illustration only." : "Your network."}{" "}
            {formatNumber(business.daily_orders)} orders/day · {business.warehouse_count} warehouses ·{" "}
            {business.vehicle_count} vehicles
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn" onClick={runBaseline} disabled={busy}>
            {loadingLatest ? "Loading…" : "Run current network"}
          </button>
          <button className="btn btn-primary" onClick={liveDemo} disabled={busy}>
            {busy ? "Working…" : "▶ Live demo"}
          </button>
        </div>
      </div>

      {msg && <div className="card border-warn" style={{ borderColor: "var(--warn)" }}>{msg}</div>}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi label="Daily orders" value={formatNumber(business.daily_orders)} />
        <Kpi label="Daily demand (units)" value={formatNumber(business.daily_demand_units)} />
        <Kpi label="Warehouses" value={String(business.warehouse_count)} />
        <Kpi label="Vehicles" value={String(business.vehicle_count)} />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="card">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold">Current network</h2>
            <span className="chip">{formatNumber(network?.customer_count || 0)} customers</span>
          </div>
          {network ? (
            <BDMap
              warehouses={(network.warehouses as any).map((w: any) => ({
                name: w.warehouse,
                latitude: w.latitude,
                longitude: w.longitude,
                assigned_demand: w.assigned_demand,
              }))}
              customers={((network as any).customers as any) || []}
            />
          ) : (
            <div className="muted text-sm">Loading map…</div>
          )}
        </div>

        <div className="card">
          <h2 className="mb-3 font-semibold">Latest simulated outcome</h2>
          {latest ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <Kpi label="Annual profit" value={formatMoney(latest.summary.profit, { currency: cur })} />
                <Kpi label="Annual cost" value={formatMoney(latest.summary.total_cost, { currency: cur })} />
                <Kpi
                  label="Avg delivery time"
                  value={`${latest.summary.average_delivery_time.toFixed(1)} h`}
                />
                <Kpi
                  label="Late deliveries"
                  value={formatPercent(latest.summary.late_delivery_rate)}
                />
              </div>
              <div className="muted text-xs">
                Based on {latest.run.number_of_runs.toLocaleString()} simulated futures.
                <button className="btn ml-3" onClick={() => router.push("/simulation")}>
                  Open
                </button>
              </div>
            </div>
          ) : (
            <div className="muted text-sm">
              No simulation yet. Run the current network to see measured profit, cost and service —
              or hit “Live demo” for the Gazipur what-if.
            </div>
          )}
        </div>
      </div>
    </div>
    </AppShell>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="card">
      <div className="label">{label}</div>
      <div className="stat">{value}</div>
    </div>
  
  );
}