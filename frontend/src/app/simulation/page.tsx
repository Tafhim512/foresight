"use client";

import { useEffect, useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, ResultOut } from "@/lib/api";
import { useRunStatus } from "@/lib/useRunStatus";
import ResultsView from "@/components/ResultsView";
import ExplainPanel from "@/components/ExplainPanel";
import RiskView from "@/components/RiskView";
import BDMap from "@/components/BDMap";

export default function SimulationPage() {
  const { currentBusinessId, selectedRunId, selectedScenarioId, setRun, businesses } = useApp();
  const [result, setResult] = useState<ResultOut | null>(null);
  const [tab, setTab] = useState<"results" | "risk">("results");
  const [loadError, setLoadError] = useState<string | null>(null);

  const { status, error } = useRunStatus(selectedRunId, () => {
    if (selectedRunId) api.getResults(selectedRunId).then(setResult).catch(() => {});
  });

  useEffect(() => {
    if (status?.status === "completed" && selectedRunId) {
      setLoadError(null);
      api
        .getResults(selectedRunId)
        .then(setResult)
        .catch((e) => setLoadError(e instanceof Error ? e.message : "load failed"));
    }
    if (status?.status === "failed") setLoadError(status.error || "Simulation failed");
  }, [status, selectedRunId]);

  if (!currentBusinessId) {
    return <div className="p-8 muted">Select a business first.</div>;
  }

  const business = businesses.find((b) => b.id === currentBusinessId);

  return (
    <AppShell>
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Simulation</h1>
          <p className="muted text-sm">
            {selectedScenarioId ? "Scenario run" : "Run a scenario from the Builder or Dashboard."}
          </p>
        </div>
        {status && (
          <span className="chip">
            {status.status} · {status.completed_runs}/{status.number_of_runs}
          </span>
        )}
      </div>

      {!selectedRunId && (
        <div className="card muted text-sm">
          No active run. Use the What-If Builder to describe a decision, or the “Live demo” button on
          the Dashboard.
        </div>
      )}

      {selectedRunId && status && status.status !== "completed" && status.status !== "failed" && (
        <div className="card space-y-3">
          <div className="label">Simulating {status.number_of_runs.toLocaleString()} futures…</div>
          <div className="h-3 w-full overflow-hidden rounded-full" style={{ background: "#0a1322" }}>
            <div
              className="h-full rounded-full transition-all"
              style={{
                width: `${Math.round(status.progress * 100)}%`,
                background: "var(--accent)",
              }}
            />
          </div>
          <div className="muted text-xs">
            {Math.round(status.progress * 100)}% — each future is a full year of stochastic demand,
            supply, fuel and disruption. This runs in a background process; you can leave and come back.
          </div>
        </div>
      )}

      {loadError && (
        <div className="card" style={{ borderColor: "var(--bad)", color: "var(--bad)" }}>
          {loadError}
        </div>
      )}

      {result && (
        <>
          <div className="flex gap-2">
            <button
              className={`btn ${tab === "results" ? "btn-primary" : ""}`}
              onClick={() => setTab("results")}
            >
              Results
            </button>
            <button
              className={`btn ${tab === "risk" ? "btn-primary" : ""}`}
              onClick={() => setTab("risk")}
            >
              What could go wrong
            </button>
          </div>

          {tab === "results" ? (
            <div className="space-y-6">
              <ResultsView result={result} />
               <SaveDecision result={result} />
               <div className="card">
                 <h3 className="mb-3 font-semibold">Network after the change</h3>
                <BDMap
                  warehouses={result.network_summary.warehouses.map((w) => ({
                    name: w.warehouse,
                    latitude: w.latitude,
                    longitude: w.longitude,
                    assigned_demand: w.assigned_demand,
                  }))}
                  customers={result.network_summary.customers || []}
                />
              </div>
              <ExplainPanel runId={result.run.id} />
            </div>
          ) : (
            <RiskView result={result} />
          )}
        </>
      )}
    </div>
  
    </AppShell>
  );
}

function SaveDecision({ result }: { result: ResultOut }) {
  const { currentBusinessId } = useApp();
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function save() {
    if (!currentBusinessId || !result.run?.id) return;
    setBusy(true);
    try {
      await api.createDecision({
        business_id: currentBusinessId,
        run_id: result.run.id,
        question: question.trim() || "Simulated decision",
        recommendation: result.comparison ? "See comparison below." : "See outcome below.",
        assumptions: {},
      });
      setDone(true);
      setOpen(false);
    } catch {
      /* surface nothing fatal */
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="card" style={{ borderColor: "var(--good)" }}>
        Decision saved to your <a className="underline" href="/decisions">Decisions</a> history. Record the actual outcome later to see prediction vs reality.
      </div>
    );
  }

  return (
    <div className="card flex flex-wrap items-center gap-3">
      <div className="font-semibold">Make this a tracked decision</div>
      {open ? (
        <>
          <input
            className="input max-w-md flex-1"
            placeholder="What decision did you test? (e.g. Open Gazipur warehouse)"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button className="btn btn-primary" onClick={save} disabled={busy}>Save</button>
          <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
        </>
      ) : (
        <button className="btn" onClick={() => setOpen(true)} disabled={!result.run?.id}>
          Save this decision
        </button>
      )}
    </div>
  );
}