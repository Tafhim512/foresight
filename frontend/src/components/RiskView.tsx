"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ResultOut } from "@/lib/api";
import { formatMoney, formatPercent } from "@/lib/format";

export default function RiskView({ result }: { result: ResultOut }) {
  const risk = result.risk;
  const cur = result.currency;

  const tornado = risk.drivers
    .filter((d) => d.label !== "Demand level")
    .map((d) => ({
      label: d.label,
      impact: d.impact,
      direction: d.direction,
    }));

  return (
    <div className="space-y-6">
      <div className="card">
        <h3 className="mb-3 font-semibold">What moves the outcome</h3>
        <ResponsiveContainer width="100%" height={Math.max(160, tornado.length * 46)}>
          <BarChart data={tornado} layout="vertical" margin={{ left: 8, right: 16 }}>
            <CartesianGrid stroke="#1f2c45" horizontal={false} />
            <XAxis {...{ stroke: "#5b6b8c", fontSize: 11 }} tickFormatter={(v) => (v / 1000).toFixed(0) + "k"} />
            <YAxis dataKey="label" {...{ stroke: "#5b6b8c", fontSize: 11 }} width={120} type="category" />
            <Tooltip
              contentStyle={{ background: "#0e1626", border: "1px solid #1f2c45", fontSize: 12 }}
              formatter={(v: any) => formatMoney(v, { currency: cur })}
            />
            <ReferenceLine x={0} stroke="#5b6b8c" />
            <Bar dataKey="impact" name="profit swing">
              {tornado.map((d, i) => (
                <Cell key={i} fill={d.direction === "increases" ? "#ef4444" : "#34d399"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
        <div className="muted mt-2 text-xs">
          Each bar is how much annual profit swings between the lowest and highest quintile of that
          driver. Red = the driver raises cost / lowers profit; green = it helps.
        </div>
      </div>

      {risk.disruption && (
        <div className="card">
          <h3 className="mb-2 font-semibold">Supplier disruption</h3>
          <div className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
            <div>
              <div className="label">Futures hit</div>
              <div className="stat">{formatPercent(risk.disruption.share_of_runs, 1)}</div>
            </div>
            <div>
              <div className="label">Profit impact</div>
              <div className="stat">{formatMoney(risk.disruption.profit_impact, { currency: cur })}</div>
            </div>
            <div>
              <div className="label">Service (disrupted)</div>
              <div className="stat">{formatPercent(risk.disruption.mean_service_level_disrupted, 1)}</div>
            </div>
            <div>
              <div className="label">Service (normal)</div>
              <div className="stat">{formatPercent(risk.disruption.mean_service_level_normal, 1)}</div>
            </div>
          </div>
        </div>
      )}

      <div className="card">
        <h3 className="mb-3 font-semibold">Where it breaks</h3>
        {risk.warnings.length === 0 ? (
          <div className="muted text-sm">No structural strain detected at this scale.</div>
        ) : (
          <div className="space-y-2">
            {risk.warnings.map((w, i) => (
              <div key={i} className="rounded-lg p-3 text-sm" style={{ background: "#0a1322" }}>
                <div className="font-medium">
                  {w.title} <span className="chip ml-2">{formatPercent(w.share_of_runs, 1)} of futures</span>
                </div>
                <div className="muted mt-1">{w.detail}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {risk.thresholds && risk.thresholds.length > 0 && (
        <div className="card">
          <h3 className="mb-2 font-semibold">When this decision stops paying off</h3>
          <div className="space-y-1 text-sm">
            {risk.thresholds.map((t, i) => (
              <div key={i} className="flex items-center justify-between rounded-lg p-2" style={{ background: "#0a1322" }}>
                <span className="muted">{t.label}</span>
                <span>
                  above <b>{t.comparison === "baseline" ? "baseline" : "break-even"}</b> when {t.label.toLowerCase()}{" "}
                  &gt; {t.threshold} ({formatPercent(t.share_of_runs, 1)} of futures)
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
