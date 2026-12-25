import type { MarketDataset, MarketQuote, WatchlistConfig, WatchlistEntry } from './types.js';

const YAHOO_HOSTS = ['https://query1.finance.yahoo.com', 'https://query2.finance.yahoo.com'];
const USER_AGENT = 'NewsWireEdgeWorker/1.0 (+https://github.com/Dicky818/newswire)';

export const DEFAULT_WATCHLIST: WatchlistConfig = {
  indices: [
    { symbol: '^HSI', name_zh: '恒生指數', name_en: 'Hang Seng', region: 'HK', desk: 'HK Stocks' },
    { symbol: 'HSTECH.HK', name_zh: '恒生科技', name_en: 'Hang Seng Tech', region: 'HK', desk: 'HK Stocks' },
    { symbol: '^GSPC', name_zh: '標普 500', name_en: 'S&P 500', region: 'US', desk: 'US Stocks' },
    { symbol: '^NDX', name_zh: '納指 100', name_en: 'NASDAQ 100', region: 'US', desk: 'US Stocks' },
    { symbol: '^VIX', name_zh: '恐慌指數', name_en: 'VIX', region: 'US', desk: 'Central Banks & Macro' },
    { symbol: 'DX-Y.NYB', name_zh: '美元指數', name_en: 'DXY', region: 'US', desk: 'Central Banks & Macro' },
    { symbol: '^TNX', name_zh: '10Y 美債', name_en: 'US 10Y', region: 'US', desk: 'Central Banks & Macro', unit: '%' },
  ],
  commodities: [
    { symbol: 'GC=F', name_zh: '黃金', name_en: 'Gold', region: 'GLOBAL', desk: 'Commodities' },
    { symbol: 'CL=F', name_zh: 'WTI 原油', name_en: 'WTI Crude', region: 'GLOBAL', desk: 'Commodities' },
    { symbol: 'BZ=F', name_zh: '布蘭特原油', name_en: 'Brent Crude', region: 'GLOBAL', desk: 'Commodities' },
    { symbol: 'HG=F', name_zh: '銅期貨', name_en: 'Copper', region: 'GLOBAL', desk: 'Commodities' },
  ],
  focus_tickers: [
    { symbol: 'NVDA', name_zh: '輝達', name_en: 'NVIDIA', region: 'US', desk: 'US Stocks' },
    { symbol: 'MSFT', name_zh: '微軟', name_en: 'Microsoft', region: 'US', desk: 'US Stocks' },
    { symbol: 'AAPL', name_zh: '蘋果', name_en: 'Apple', region: 'US', desk: 'US Stocks' },
    { symbol: 'TSM', name_zh: '台積電 ADR', name_en: 'TSMC ADR', region: 'TW', desk: 'Semiconductors & AI' },
    { symbol: 'AVGO', name_zh: '博通', name_en: 'Broadcom', region: 'US', desk: 'Semiconductors & AI' },
    { symbol: 'AMZN', name_zh: '亞馬遜', name_en: 'Amazon', region: 'US', desk: 'US Stocks' },
    { symbol: 'META', name_zh: 'Meta', name_en: 'Meta', region: 'US', desk: 'US Stocks' },
    { symbol: 'GOOGL', name_zh: 'Alphabet', name_en: 'Alphabet', region: 'US', desk: 'US Stocks' },
    { symbol: 'AMD', name_zh: 'AMD', name_en: 'AMD', region: 'US', desk: 'Semiconductors & AI' },
    { symbol: '0700.HK', name_zh: '騰訊控股', name_en: 'Tencent', region: 'HK', desk: 'HK Stocks' },
    { symbol: '9988.HK', name_zh: '阿里巴巴', name_en: 'Alibaba', region: 'HK', desk: 'HK Stocks' },
    { symbol: '3690.HK', name_zh: '美團', name_en: 'Meituan', region: 'HK', desk: 'HK Stocks' },
    { symbol: '1810.HK', name_zh: '小米集團', name_en: 'Xiaomi', region: 'HK', desk: 'HK Stocks' },
    { symbol: '0005.HK', name_zh: '滙豐控股', name_en: 'HSBC', region: 'HK', desk: 'HK Stocks' },
    { symbol: '1299.HK', name_zh: '友邦保險', name_en: 'AIA', region: 'HK', desk: 'HK Stocks' },
    { symbol: '0941.HK', name_zh: '中國移動', name_en: 'China Mobile', region: 'HK', desk: 'HK Stocks' },
  ],
};

export interface YahooChartPayload {
  chart?: {
    result?: Array<{
      meta?: {
        regularMarketPrice?: number;
        regularMarketPreviousClose?: number;
        previousClose?: number;
        chartPreviousClose?: number;
        regularMarketTime?: number;
        currency?: string;
        exchangeName?: string;
      };
      timestamp?: number[];
      indicators?: {
        quote?: Array<{
          close?: Array<number | null>;
        }>;
      };
    }>;
  };
}

interface NewsItemLike {
  published_at?: string | null;
  fetched_at?: string | null;
  primary_category?: string;
  related_tickers?: string[] | null;
  market_sentiment?: '利好' | '利空' | '中性' | null;
}

export function roundNum(val: number, digits = 4): number {
  const factor = 10 ** digits;
  return Math.round(val * factor) / factor;
}

export function parseYahooChart(
  entry: WatchlistEntry,
  payload: YahooChartPayload,
  nowIso: string,
): MarketQuote | null {
  const res = payload?.chart?.result?.[0];
  const meta = res?.meta;
  if (!meta) return null;
  const priceRaw = meta.regularMarketPrice;
  if (typeof priceRaw !== 'number' || !Number.isFinite(priceRaw)) return null;

  const closesRaw = res?.indicators?.quote?.[0]?.close ?? [];
  const validCloses = closesRaw
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
    .map((v) => roundNum(v, 4));

  // Avoid Yahoo's range=5d chartPreviousClose trap (which is 5 days prior).
  let prevClose: number | null = null;
  if (typeof meta.regularMarketPreviousClose === 'number' && Number.isFinite(meta.regularMarketPreviousClose)) {
    prevClose = meta.regularMarketPreviousClose;
  } else if (typeof meta.previousClose === 'number' && Number.isFinite(meta.previousClose)) {
    prevClose = meta.previousClose;
  } else if (validCloses.length >= 2) {
    const last = validCloses[validCloses.length - 1];
    prevClose = Math.abs(last - priceRaw) < 1e-6 ? validCloses[validCloses.length - 2] : last;
  } else if (typeof meta.chartPreviousClose === 'number' && Number.isFinite(meta.chartPreviousClose)) {
    prevClose = meta.chartPreviousClose;
  }

  const price = roundNum(priceRaw, 4);
  const prev = prevClose !== null ? roundNum(prevClose, 4) : null;
  const change = prev !== null ? roundNum(price - prev, 4) : null;
  const changePct = prev !== null && prev !== 0 ? roundNum(((price - prev) / prev) * 100, 2) : null;
  const isAlert =
    (changePct !== null && Math.abs(changePct) >= 3.0) ||
    (entry.symbol.toUpperCase() === '^VIX' && price >= 25.0);

  const marketTime =
    typeof meta.regularMarketTime === 'number'
      ? new Date(meta.regularMarketTime * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z')
      : null;

  return {
    symbol: entry.symbol,
    name_zh: entry.name_zh,
    name_en: entry.name_en,
    region: entry.region,
    desk: entry.desk,
    price,
    prev_close: prev,
    change,
    change_pct: changePct,
    ...(meta.currency ? { currency: meta.currency } : {}),
    ...(meta.exchangeName ? { exchange: meta.exchangeName } : {}),
    ...(entry.unit ? { unit: entry.unit } : {}),
    market_time: marketTime,
    fetched_at: nowIso,
    sparkline_5d: validCloses.slice(-5),
    is_alert: isAlert,
    stale: false,
    news_count_24h: 0,
    dominant_sentiment: null,
  };
}

function attachNewsContext(quotes: MarketQuote[], newsItems: NewsItemLike[], nowMs: number): void {
  const cutoff = nowMs - 24 * 3600 * 1000;
  const recent = newsItems.filter((it) => {
    const raw = it.published_at || it.fetched_at;
    if (!raw) return true;
    const ms = Date.parse(raw);
    return Number.isNaN(ms) || ms >= cutoff;
  });

  for (const q of quotes) {
    const symUpper = q.symbol.toUpperCase();
    let count = 0;
    const sentCounts: Record<string, number> = {};
    for (const it of recent) {
      const tickers = (it.related_tickers || []).map((t) => String(t).toUpperCase());
      const matched = tickers.includes(symUpper) || (symUpper.startsWith('^') && it.primary_category === q.desk);
      if (!matched) continue;
      count += 1;
      if (it.market_sentiment) {
        sentCounts[it.market_sentiment] = (sentCounts[it.market_sentiment] || 0) + 1;
      }
    }
    q.news_count_24h = count;
    const top = Object.entries(sentCounts).sort((a, b) => b[1] - a[1])[0];
    q.dominant_sentiment = top ? (top[0] as '利好' | '利空' | '中性') : null;
  }
}

async function fetchSymbolChart(symbol: string, fetchImpl: typeof fetch): Promise<YahooChartPayload> {
  const enc = encodeURIComponent(symbol);
  let lastErr = 'unknown';
  for (const host of YAHOO_HOSTS) {
    const url = `${host}/v8/finance/chart/${enc}?interval=1d&range=5d`;
    try {
      const resp = await fetchImpl(url, { headers: { 'User-Agent': USER_AGENT } });
      if (!resp.ok) {
        lastErr = `HTTP ${resp.status}`;
        continue;
      }
      return (await resp.json()) as YahooChartPayload;
    } catch (err) {
      lastErr = err instanceof Error ? err.message : String(err);
    }
  }
  throw new Error(lastErr);
}

export async function fetchEdgeMarketSnapshot(opts: {
  watchlist?: WatchlistConfig;
  existing?: MarketDataset | null;
  newsItems?: NewsItemLike[];
  now?: Date;
  fetchImpl?: typeof fetch;
}): Promise<MarketDataset> {
  const wl = opts.watchlist ?? DEFAULT_WATCHLIST;
  const now = opts.now ?? new Date();
  const nowIso = now.toISOString();
  const fetchImpl = opts.fetchImpl ?? fetch;

  const existingBySym = new Map<string, MarketQuote>();
  if (opts.existing) {
    for (const grp of [opts.existing.indices, opts.existing.commodities, opts.existing.focus_tickers]) {
      for (const q of grp || []) existingBySym.set(q.symbol, q);
    }
  }

  const errors: Array<{ symbol: string; error: string }> = [];
  let fetchedOk = 0;
  let failed = 0;

  const fetchGroup = async (entries: WatchlistEntry[]): Promise<MarketQuote[]> => {
    const out: MarketQuote[] = [];
    for (const entry of entries) {
      try {
        const raw = await fetchSymbolChart(entry.symbol, fetchImpl);
        const parsed = parseYahooChart(entry, raw, nowIso);
        if (!parsed) throw new Error('empty chart payload');
        out.push(parsed);
        fetchedOk += 1;
      } catch (err) {
        failed += 1;
        errors.push({ symbol: entry.symbol, error: err instanceof Error ? err.message : String(err) });
        const prev = existingBySym.get(entry.symbol);
        if (prev) {
          out.push({ ...prev, stale: true });
        } else {
          out.push({
            symbol: entry.symbol,
            name_zh: entry.name_zh,
            name_en: entry.name_en,
            region: entry.region,
            desk: entry.desk,
            price: null,
            prev_close: null,
            change: null,
            change_pct: null,
            ...(entry.unit ? { unit: entry.unit } : {}),
            market_time: null,
            fetched_at: null,
            sparkline_5d: [],
            is_alert: false,
            stale: true,
            news_count_24h: 0,
            dominant_sentiment: null,
          });
        }
      }
    }
    return out;
  };

  const indices = await fetchGroup(wl.indices);
  const commodities = await fetchGroup(wl.commodities);
  const focus_tickers = await fetchGroup(wl.focus_tickers);
  const allQuotes = [...indices, ...commodities, ...focus_tickers];
  if (opts.newsItems) {
    attachNewsContext(allQuotes, opts.newsItems, now.getTime());
  }

  const allFailed = fetchedOk === 0 && failed > 0;
  return {
    schema_version: 1,
    as_of: allFailed && opts.existing?.as_of ? opts.existing.as_of : nowIso,
    generated_at: nowIso,
    source: 'yahoo-v8-chart',
    delay_note_zh: '延遲公開市場報價僅供參考，非投資建議。',
    delay_note_en: 'Delayed public market snapshot for informational use only; not investment advice.',
    stale: allFailed,
    stats: {
      total_symbols: allQuotes.length,
      fetched_ok: fetchedOk,
      failed,
      alerts: allQuotes.filter((q) => q.is_alert).length,
    },
    errors,
    indices,
    commodities,
    focus_tickers,
  };
}
