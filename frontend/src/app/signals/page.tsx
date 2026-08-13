"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/store";

const SEV_COLOR: Record<string, string> = {
  info: "var(--accent-2)",
  warn: "var(--warn)",
  high: "var(--bad)",
};

export default function SignalsPage() {
  const { currentBusinessId } = useApp();
  const [alerts, setAlerts] = useState<any[]>([]);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!currentBusinessId) return;
    try {
      const r = await api.listSignals(currentBusinessId);
      setAlerts(r.alerts || []);
    } catch (e: any) {
      setError(e?.message || "Failed to load signals");
    }
  }, [currentBusinessId]);

  useEffect(() => {
    load();
  }, [load]);

  async function scan() {
    if (!currentBusinessId) return;
    setScanning(true);
    setError(null);
    try {
      await api.scanSignals(currentBusinessId);
      // Give the background scan a moment, then refresh a few times.
      for (let i = 0; i < 10; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        const r = await api.listSignals(currentBusinessId);
        setAlerts(r.alerts || []);
        if ((r.alerts || []).length > 0) break;
      }
    } catch (e: any) {
      setError(e?.message || "Scan failed");
    } finally {
      setScanning(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl p-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Signals Foresight found</h1>
          <p className="muted text-sm">
            Decisions the simulation surfaced from your current network — each backed by measured
            evidence, each one you can actually take.
          </p>
        </div>
        <button className="btn btn-primary" onClick={scan} disabled={scanning}>
          {scanning ? "Scanning…" : "Scan my network"}
        </button>
      </div>

      {error && (
        <div className="my-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-300">
          {error}
        </div>
      )}

      {alerts.length === 0 && !scanning && (
        <div className="card muted text-sm">
          No open signals. Run a scan to see what the simulation finds in your network.
        </div>
      )}

      <div className="space-y-4">
        {alerts.map((a) => (
          <div key={a.id} className="card" style={{ borderLeft: `4px solid ${SEV_COLOR[a.severity] || "var(--border)"}` }}>
            <div className="flex items-center justify-between">
              <div className="font-medium">{a.title}</div>
              <span className="chip" style={{ color: SEV_COLOR[a.severity] || "var(--muted)" }}>
                {a.severity}
              </span>
            </div>
            <div className="mt-1 text-sm">{a.what_changed}</div>
            <div className="mt-1 text-sm muted">{a.why_it_matters}</div>

            <div className="mt-3 font-medium text-sm">{a.decision_question}</div>
            <div className="mt-2 flex flex-wrap gap-2">
              {a.options.map((o: any, i: number) => (
                <span key={i} className="rounded border border-[var(--border)] bg-[var(--panel-2)] px-2 py-1 text-xs">
                  {o.label}
                </span>
              ))}
            </div>

            {a.evidence && (
              <details className="mt-3 text-xs muted">
                <summary className="cursor-pointer">Evidence</summary>
                <pre className="mt-2 overflow-x-auto rounded bg-[var(--panel-2)] p-2">
                  {JSON.stringify(a.evidence, null, 2)}
                </pre>
              </details>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
