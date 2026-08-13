export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") || "http://localhost:8000";

export type UUID = string;

export interface BusinessSummary {
  id: UUID;
  name: string;
  currency: string;
  is_demo: boolean;
  created_at: string;
  warehouse_count: number;
  customer_count: number;
  vehicle_count: number;
  daily_orders: number;
  daily_demand_units: number;
}

export interface Warehouse {
  id: UUID;
  business_id: UUID;
  name: string;
  latitude: number;
  longitude: number;
  capacity: number;
  current_inventory: number;
  operating_cost: number;
  is_active: boolean;
}

export interface Customer {
  id: UUID;
  business_id: UUID;
  name: string;
  latitude: number;
  longitude: number;
  daily_demand: number;
  priority: number;
  region: string | null;
}

export interface Vehicle {
  id: UUID;
  business_id: UUID;
  name: string;
  capacity: number;
  operating_cost: number;
  speed: number;
  fixed_daily_cost: number;
  home_warehouse_id: UUID | null;
}

export interface ScenarioOut {
  id: UUID;
  business_id: UUID;
  name: string;
  description: string;
  changes: any[];
  is_baseline: boolean;
  source: string;
  created_at: string;
}

export interface RunStatus {
  id: UUID;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  completed_runs: number;
  number_of_runs: number;
  progress: number;
  error: string | null;
  scenario_name: string;
}

export interface MetricStats {
  mean: number;
  median: number;
  std: number;
  min: number;
  max: number;
  p5: number;
  p10: number;
  p25: number;
  p75: number;
  p90: number;
  p95: number;
  uncertainty: number;
}

export interface ComparisonRow {
  metric: string;
  baseline: number;
  proposed: number;
  delta: number;
  delta_pct: number;
  lower_is_better: boolean;
  improved: boolean;
  probability_of_improvement: number;
}

export interface RiskWarning {
  kind: string;
  title: string;
  detail: string;
  share_of_runs: number;
}

export interface RiskDriver {
  label: string;
  impact: number;
  direction: string;
  buckets: any[];
}

export interface RiskReport {
  drivers: RiskDriver[];
  cost_drivers: any[];
  disruption: any | null;
  worst_decile: any;
  thresholds: any[];
  warnings: RiskWarning[];
}

export interface PerWarehouse {
  warehouse: string;
  delivered_units: number;
  lost_units: number;
  transport_cost: number;
  avg_inventory: number;
  vehicle_days: number;
  customer_count: number;
  assigned_demand: number;
  mean_distance_km: number;
  vehicles: number;
  capacity: number;
  latitude: number | null;
  longitude: number | null;
}

export interface NetworkSummary {
  warehouses: Array<{
    warehouse: string;
    latitude: number;
    longitude: number;
    customer_count: number;
    assigned_demand: number;
    mean_distance_km: number;
    max_distance_km: number;
    vehicles: number;
    capacity: number;
  }>;
  customer_count: number;
  vehicle_count: number;
  total_daily_demand: number;
  total_capacity: number;
  customers?: Array<{
    name: string;
    latitude: number;
    longitude: number;
    daily_demand: number;
    warehouse: string | null;
  }>;
}

export interface ResultOut {
  run: any;
  scenario: ScenarioOut;
  currency: string;
  metrics: Record<string, MetricStats>;
  summary: Record<string, number>;
  percentiles: Record<string, MetricStats>;
  histograms: Record<string, { edges: number[]; counts: number[] }>;
  per_warehouse: PerWarehouse[];
  drivers: any;
  risk: RiskReport;
  comparison: {
    runs_compared: number;
    method: string;
    rows: ComparisonRow[];
    cost_components: Array<{
      component: string;
      baseline: number;
      proposed: number;
      delta: number;
    }>;
    profit_delta: MetricStats;
    probability_profit_improves: number;
    probability_cost_decreases: number;
  } | null;
  network_summary: NetworkSummary;
  baseline_summary?: Record<string, number> | null;
}

export interface InterpretResponse {
  understood: boolean;
  mode: string;
  mode_detail: string;
  scenario_name: string;
  summary: string;
  changes: any[];
  needs_clarification: boolean;
  clarifications: Array<{
    field: string;
    question: string;
    kind: string;
    options: string[];
  }>;
  warnings: string[];
}

export interface ExplainResponse {
  text: string;
  mode: string;
  mode_detail: string;
  grounded_facts: any;
}

export interface AgentProposal {
  agent: string;
  goal: string;
  title: string;
  rationale: string;
  changes: any[];
  change_text: string[];
  finance_verdict: "approved" | "vetoed";
  finance_reason: string;
  measured: Record<string, number> | null;
  delta_vs_baseline: Record<string, number> | null;
  probability_profit_improves?: number;
  rank?: number;
}

export interface AgentCycle {
  baseline: Record<string, number>;
  currency: string;
  proposals: AgentProposal[];
  runs_per_proposal: number;
  note: string;
}

export interface ReadinessOut {
  warehouse_count: number;
  customer_count: number;
  vehicle_count: number;
  readiness_pct: number;
  known_pct: number;
  assumed_pct: number;
  missing_pct: number;
  findings: string[];
}

export interface DecisionOut {
  id: UUID;
  business_id: UUID;
  scenario_id: UUID | null;
  run_id: UUID | null;
  analysis_id: UUID | null;
  question: string;
  recommendation: string;
  assumptions: Record<string, any>;
  created_at: string;
  predicted: Record<string, number> | null;
  actual: Record<string, number> | null;
  error_pct: Record<string, number> | null;
}

export interface ActualOut {
  id: UUID;
  decision_id: UUID;
  run_id: UUID | null;
  recorded_cost: number | null;
  recorded_profit: number | null;
  recorded_delivery_time: number | null;
  recorded_late_rate: number | null;
  note: string | null;
  recorded_at: string;
}

async function uploadCSV<T>(path: string, file: File): Promise<T> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}${path}`, { method: "POST", body: fd, cache: "no-store" });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      detail = body.detail || detail;
      if (Array.isArray(detail)) detail = JSON.stringify(detail);
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      detail = body.detail || detail;
      if (Array.isArray(detail)) detail = JSON.stringify(detail);
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<any>("/api/health"),
  aiStatus: () => request<any>("/api/ai/status"),
  locations: () => request<{ locations: string[] }>("/api/ai/locations"),

  listBusinesses: () => request<BusinessSummary[]>("/api/businesses"),
  resetDemo: () => request<BusinessSummary>("/api/demo/reset", { method: "POST" }),
  getDemo: () => request<BusinessSummary | null>("/api/demo"),
  getNetwork: (id: UUID) =>
    request<{ business: any; warehouses: Warehouse[]; customers: Customer[]; vehicles: Vehicle[] }>(
      `/api/businesses/${id}/network`
    ),

  listScenarios: (bid: UUID) =>
    request<ScenarioOut[]>(`/api/scenarios?business_id=${bid}`),
  listRuns: (bid: UUID) =>
    request<any[]>(`/api/runs?business_id=${bid}&limit=10`),
  createScenario: (payload: any) => request<ScenarioOut>("/api/scenarios", {
    method: "POST",
    body: JSON.stringify(payload),
  }),

  createRun: (payload: any) => request<any>("/api/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  runStatus: (id: UUID) => request<RunStatus>(`/api/runs/${id}/status`),
  getResults: (id: UUID, raw = false) =>
    request<ResultOut>(`/api/runs/${id}/results?include_raw=${raw}`),
  cancelRun: (id: UUID) => request<any>(`/api/runs/${id}/cancel`, { method: "POST" }),

  interpret: (payload: { business_id: UUID; text: string }) =>
    request<InterpretResponse>("/api/ai/interpret", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  explain: (payload: { run_id: UUID; question: string }) =>
    request<ExplainResponse>("/api/ai/explain", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  agentRoster: () => request<any>("/api/agents/roster"),
  agentPropose: (payload: { business_id: UUID; number_of_runs?: number; duration_days?: number }) =>
    request<AgentCycle>("/api/agents/propose", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createBusiness: (payload: { name: string; currency: string }) =>
    request<BusinessSummary>("/api/businesses", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  importWarehouses: (bid: UUID, file: File) =>
    uploadCSV<{ imported: number; replaced: boolean }>(
      `/api/businesses/${bid}/warehouses/import`,
      file
    ),
  importVehicles: (bid: UUID, file: File) =>
    uploadCSV<{ imported: number; replaced: boolean }>(
      `/api/businesses/${bid}/vehicles/import`,
      file
    ),
  importCustomers: (bid: UUID, file: File) =>
    uploadCSV<{ imported: number; replaced: boolean }>(
      `/api/businesses/${bid}/customers/import`,
      file
    ),
  getReadiness: (bid: UUID) => request<ReadinessOut>(`/api/businesses/${bid}/readiness`),

  createDecision: (payload: {
    business_id: UUID;
    run_id?: UUID | null;
    scenario_id?: UUID | null;
    question: string;
    recommendation: string;
    assumptions?: Record<string, any>;
  }) => request<DecisionOut>("/api/decisions", { method: "POST", body: JSON.stringify(payload) }),
  listDecisions: (bid: UUID) =>
    request<DecisionOut[]>(`/api/decisions?business_id=${bid}`),
  getDecision: (id: UUID) =>
    request<DecisionOut>(`/api/decisions/${id}`),
  recordActual: (id: UUID, payload: Record<string, any>) =>
    request<DecisionOut>(`/api/decisions/${id}/actual`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // ---- Decision analysis (proactive decide flow) ----
  prepareDecision: (payload: {
    business_id: UUID;
    question?: string;
    title?: string;
    decision_kind?: string;
    changes: any[];
    assumptions?: any[] | null;
  }) => request<any>("/api/decisions/prepare", { method: "POST", body: JSON.stringify(payload) }),
  analyzeDecision: (payload: {
    business_id: UUID;
    question?: string;
    title?: string;
    decision_kind?: string;
    changes: any[];
    assumptions?: any[] | null;
    n_runs?: number;
    alt_runs?: number;
    sweep_runs?: number;
  }) => request<{ analysis_id: UUID; decision_id: UUID }>("/api/decisions/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  analysisStatus: (id: UUID) => request<any>(`/api/decisions/analysis/${id}/status`),
  getAnalysis: (id: UUID) => request<any>(`/api/decisions/analysis/${id}`),
  cancelAnalysis: (id: UUID) =>
    request<any>(`/api/decisions/analysis/${id}/cancel`, { method: "POST" }),

  scanSignals: (bid: UUID) =>
    request<any>(`/api/decisions/signals/${bid}`, { method: "POST" }),
  listSignals: (bid: UUID) => request<any>(`/api/decisions/${bid}/signals`),

  inspectCSV: (bid: UUID, kind: string, file: File) =>
    uploadCSV<any>(`/api/data/${bid}/${kind}/inspect`, file),
  importCustomersFlex: (bid: UUID, file: File, replace = false) =>
    uploadCSV<any>(`/api/data/${bid}/customers/import?replace=${replace}`, file),
  importWarehousesFlex: (bid: UUID, file: File, replace = false) =>
    uploadCSV<any>(`/api/data/${bid}/warehouses/import?replace=${replace}`, file),
  importVehiclesFlex: (bid: UUID, file: File, replace = false) =>
    uploadCSV<any>(`/api/data/${bid}/vehicles/import?replace=${replace}`, file),
};
