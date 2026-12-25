import { geoNaturalEarth1, geoPath } from 'd3-geo';
import { feature } from 'topojson-client';
import type { Topology, GeometryCollection } from 'topojson-specification';
import worldData from 'world-atlas/countries-110m.json';
import { tr } from '../data/i18n';
import type { AppState } from '../state/store';
import { el, svgEl } from '../utils/dom';
import { computeRegionRisks, type RegionRisk } from '../utils/scoring';

// ISO 3166-1 numeric -> NewsWire region code
const ISO_TO_REGION: Record<string, string> = {
  '840': 'US',
  '156': 'CN',
  '158': 'TW',
  '344': 'HK',
  '392': 'JP',
  '410': 'KR',
  '826': 'UK',
  '804': 'UA',
  '643': 'RU',
  '376': 'IL',
  '364': 'IR',
  '682': 'SA',
  '356': 'IN',
  '702': 'SG',
  // EU core members
  '276': 'EU',
  '250': 'EU',
  '380': 'EU',
  '724': 'EU',
  '528': 'EU',
  '056': 'EU',
  '616': 'EU',
  '752': 'EU',
  '040': 'EU',
  '300': 'EU',
  '372': 'EU',
  '620': 'EU',
  '208': 'EU',
  '246': 'EU',
  '203': 'EU',
  '348': 'EU',
  '642': 'EU',
  // Middle East
  '784': 'ME',
  '634': 'ME',
  '368': 'ME',
  '400': 'ME',
  '422': 'ME',
  '760': 'ME',
  '887': 'ME',
  '512': 'ME',
  '414': 'ME',
  '818': 'ME',
  '792': 'ME',
};

const HOTSPOT_COORDS: Record<string, [number, number]> = {
  US: [-98, 39],
  HK: [114.17, 22.32],
  CN: [110, 34],
  TW: [120.96, 23.7],
  JP: [138.25, 36.2],
  KR: [127.77, 35.9],
  UK: [-1.5, 52.8],
  EU: [10.4, 50.0],
  UA: [31.2, 49.0],
  RU: [60.0, 58.0],
  IL: [35.0, 31.5],
  IR: [53.7, 32.4],
  SA: [45.1, 24.2],
  ME: [43.0, 29.0],
  IN: [78.9, 21.5],
  SG: [103.82, 1.35],
};

function riskFill(risk: RegionRisk | undefined): string {
  if (!risk) return '#182426';
  if (risk.level === 'high') return '#8f2e34';
  if (risk.level === 'mid') return '#8a6220';
  return '#1f5a4b';
}

function pinColor(risk: RegionRisk): string {
  if (risk.level === 'high') return '#ff5c5c';
  if (risk.level === 'mid') return '#f5b14c';
  return '#2dd4a8';
}

const topo = worldData as unknown as Topology<{ countries: GeometryCollection }>;
const countriesGeo = feature(topo, topo.objects.countries);

export function renderGeoMapPanel(
  state: AppState,
  onSelectRegion: (code: string) => void,
): HTMLElement {
  const lang = state.lang;
  const risks = computeRegionRisks(state.dataset?.items || []);
  const riskMap = new Map(risks.map((r) => [r.code, r]));

  const width = 340;
  const height = 185;
  const projection = geoNaturalEarth1().fitExtent(
    [
      [4, 4],
      [width - 4, height - 4],
    ],
    countriesGeo,
  );
  const pathGen = geoPath(projection);

  const svg = svgEl('svg', {
    class: 'geo-map-svg',
    viewBox: `0 0 ${width} ${height}`,
    role: 'img',
    'aria-label': tr(lang, 'geo_title'),
  });

  svg.appendChild(svgEl('rect', { width: String(width), height: String(height), fill: '#0b1011' }));

  const countriesGroup = svgEl('g');
  for (const feat of countriesGeo.features) {
    const d = pathGen(feat);
    if (!d) continue;
    const rawId = String(feat.id ?? '').padStart(3, '0');
    const code = ISO_TO_REGION[rawId];
    const risk = code ? riskMap.get(code) : undefined;
    const isActive = Boolean(code && state.region === code);
    const pathEl = svgEl('path', {
      d,
      class: `geo-country${isActive ? ' is-active' : ''}`,
      fill: riskFill(risk),
      onclick: code ? () => onSelectRegion(code === state.region ? '' : code) : undefined,
    });
    if (code) {
      const label = tr(lang, `region.${code}`);
      pathEl.appendChild(
        svgEl('title', {}, []),
      );
      pathEl.lastChild!.textContent = risk
        ? `${label} (${code}): ${risk.score} (${risk.count} ${tr(lang, 'stories')})`
        : `${label} (${code})`;
    }
    countriesGroup.appendChild(pathEl);
  }
  svg.appendChild(countriesGroup);

  const pinsGroup = svgEl('g');
  for (const risk of risks.slice(0, 12)) {
    const coords = HOTSPOT_COORDS[risk.code];
    if (!coords) continue;
    const projected = projection(coords);
    if (!projected) continue;
    const [cx, cy] = projected;
    const r = Math.min(8, 3.2 + Math.sqrt(risk.score) * 0.55);
    const isActive = state.region === risk.code;
    const g = svgEl('g', {
      class: 'geo-pin',
      onclick: () => onSelectRegion(risk.code === state.region ? '' : risk.code),
    });
    if (risk.level === 'high' || isActive) {
      g.appendChild(
        svgEl('circle', {
          cx: cx.toFixed(1),
          cy: cy.toFixed(1),
          r: (r + 3.5).toFixed(1),
          fill: pinColor(risk),
          'fill-opacity': '0.26',
        }),
      );
    }
    const dot = svgEl('circle', {
      cx: cx.toFixed(1),
      cy: cy.toFixed(1),
      r: r.toFixed(1),
      fill: pinColor(risk),
    });
    const tip = svgEl('title');
    tip.textContent = `${tr(lang, `region.${risk.code}`)} (${risk.code}) · ${risk.score}`;
    g.appendChild(dot);
    g.appendChild(tip);
    pinsGroup.appendChild(g);
  }
  svg.appendChild(pinsGroup);

  const list = el('ul', { class: 'region-list' });
  if (!risks.length) {
    list.appendChild(
      el('li', { class: 'panel-body', style: 'color:var(--muted);font-size:12px;', text: tr(lang, 'geo_empty') }),
    );
  } else {
    for (const r of risks.slice(0, 8)) {
      const deltaText = r.delta > 0 ? `+${r.delta}` : String(r.delta);
      const deltaCls = r.delta > 0 ? 'chg-down' : r.delta < 0 ? 'chg-up' : 'chg-flat';
      list.appendChild(
        el('li', { class: 'region-row' }, [
          el(
            'button',
            {
              type: 'button',
              class: state.region === r.code ? 'is-active' : '',
              onclick: () => onSelectRegion(r.code === state.region ? '' : r.code),
            },
            [
              el('span', { class: 'region-code', text: r.code }),
              el('span', { class: 'region-name', text: tr(lang, `region.${r.code}`) }),
              el('span', { class: 'region-score tabular', text: String(r.score) }),
              el('span', { class: `region-delta ${deltaCls}`, text: deltaText }),
            ],
          ),
        ]),
      );
    }
  }

  return el('section', { class: 'panel panel-map', 'aria-label': tr(lang, 'geo_title') }, [
    el('div', { class: 'panel-header' }, [
      el('h2', { class: 'panel-title', text: tr(lang, 'geo_title') }),
      state.region
        ? el('button', {
            type: 'button',
            class: 'link-btn',
            text: tr(lang, 'geo_reset'),
            onclick: () => onSelectRegion(''),
          })
        : el('span', { class: 'panel-badge', text: '24H' }),
    ]),
    el('div', { class: 'geo-map-wrap' }, [svg]),
    el('div', { class: 'geo-legend' }, [
      el('span', { text: 'CII Δ' }),
      el('div', { class: 'geo-legend-scale' }, [
        el('span', { class: 'geo-swatch', style: 'background:#1f5a4b' }),
        el('span', { text: tr(lang, 'geo_low') }),
        el('span', { class: 'geo-swatch', style: 'background:#8a6220' }),
        el('span', { text: tr(lang, 'geo_mid') }),
        el('span', { class: 'geo-swatch', style: 'background:#8f2e34' }),
        el('span', { text: tr(lang, 'geo_high') }),
      ]),
    ]),
    list,
  ]);
}
