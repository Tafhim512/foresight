"use client";

import { useRef, useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, ReadinessOut } from "@/lib/api";

const SAMPLE = {
  warehouses: "name,latitude,longitude,capacity,operating_cost\nDhaka DC,23.7639,90.3889,38000,660000\nNarayanganj DC,23.6238,90.4990,25000,460000",
  customers: "name,latitude,longitude,daily_demand\nRetail A,23.78,90.41,40\nRetail B,24.0,90.42,30",
  vehicles: "name,capacity,operating_cost,speed,fixed_daily_cost\nTruck T-01,420,30,36,2800\nVan V-01,200,20,40,1600",
};

export default function DataPage() {
  const { currentBusinessId, businesses, setCurrentBusiness, refresh } = useApp();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState("BDT");
  const [readiness, setReadiness] = useState<ReadinessOut | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const files = { warehouses: useRef<HTMLInputElement>(null), customers: useRef<HTMLInputElement>(null), vehicles: useRef<HTMLInputElement>(null) };

  function loadReadiness(bid: string) {
    api.getReadiness(bid).then(setReadiness).catch(() => setReadiness(null));
  }

  async function createBusiness() {
    if (!name.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const b = await api.createBusiness({ name: name.trim(), currency });
      await refresh();
      setCurrentBusiness(b.id);
      loadReadiness(b.id);
      setMsg(`Created "${b.name}". Now import your warehouses, customers and vehicles.`);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "create failed");
    } finally {
      setBusy(false);
    }
  }

  async function upload(kind: "warehouses" | "customers" | "vehicles", file: File | undefined) {
    if (!file || !currentBusinessId) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api[`import${kind[0].toUpperCase()}${kind.slice(1)}` as "importWarehouses"](currentBusinessId, file);
      setMsg(`Imported ${r.imported} ${kind}.`);
      loadReadiness(currentBusinessId);
      await refresh();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "import failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell>
      <div className="p-6 space-y-6">
        <div>
          <h1 className="text-2xl font-semibold">My Data</h1>
          <p className="muted text-sm">
            Bring your own business. Upload warehouses, customers and vehicles — Foresight models
            the real network and tells you how ready it is before you simulate.
          </p>
        </div>

        {msg && <div className="card" style={{ borderColor: "var(--accent)" }}>{msg}</div>}

        <div className="card space-y-3">
          <div className="label">1 · Create your business</div>
          <div className="flex flex-wrap gap-2">
            <input className="input max-w-xs" placeholder="Business name" value={name} onChange={(e) => setName(e.target.value)} />
            <select className="input max-w-[120px]" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              <option>BDT</option>
              <option>USD</option>
              <option>EUR</option>
              <option>GBP</option>
            </select>
            <button className="btn btn-primary" onClick={createBusiness} disabled={busy}>Create</button>
          </div>
          {businesses.length > 0 && (
            <div className="flex items-center gap-2 text-sm">
              <span className="muted">or select:</span>
              <select
                className="input max-w-xs"
                value={currentBusinessId || ""}
                onChange={(e) => {
                  setCurrentBusiness(e.target.value || null);
                  if (e.target.value) loadReadiness(e.target.value);
                }}
              >
                <option value="">— select —</option>
                {businesses.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                    {b.is_demo ? " (demo)" : ""}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {currentBusinessId && (
          <>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              {(["warehouses", "customers", "vehicles"] as const).map((kind) => (
                <div key={kind} className="card space-y-3">
                  <div className="font-semibold capitalize">{kind}</div>
                  <p className="muted text-xs">
                    Columns: {SAMPLE[kind].split("\n")[0]}
                  </p>
                  <input
                    ref={files[kind]}
                    type="file"
                    accept=".csv"
                    className="text-sm"
                    disabled={busy}
                  />
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() => upload(kind, files[kind].current?.files?.[0])}
                  >
                    Upload CSV
                  </button>
                </div>
              ))}
            </div>

            {readiness && (
              <div className="card space-y-4">
                <div className="flex items-center justify-between">
                  <div className="font-semibold">Data Readiness</div>
                  <div className="text-3xl font-semibold" style={{ color: readiness.readiness_pct >= 90 ? "var(--good)" : readiness.readiness_pct >= 60 ? "var(--warn)" : "var(--bad)" }}>
                    {readiness.readiness_pct}%
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-3 text-sm">
                  <ReadinessBar label="Known" pct={readiness.known_pct} color="var(--good)" />
                  <ReadinessBar label="Assumed" pct={readiness.assumed_pct} color="var(--warn)" />
                  <ReadinessBar label="Missing" pct={readiness.missing_pct} color="var(--bad)" />
                </div>
                <div className="muted text-xs">
                  {readiness.warehouse_count} warehouses · {readiness.customer_count} customers ·{" "}
                  {readiness.vehicle_count} vehicles
                </div>
                {readiness.findings.length > 0 && (
                  <div className="space-y-1 text-sm">
                    {readiness.findings.map((f, i) => (
                      <div key={i} className="text-[var(--warn)]">⚠ {f}</div>
                    ))}
                  </div>
                )}
                <p className="text-xs muted">
                  “Assumed” means a field Foresight filled with an engine default because your data
                  did not supply it — these are the inputs most likely to move the result.
                </p>
              </div>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}

function ReadinessBar({ label, pct, color }: { label: string; pct: number; color: string }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="text-lg font-semibold" style={{ color }}>{pct}%</div>
    </div>
  );
}
