"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, ResultOut, ScenarioOut } from "@/lib/api";
import ResultsView from "@/components/ResultsView";
import { formatPercent } from "@/lib/format";

/**
 * The Future Explorer tweaks scenario parameters and re-runs a *reduced*
 * precision simulation (1,000 futures) on demand. Numbers never update as you
 * drag — you press "Run what-if" and the engine recomputes from scratch.
 */

export default function ExplorerPage() {
  const router = useRouter();
  const { currentBusinessId, setRun } = useApp();
  const [scenarios, setScenarios] = useState<ScenarioOut[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [capacityMult, setCapacityMult] = useState(1);
  const [vehicleAdd, setVehicleAdd] = useState(0);
  const [demandMult, setDemandMult] = useState(1);
  const [fuelMult, setFuelMult] = useState(1);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ResultOut | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (!currentBusinessId) return;
    api.listScenarios(currentBusinessId).then((s) => {
      setScenarios(s);
      const nonBase = s.filter((x) => !x.is_baseline);
      if (nonBase.length) setSelected(nonBase[0].id);
    });
  }, [currentBusinessId]);

  const scenario = scenarios.find((s) => s.id === selected) || null;

  async function runWhatIf() {
    if (!currentBusinessId) return;
    setBusy(true);
    setNote(null);
    setResult(null);
    try {
      // Build a fresh scenario from the sliders (start from the selected one).
      const base = scenario
        ? scenario.changes.map((c) => ({ ...c }))
        : [];
      const changes: any[] = [...base];
      if (capacityMult !== 1) {
        // Apply capacity multiplier to every warehouse in the scenario.
        for (const w of await api.getNetwork(currentBusinessId).then((n) => n.warehouses)) {
          changes.push({ type: "set_warehouse_capacity", warehouse_name: w.name, multiplier: capacityMult });
        }
      }
      if (vehicleAdd !== 0) {
        if (vehicleAdd > 0) changes.push({ type: "add_vehicles", count: vehicleAdd, capacity: 260, operating_cost: 22, speed: 38, fixed_daily_cost: 1600 });
        else changes.push({ type: "remove_vehicles", count: Math.min(-vehicleAdd, 1) });
      }
      if (demandMult !== 1) changes.push({ type: "scale_demand", multiplier: demandMult });
      if (fuelMult !== 1) changes.push({ type: "set_fuel_price", multiplier: fuelMult });

      const sc = await api.createScenario({
        business_id: currentBusinessId,
        name: `Explorer ${new Date().toLocaleTimeString()}`,
        description: "Built in the Future Explorer",
        changes,
        source: "manual",
      });
      const run = await api.createRun({
        scenario_id: sc.id,
        compare_to_baseline: true,
        number_of_runs: 1000,
        duration_days: 365,
        seed: 12345,
        kind: "quick",
        label: sc.name,
      });
      setRun(run.id, sc.id);
      // Poll manually here.
      let st = await api.runStatus(run.id);
      while (st.status === "running" || st.status === "queued") {
        await new Promise((r) => setTimeout(r, 600));
        st = await api.runStatus(run.id);
      }
      if (st.status === "completed") {
        const res = await api.getResults(run.id);
        setResult(res);
      } else {
        setNote(st.error || "Simulation did not complete.");
      }
    } catch (e) {
      setNote(e instanceof Error ? e.message : "run failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell>
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Future Explorer</h1>
        <p className="muted text-sm">
          Drag the sliders, then run a real simulation. Every number is recomputed by the engine —
          nothing is interpolated on the fly.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="card space-y-5">
          <div>
            <div className="label">Base scenario</div>
            <select className="input" value={selected || ""} onChange={(e) => setSelected(e.target.value)}>
              <option value="">— current network —</option>
              {scenarios.filter((s) => !s.is_baseline).map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>

          <Slider label="Warehouse capacity" value={capacityMult} min={0.5} max={2} step={0.05} onChange={setCapacityMult} defaultValue={1} fmt={(v) => `${v.toFixed(2)}x`} />
          <Slider label="Add / remove vehicles" value={vehicleAdd} min={-10} max={20} step={1} onChange={setVehicleAdd} defaultValue={0} fmt={(v) => (v >= 0 ? `+${v}` : `${v}`)} />
          <Slider label="Customer demand" value={demandMult} min={0.5} max={2} step={0.05} onChange={setDemandMult} defaultValue={1} fmt={(v) => `${v.toFixed(2)}x`} />
          <Slider label="Fuel price" value={fuelMult} min={0.5} max={2.5} step={0.05} onChange={setFuelMult} defaultValue={1} fmt={(v) => `${v.toFixed(2)}x`} />

          <button className="btn btn-primary w-full" onClick={runWhatIf} disabled={busy}>
            {busy ? "Simulating 1,000 futures…" : "Run what-if (1,000 futures)"}
          </button>
          <div className="muted text-xs">
            Uses a lighter run count than a full analysis so you can iterate quickly. For a decision
            you will act on, run the Builder at 2,000+ futures.
          </div>
        </div>

        <div className="lg:col-span-2">
          {note && <div className="card" style={{ borderColor: "var(--warn)", color: "var(--warn)" }}>{note}</div>}
          {result ? (
            <ResultsView result={result} />
          ) : (
            <div className="card muted text-sm">
              Adjust the sliders and run a what-if to see recomputed profit, cost and service here.
            </div>
          )}
        </div>
      </div>
    </div>
    </AppShell>
  );
}

function Slider({
  label,
  value,
  min,
  max,
  step,
  onChange,
  defaultValue,
  fmt,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
  defaultValue: number;
  fmt: (v: number) => string;
}) {
  const dirty = value !== defaultValue;
  return (
    <div>
      <div className="flex items-center justify-between">
        <span className="label mb-0">{label}</span>
        <span className="text-sm tabular-nums" style={dirty ? { color: "var(--accent)" } : undefined}>
          {fmt(value)}
        </span>
      </div>
      <input
        type="range"
        className="w-full accent-[#10b981]"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
    </div>
  
  );
}