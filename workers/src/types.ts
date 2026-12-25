export interface Env {
  NEWSWIRE_KV?: KVNamespace;
  NEWSWIRE_R2?: R2Bucket;
  GITHUB_DATA_BASE?: string;
  CORS_ORIGIN?: string;
  SYNC_SECRET?: string;
  TRIGGER_BACKEND_URL?: string;
  SCHEDULER_TOKEN?: string;
  DISPATCH_GITHUB_WORKFLOW?: string;
  GITHUB_TOKEN?: string;
  GITHUB_REPO?: string;
  GITHUB_WORKFLOW_FILE?: string;
  GITHUB_WORKFLOW_REF?: string;
}

export interface WatchlistEntry {
  symbol: string;
  name_zh: string;
  name_en: string;
  region: string;
  desk: string;
  unit?: string;
}

export interface WatchlistConfig {
  indices: WatchlistEntry[];
  commodities: WatchlistEntry[];
  focus_tickers: WatchlistEntry[];
}

export interface MarketQuote {
  symbol: string;
  name_zh: string;
  name_en: string;
  region: string;
  desk: string;
  price: number | null;
  prev_close: number | null;
  change: number | null;
  change_pct: number | null;
  currency?: string;
  exchange?: string;
  unit?: string;
  market_time: string | null;
  fetched_at: string | null;
  sparkline_5d: number[];
  is_alert: boolean;
  stale: boolean;
  news_count_24h: number;
  dominant_sentiment: '利好' | '利空' | '中性' | null;
}

export interface MarketDataset {
  schema_version: number;
  as_of: string;
  generated_at: string;
  source: string;
  delay_note_zh: string;
  delay_note_en: string;
  stale: boolean;
  stats: {
    total_symbols: number;
    fetched_ok: number;
    failed: number;
    alerts: number;
  };
  errors: Array<{ symbol: string; error: string }>;
  indices: MarketQuote[];
  commodities: MarketQuote[];
  focus_tickers: MarketQuote[];
}

export interface SyncStatus {
  last_sync_at: string;
  news_mirrored: boolean;
  news_items: number;
  market_ok: number;
  market_failed: number;
  market_stale: boolean;
  backend_triggered: boolean;
  workflow_dispatched: boolean;
  errors: string[];
}
