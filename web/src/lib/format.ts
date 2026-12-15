const COLUMN_LABELS: Record<string, string> = {
  dt: "日期",
  value: "数值",
  channel_id: "渠道",
  channel: "渠道",
  drama_id: "剧集",
  drama_name: "剧集",
  genre: "题材",
  episode_id: "集数",
  episode_no: "集数",
  user_id: "用户",
  campaign_id: "投放计划",
  ad_id: "广告",
  roi: "ROI",
  pay_rate: "付费率",
  finish_rate: "完播率",
};

const ROUTE_LABELS: Record<string, string> = {
  metric: "指标查询",
  nl2sql: "临时取数",
  rag: "口径问答",
  predict: "爆款预测",
  anomaly: "异常归因",
  forecast: "指标预测",
  unsupported: "能力边界",
};

const STAGE_LABELS: Record<string, string> = {
  route: "路由",
  semantic: "指标取数",
  nl2sql: "临时取数",
  rag: "口径检索",
  predict: "爆款预测",
  anomaly: "异常归因",
  forecast: "指标预测",
  unsupported: "能力边界",
  chart: "图表",
  critic: "自检",
  answer: "回答",
};

const CHART_LABELS: Record<string, string> = {
  line: "折线图",
  area: "面积图",
  bar: "柱状图",
  kpi: "指标卡",
  none: "无图表",
};

const ROLE_LABELS: Record<string, string> = {
  viewer: "只读",
  analyst: "分析师",
  admin: "管理员",
};

export function roleLabel(key?: string | null): string {
  return ROLE_LABELS[key || ""] || key || "未知角色";
}

export function columnLabel(key: string): string {
  return COLUMN_LABELS[key] || key;
}

export function routeLabel(key?: string | null): string {
  return ROUTE_LABELS[key || ""] || key || "未知";
}

export function stageLabel(key: string): string {
  return STAGE_LABELS[key] || key;
}

export function chartLabel(key?: string | null): string {
  return CHART_LABELS[key || ""] || key || "图表";
}

export function fmtValue(value: unknown, unit?: string | null): string {
  if (value === null || value === undefined || value === "") return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  switch (unit) {
    case "ratio":
      return `${(num * 100).toFixed(2)}%`;
    case "cnt":
      return num.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
    case "cny":
      return `¥${num.toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })}`;
    case "sec":
      return `${num.toFixed(1)} 秒`;
    case "times":
      return `${num.toFixed(2)} 次`;
    case "days":
      return `${num.toFixed(1)} 天`;
    default:
      return Number.isInteger(num) ? num.toLocaleString("zh-CN") : num.toFixed(4);
  }
}

function compactNumber(num: number): string {
  const abs = Math.abs(num);
  if (abs >= 100_000_000) return `${(num / 100_000_000).toFixed(2)}亿`;
  if (abs >= 10_000) return `${(num / 10_000).toFixed(2)}万`;
  return num.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

export function fmtAxis(value: number, unit?: string | null): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "";
  const num = Number(value);
  if (unit === "ratio") return `${(num * 100).toFixed(1)}%`;
  if (unit === "cny") return `¥${num.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}`;
  if (unit === "sec") return `${num.toFixed(1)}s`;
  return compactNumber(num);
}

export function shortDate(dt?: string | null): string {
  if (!dt) return "—";
  return dt.length >= 10 ? dt.slice(5, 10) : dt;
}

export function fmtChange(value?: number | null): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const pct = Number(value) * 100;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

export function parseAnswer(answer?: string): Array<{ label: string | null; lines: string[] }> {
  if (!answer) return [];
  const lines = answer.replace(/\r\n/g, "\n").split("\n");
  const sections: Array<{ label: string | null; lines: string[] }> = [];
  let current: { label: string | null; lines: string[] } = { label: null, lines: [] };
  const pattern = /^【([^】]+)】\s*(.*)$/;
  for (const line of lines) {
    const match = line.match(pattern);
    if (match) {
      if (current.label || current.lines.some((item) => item.trim())) sections.push(current);
      current = { label: match[1], lines: match[2] ? [match[2]] : [] };
    } else if (line.trim()) {
      current.lines.push(line);
    }
  }
  if (current.label || current.lines.some((item) => item.trim())) sections.push(current);
  return sections;
}
