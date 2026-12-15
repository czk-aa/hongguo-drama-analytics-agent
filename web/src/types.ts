export interface Health {
  status: string;
  today: string;
  llm: boolean;
  metric_count: number;
  auth: boolean;
}

export interface Session {
  auth: boolean;
  authenticated: boolean;
  name: string | null;
  role: string | null;
  channels: string[];
  scoped: boolean;
}

export interface DashboardIndex {
  key: string;
  title: string;
  subtitle?: string;
  kpi_count: number;
  trend_count: number;
  table_count: number;
}

export interface ChartSpec {
  chart_type?: string;
  spec?: Record<string, unknown> | null;
  reason?: string;
  valid?: boolean;
}

export interface Kpi {
  metric_id: string;
  name: string;
  value: number | null;
  display: string;
  unit: string;
  mode: string;
  mode_label: string;
  as_of?: string | null;
  sql: string;
  footnote: string;
}

export interface TrendRow {
  dt: string;
  value: number | null;
}

export interface Trend {
  metric_id: string;
  name: string;
  title: string;
  unit: string;
  rows: TrendRow[];
  svg?: string;
  chart?: ChartSpec;
  footnote: string;
  sql: string;
}

export interface TableColumn {
  key: string;
  label: string;
  unit: string;
  mode: string;
  mode_label: string;
}

export interface DashTable {
  title: string;
  dim: string;
  dim_label: string;
  columns: TableColumn[];
  rows: Record<string, unknown>[];
  limit: number;
  sqls: string[];
  footnotes: string[];
}

export interface AlertEvent {
  dt: string;
  brief: string;
  level: string;
  metric_id?: string;
  metric_name?: string;
  methods?: string[];
  value_display?: string;
  change_display?: string;
  attribution?: {
    dim?: string;
    label?: string;
    contribution?: number | null;
    rows?: Array<Record<string, unknown>>;
  } | null;
}

export interface Alerts {
  available?: boolean;
  count: number;
  title: string;
  note: string;
  window: { start: string; end: string; history_days: number };
  events: AlertEvent[];
  scanned_metrics?: string[];
}

export interface PredictionRow {
  drama_id?: string;
  drama_name?: string;
  genre?: string;
  first_dt?: string;
  probability?: number;
  probability_display?: string;
  actual_known?: boolean;
  actual_hit?: boolean;
  actual_display?: string;
  actual_play?: number;
  [key: string]: unknown;
}

export interface Prediction {
  available: boolean;
  title?: string;
  reason?: string | null;
  candidates?: number;
  window?: { start: string; end: string; days: number };
  censored_cut?: number;
  model?: Record<string, unknown>;
  verified?: Record<string, unknown>;
  rows?: PredictionRow[];
}

export interface DashboardData {
  key: string;
  title: string;
  subtitle?: string;
  start: string;
  end: string;
  days: number;
  kpis: Kpi[];
  trends: Trend[];
  tables: DashTable[];
  alerts?: Alerts | null;
  prediction?: Prediction | null;
}

export interface CriticIssue {
  level: string;
  message: string;
}

export interface Critic {
  ok?: boolean;
  summary?: string;
  issues?: CriticIssue[];
}

export interface AskDone {
  question?: string;
  trace_id?: string;
  today?: string;
  route?: string;
  route_reason?: string;
  confidence?: number;
  metric_id?: string;
  metric_name?: string;
  answer?: string;
  sql?: string;
  columns?: string[];
  row_count?: number;
  unit?: string;
  rows?: Record<string, unknown>[];
  series?: TrendRow[];
  prediction?: Prediction | null;
  anomalies?: unknown;
  forecast?: unknown;
  chart?: ChartSpec | null;
  critic?: Critic | null;
  errors?: string[];
  slots?: Record<string, unknown>;
  per_day_mean?: boolean;
}

export interface StageEvent {
  node: string;
  route?: string;
  route_reason?: string;
  confidence?: number;
  metric_id?: string;
  metric_name?: string;
  sql?: string;
  row_count?: number;
  attempts?: number;
  chart_type?: string;
  reason?: string;
  valid?: boolean;
  critic?: Critic;
  answer?: string;
  guard?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  question?: string;
  stages: StageEvent[];
  done?: AskDone;
  error?: string;
  startedAt?: number;
  elapsed?: number;
}
