export type Lang = 'zh-Hant' | 'en';
export type SortMode = 'heat' | 'chrono';
export type MobileTab = 'feed' | 'map' | 'radar' | 'sources';
export type ViewMode = 'feed' | 'detail' | 'changelog' | 'about';

export interface ScoreBreakdown {
  total: number;
  severity: number;
  convergence: number;
  velocity: number;
  recency: number;
}

export interface HeatPoint {
  t: string;
  outlets: number;
  mentions: number;
}

export interface RelatedSource {
  url: string;
  media_name: string;
  discovered_at?: string;
  title?: string;
}

export interface TranslationPayload {
  title: string;
  summary_bullets: string[];
  source_hash?: string;
  is_machine?: boolean;
}

export interface AIEnrichment {
  deep_analysis_zh: string;
  deep_analysis_en: string;
  key_implications: string[];
  sentiment_refined: '利好' | '利空' | '中性' | null;
  confidence: number;
  provider: string;
  model: string;
  source_hash?: string;
  generated_at?: string;
}

export interface NewsItem {
  id: number;
  title: string;
  url: string;
  media_name: string;
  content_origin: string;
  published_at: string | null;
  fetched_at: string;
  updated_at?: string;
  status: string;
  primary_category: string;
  sub_tags: string[];
  entities: string[];
  summary_bullets: string[];
  importance_level: 'P0' | 'P1' | 'P2' | 'P3' | string;
  market_sentiment: '利好' | '利空' | '中性' | null;
  related_tickers: string[] | null;
  processed_by?: string;
  related_sources?: RelatedSource[];
  cluster_sources?: RelatedSource[];
  regions?: string[];
  heat_history?: HeatPoint[];
  source_hash?: string;
  score_breakdown?: ScoreBreakdown;
  translations?: Partial<Record<Lang, TranslationPayload>>;
  ai_enrichment?: AIEnrichment;
}

export interface FeedStatus {
  name: string;
  media_name?: string;
  category_hint?: string;
  lang?: string;
  region?: string;
  tier?: string;
  status: string;
  fetched: number;
}

export interface TrendingEntry {
  tag: string;
  count: number;
}

export interface NewsDataset {
  schema_version?: number;
  generated_at?: string;
  last_crawl_at?: string | null;
  crawl_interval_minutes?: number;
  source_repo?: string;
  feeds?: FeedStatus[];
  stats?: Record<string, number>;
  errors?: Array<{ feed?: string; stage?: string; error?: string }>;
  trending?: {
    window_hours?: number;
    time_basis?: string;
    items?: TrendingEntry[];
  };
  total: number;
  items: NewsItem[];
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
  generated_at?: string;
  source?: string;
  delay_note_zh?: string;
  delay_note_en?: string;
  stale: boolean;
  stats: {
    total_symbols: number;
    fetched_ok: number;
    failed: number;
    alerts: number;
  };
  indices: MarketQuote[];
  commodities: MarketQuote[];
  focus_tickers: MarketQuote[];
}

export interface ReleaseEntry {
  version: string;
  date: string;
  commits: string[];
  title: Record<Lang, string>;
  highlights: Record<Lang, string[]>;
}

export interface DeskMeta {
  slug: string;
  name: string;
}

export const DESKS: DeskMeta[] = [
  { slug: 'us-stocks', name: 'US Stocks' },
  { slug: 'hk-stocks', name: 'HK Stocks' },
  { slug: 'central-banks-macro', name: 'Central Banks & Macro' },
  { slug: 'geopolitics', name: 'Geopolitics' },
  { slug: 'semiconductors-ai', name: 'Semiconductors & AI' },
  { slug: 'commodities', name: 'Commodities' },
];

export const REPO_URL = 'https://github.com/Dicky818/newswire';
export const REFRESH_INTERVAL_SEC = 5 * 60;
