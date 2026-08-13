"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ResultOut } from "@/lib/api";
import { formatMoney, formatPercent } from "@/lib/format";

const AXIS = { stroke: "#5b6b8c", fontSize: 11 };
const COL_GRID = "#1f2c45";

function Histogram({ edges, counts, color }: { edges: number[]; counts: number[]; color: string }) {
  const data = counts.slice(0, -1).map((c, i) => ({
    x: edges[i],
    count: c,
  }));
  return (
    <ResponsiveContainer width="100%" height={200}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
        <CartesianGrid stroke={COL_GRID} vertical={false} />
        <XAxis dataKey="x" {...AXIS} tickFormatter={(v) => (v / 1000).toFixed(0) + "k"} />
        <YAxis {...AXIS} width={36} />
        <Tooltip
          contentStyle={{ background: "#0e1626", border: "1px solid #1f2c45", fontSize: 12 }}
          formatter={(v: any) => [v, "runs"]}
        />
        <Bar dataKey="count" fill={color} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export default function ResultsView({ result }: { result: ResultOut }) {
  const cur = result.currency;
  const cmp = result.comparison;
  const baseSummary = result.baseline_summary;

  const profitHist = result.histograms.profit || { edges: [], counts: [] };
  const costHist = result.histograms.total_cost || { edges: [], counts: [] };

  const costComponents = cmp?.cost_components || [];
  const costData = costComponents.map((c) => ({
    name: c.component.replace("cost_", "").replace("_", " "),
    baseline: c.baseline,
    proposed: c.proposed,
    delta: c.delta,
  }));

  const funnelRows = cmp?.rows.filter((r) =>
    ["total_cost", "profit", "average_delivery_time", "late_delivery_rate", "service_level"].includes(
      r.metric
    )
  );

  return (
    <div className="space-y-6">
      {/* Headline metric cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Metric
          label="Annual profit"
          value={formatMoney(result.summary.profit, { currency: cur })}
          delta={cmp ? cmp.rows.find((r) => r.metric === "profit")?.delta_pct : undefined}
          base={baseSummary?.profit}
          cur={cur}
        />
        <Metric
          label="Annual cost"
          value={formatMoney(result.summary.total_cost, { currency: cur })}
          delta={cmp ? cmp.rows.find((r) => r.metric === "total_cost")?.delta_pct : undefined}
          base={baseSummary?.total_cost}
          cur={cur}
        />
        <Metric
          label="Avg delivery time"
          value={`${result.summary.average_delivery_time.toFixed(1)} h`}
          delta={cmp ? cmp.rows.find((r) => r.metric === "average_delivery_time")?.delta_pct : undefined}
        />
        <Metric
          label="Late deliveries"
          value={formatPercent(result.summary.late_delivery_rate)}
          delta={cmp ? cmp.rows.find((r) => r.metric === "late_delivery_rate")?.delta_pct : undefined}
        />
      </div>

      {cmp && (
        <div className="card">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="font-semibold">vs current network</h3>
            <span className="chip">
              profit improves in {formatPercent(cmp.probability_profit_improves, 0)}
            </span>
          </div>
          <div className="space-y-2">
            {funnelRows?.map((r) => (
              <FunnelRow key={r.metric} row={r} cur={cur} />
            ))}
          </div>
          <div className="muted mt-3 text-xs">
            Comparison uses common random numbers: every paired future faced the same demand, fuel and
            disruption. Improvement probability is the share of those pairs where the proposal won.
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="card">
          <div className="mb-2 font-semibold">Profit distribution</div>
          <div className="muted mb-2 text-xs">
            ±{formatMoney(result.percentiles.profit?.uncertainty || 0, {
              currency: cur,
              compact: true,
            })}{" "}
            Monte Carlo sampling error (2×SEM)
          </div>
          <Histogram edges={profitHist.edges} counts={profitHist.counts} color="#10b981" />
        </div>
        <div className="card">
          <div className="mb-2 font-semibold">Cost distribution</div>
          <Histogram edges={costHist.edges} counts={costHist.counts} color="#3b82f6" />
        </div>
      </div>

      {costData.length > 0 && (
        <div className="card">
          <div className="mb-2 font-semibold">Where the money moves</div>
          <ResponsiveContainer width="100%" height={Math.max(180, costData.length * 38)}>
            <BarChart data={costData} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
              <CartesianGrid stroke={COL_GRID} horizontal={false} />
              <XAxis {...AXIS} tickFormatter={(v) => (v / 1000).toFixed(0) + "k"} />
              <YAxis dataKey="name" {...AXIS} width={96} type="category" />
              <Tooltip
                contentStyle={{ background: "#0e1626", border: "1px solid #1f2c45", fontSize: 12 }}
                formatter={(v: any) => formatMoney(v, { currency: cur })}
              />
              <ReferenceLine x={0} stroke="#5b6b8c" />
              <Bar dataKey="delta" name="change">
                {costData.map((d, i) => (
                  <Cell key={i} fill={d.delta < 0 ? "#34d399" : "#ef4444"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="muted mt-2 text-xs">Bars show annual cost change per component.</div>
        </div>
      )}
    </div>
  );
}

function Metric({
  label,
  value,
  delta,
  base,
  cur,
}: {
  label: string;
  value: string;
  delta?: number;
  base?: number;
  cur?: string;
}) {
  const good = delta !== undefined ? (label.includes("cost") || label.includes("delivery") || label.includes("Late") ? delta < 0 : delta > 0) : undefined;
  return (
    <div className="card">
      <div className="label">{label}</div>
      <div className="stat">{value}</div>
      {delta !== undefined && (
        <div className={`text-sm ${good ? "badge-good" : "badge-bad"}`}>
          {delta >= 0 ? "+" : ""}
          {delta.toFixed(1)}% {good ? "▲" : "▼"}
        </div>
      )}
      {base !== undefined && cur && (
        <div className="muted text-xs">base {formatMoney(base, { currency: cur, compact: true })}</div>
      )}
    </div>
  );
}

function FunnelRow({ row, cur }: { row: any; cur?: string }) {
  const improved = row.improved;
  const fmt = (v: number) => {
    if (cur && (row.metric === "total_cost" || row.metric === "profit"))
      return formatMoney(v, { currency: cur, compact: true });
    if (row.metric === "late_delivery_rate" || row.metric === "service_level")
      return formatPercent(v);
    if (row.metric === "average_delivery_time") return `${v.toFixed(1)}h`;
    return v.toFixed(1);
  };
  return (
    <div className="flex items-center justify-between rounded-lg px-3 py-2 text-sm" style={{ background: "#0a1322" }}>
      <span className="muted">{row.metric.replace(/_/g, " ")}</span>
      <span className="tabular-nums">
        {fmt(row.baseline)} → <span className="font-semibold">{fmt(row.proposed)}</span>
      </span>
      <span className={`w-24 text-right ${improved ? "badge-good" : "badge-bad"}`}>
        {row.delta_pct >= 0 ? "+" : ""}
        {row.delta_pct.toFixed(1)}%
        <span className="muted"> ({formatPercent(row.probability_of_improvement, 0)})</span>
      </span>
    </div>
  );
}
