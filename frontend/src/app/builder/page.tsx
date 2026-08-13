"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useApp } from "@/lib/store";
import AppShell from "@/components/AppShell";
import { api, InterpretResponse } from "@/lib/api";
import { CHANGE_LABELS } from "@/lib/changes";

const EXAMPLES = [
  "Open a new warehouse in Gazipur with 25,000 units capacity",
  "Add 4 delivery vehicles to the fleet",
  "Increase Dhaka demand by 20%",
  "Fuel price goes up by 30%",
  "Expand the Narayanganj DC capacity by 50%",
  "Close the Chattogram DC",
];

export default function BuilderPage() {
  const router = useRouter();
  const { currentBusinessId, setRun } = useApp();
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<InterpretResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function interpret() {
    if (!currentBusinessId || !text.trim()) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const r = await api.interpret({ business_id: currentBusinessId, text });
      setResult(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "interpret failed");
    } finally {
      setLoading(false);
    }
  }

  async function createAndRun() {
    if (!result || !result.changes.length || !currentBusinessId) return;
    const scenario = await api.createScenario({
      business_id: currentBusinessId,
      name: result.scenario_name || "What-if scenario",
      description: result.summary,
      changes: result.changes,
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
  }

  return (
    <AppShell>
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">What-If Builder</h1>
        <p className="muted text-sm">
          Describe a decision in plain words. We turn it into precise, editable parameters — no
          guessing, no made-up numbers.
        </p>
      </div>

      <div className="card space-y-3">
        <div className="label">Your decision</div>
        <textarea
          className="input"
          rows={3}
          placeholder="e.g. What if I open a new warehouse in Gazipur with 25,000 units of capacity?"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="flex flex-wrap gap-2">
          {EXAMPLES.map((ex) => (
            <button key={ex} className="chip" onClick={() => setText(ex)}>
              {ex}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <button className="btn btn-primary" onClick={interpret} disabled={loading || !text.trim()}>
            {loading ? "Interpreting…" : "Interpret"}
          </button>
        </div>
        {error && (
          <div className="text-sm" style={{ color: "var(--bad)" }}>
            {error}
          </div>
        )}
      </div>

      {result && (
        <div className="card space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">{result.understood ? result.scenario_name : "Need a bit more detail"}</h2>
            <span className="chip">{result.mode}</span>
          </div>

          {result.summary && <p className="text-sm muted">{result.summary}</p>}

          {result.warnings.length > 0 && (
            <div
              className="rounded-lg p-3 text-sm"
              style={{ background: "#2a2410", color: "var(--warn)" }}
            >
              {result.warnings.map((w, i) => (
                <div key={i}>⚠ {w}</div>
              ))}
            </div>
          )}

          {result.changes.length > 0 && (
            <div>
              <div className="label">Parsed changes (all editable)</div>
              <ul className="space-y-1 text-sm">
                {result.changes.map((c, i) => (
                  <li key={i} className="flex items-center gap-2">
                    <span className="chip">{CHANGE_LABELS[c.type] || c.type}</span>
                    <code className="muted">{JSON.stringify(c)}</code>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {result.needs_clarification && (
            <div className="space-y-2">
              <div className="label">Please clarify</div>
              {result.clarifications.map((c, i) => (
                <div key={i} className="flex items-center gap-2 text-sm">
                  <span className="muted w-40">{c.question}</span>
                  {c.kind === "choice" && (
                    <select className="input max-w-xs">
                      {c.options.map((o) => (
                        <option key={o}>{o}</option>
                      ))}
                    </select>
                  )}
                </div>
              ))}
            </div>
          )}

          {result.understood && result.changes.length > 0 && (
            <button className="btn btn-primary" onClick={createAndRun}>
              Create scenario & simulate
            </button>
          )}
          {result.understood && result.changes.length === 0 && (
            <div className="muted text-sm">Add at least one change to simulate this scenario.</div>
          )}
        </div>
      )}
    </div>
  
    </AppShell>
  );
}