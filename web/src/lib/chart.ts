export interface Point {
  x: number;
  y: number;
}

export interface Scale {
  min: number;
  max: number;
  ticks: number[];
}

export function round(value: number, digits = 2): number {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

function niceStep(span: number, count: number): number {
  const raw = span / Math.max(1, count);
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  const step = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 5 ? 5 : 10;
  return step * magnitude;
}

/** 把数据范围扩到整齐刻度，返回刻度值与上下界。 */
export function niceScale(values: number[], count = 4): Scale {
  const finite = values.filter((value) => Number.isFinite(value));
  if (!finite.length) return { min: 0, max: 1, ticks: [0, 1] };
  let min = Math.min(...finite);
  let max = Math.max(...finite);
  if (min === max) {
    const pad = Math.abs(min) * 0.1 || 1;
    min -= pad;
    max += pad;
  }
  const step = niceStep(max - min, count);
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let value = lo; value <= hi + step / 2; value += step) {
    ticks.push(round(value, 6));
  }
  return { min: lo, max: hi, ticks };
}

/** Fritsch-Carlson 单调三次插值，保证曲线不过冲。 */
export function monotonePath(points: Point[]): string {
  if (!points.length) return "";
  if (points.length === 1) return `M${round(points[0].x)},${round(points[0].y)}`;

  const n = points.length;
  const dx: number[] = [];
  const slope: number[] = [];
  for (let i = 0; i < n - 1; i += 1) {
    dx[i] = points[i + 1].x - points[i].x;
    slope[i] = dx[i] === 0 ? 0 : (points[i + 1].y - points[i].y) / dx[i];
  }

  const tangent = new Array<number>(n);
  tangent[0] = slope[0];
  tangent[n - 1] = slope[n - 2];
  for (let i = 1; i < n - 1; i += 1) {
    if (slope[i - 1] * slope[i] <= 0) {
      tangent[i] = 0;
    } else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      tangent[i] = (w1 + w2) / (w1 / slope[i - 1] + w2 / slope[i]);
    }
  }

  let path = `M${round(points[0].x)},${round(points[0].y)}`;
  for (let i = 0; i < n - 1; i += 1) {
    const c1x = points[i].x + dx[i] / 3;
    const c1y = points[i].y + (tangent[i] * dx[i]) / 3;
    const c2x = points[i + 1].x - dx[i] / 3;
    const c2y = points[i + 1].y - (tangent[i + 1] * dx[i]) / 3;
    path += `C${round(c1x)},${round(c1y)} ${round(c2x)},${round(c2y)} ${round(points[i + 1].x)},${round(points[i + 1].y)}`;
  }
  return path;
}

/** 把带空值的序列切成连续段，空值处断开。 */
export function segments<T>(values: Array<T | null>): Array<Array<{ index: number; value: T }>> {
  const result: Array<Array<{ index: number; value: T }>> = [];
  let current: Array<{ index: number; value: T }> = [];
  values.forEach((value, index) => {
    if (value === null || value === undefined) {
      if (current.length) result.push(current);
      current = [];
    } else {
      current.push({ index, value });
    }
  });
  if (current.length) result.push(current);
  return result;
}
