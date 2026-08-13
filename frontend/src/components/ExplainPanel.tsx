"use client";

import { useState } from "react";
import { api, ExplainResponse } from "@/lib/api";

const QUESTIONS = [
  "Why did this perform better?",
  "What is the biggest risk?",
  "Why did costs change?",
  "When does this decision backfire?",
];

export default function ExplainPanel({ runId }: { runId: string }) {
  const [question, setQuestion] = useState(QUESTIONS[0]);
  const [resp, setResp] = useState<ExplainResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask() {
    setLoading(true);
    setError(null);
    setResp(null);
    try {
      const r = await api.explain({ run_id: runId, question });
      setResp(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "explain failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="card space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">Explanation (grounded in the results)</h3>
        {resp && <span className="chip">{resp.mode}</span>}
      </div>

      <div className="flex flex-wrap gap-2">
        {QUESTIONS.map((q) => (
          <button key={q} className="chip" onClick={() => setQuestion(q)}>
            {q}
          </button>
        ))}
      </div>

      <textarea
        className="input"
        rows={2}
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
      />
      <button className="btn btn-primary" onClick={ask} disabled={loading}>
        {loading ? "Thinking…" : "Explain"}
      </button>

      {error && <div className="text-sm" style={{ color: "var(--bad)" }}>{error}</div>}

      {resp && (
        <div className="space-y-2">
          <p className="whitespace-pre-line text-sm leading-relaxed">{resp.text}</p>
          <div className="text-xs muted">
            {resp.mode_detail}
            {resp.mode === "llm_fallback" && " The AI is never allowed to cite numbers the simulation did not produce."}
          </div>
        </div>
      )}
    </div>
  );
}
