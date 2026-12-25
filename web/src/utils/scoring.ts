import type { NewsItem } from '../data/types';
import { svgEl } from './dom';

const SEV_WEIGHT: Record<string, number> = {
  P0: 10,
  P1: 5,
  P2: 2,
  P3: 1,
};

export interface RegionRisk {
  code: string;
  score: number;
  prevScore: number;
  delta: number;
  count: number;
  level: 'low' | 'mid' | 'high';
}

export function computeRegionRisks(items: NewsItem[], nowMs: number = Date.now()): RegionRisk[] {
  const h24 = 24 * 60 * 60 * 1000;
  const h48 = 48 * 60 * 60 * 1000;
  const cur = new Map<string, { score: number; count: number }>();
  const prev = new Map<string, number>();

  for (const item of items) {
    const ts = Date.parse(item.fetched_at || '');
    if (Number.isNaN(ts)) continue;
    const age = nowMs - ts;
    if (age < 0 || age > h48) continue;
    const regions = (item.regions || []).filter((r) => r && r !== 'GLOBAL');
    if (!regions.length) continue;
    const weight = SEV_WEIGHT[item.importance_level] ?? 1;
    for (const code of regions) {
      if (age <= h24) {
        const entry = cur.get(code) || { score: 0, count: 0 };
        entry.score += weight;
        entry.count += 1;
        cur.set(code, entry);
      } else {
        prev.set(code, (prev.get(code) || 0) + weight);
      }
    }
  }

  const risks: RegionRisk[] = [];
  for (const [code, data] of cur.entries()) {
    const prevScore = prev.get(code) || 0;
    const level: RegionRisk['level'] = data.score >= 30 ? 'high' : data.score >= 12 ? 'mid' : 'low';
    risks.push({
      code,
      score: data.score,
      prevScore,
      delta: data.score - prevScore,
      count: data.count,
      level,
    });
  }
  risks.sort((a, b) => b.score - a.score || b.count - a.count);
  return risks;
}

export function buildSparklineSvg(
  values: number[],
  width = 52,
  height = 18,
  color = '#2dd4a8',
): SVGSVGElement {
  const clean = values.filter((v) => typeof v === 'number' && Number.isFinite(v));
  const svg = svgEl('svg', {
    class: 'sparkline-svg',
    width: String(width),
    height: String(height),
    viewBox: `0 0 ${width} ${height}`,
    'aria-hidden': 'true',
  });
  if (clean.length === 0) return svg;
  if (clean.length === 1) {
    const y = (height / 2).toFixed(1);
    svg.appendChild(svgEl('line', { x1: '1', y1: y, x2: String(width - 1), y2: y, stroke: color, 'stroke-width': '1.2', 'stroke-opacity': '0.5' }));
    return svg;
  }
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const span = max - min || 1;
  const pad = 2;
  const pts = clean.map((v, i) => {
    const x = pad + (i / (clean.length - 1)) * (width - pad * 2);
    const y = height - pad - ((v - min) / span) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  svg.appendChild(
    svgEl('polyline', {
      fill: 'none',
      stroke: color,
      'stroke-width': '1.4',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      points: pts.join(' '),
    }),
  );
  const last = pts[pts.length - 1].split(',');
  svg.appendChild(svgEl('circle', { cx: last[0], cy: last[1], r: '1.8', fill: color }));
  return svg;
}

export function formatPrice(price: number | null, unit?: string): string {
  if (price === null || !Number.isFinite(price)) return '—';
  const digits = price >= 1000 ? 1 : price >= 10 ? 2 : 3;
  const formatted = price.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return unit ? `${formatted}${unit}` : formatted;
}

export function formatDeltaPct(pct: number | null): { text: string; cls: string } {
  if (pct === null || !Number.isFinite(pct)) return { text: '—', cls: 'chg-flat' };
  const sign = pct > 0 ? '+' : '';
  const cls = pct > 0 ? 'chg-up' : pct < 0 ? 'chg-down' : 'chg-flat';
  return { text: `${sign}${pct.toFixed(2)}%`, cls };
}
