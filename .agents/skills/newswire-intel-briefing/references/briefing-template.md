# NewsWire Intelligence Briefing Templates

Use the matching template below after running `scripts/build_briefing_context.py`. Adapt headings to Traditional Chinese (`zh-Hant`) or English (`en`) to match the user's request.

---

## Mandatory Header Banner (All Modes)

```markdown
# NewsWire {Mode Title} — {YYYY-MM-DD HH:MM UTC / HKT}

> **資料狀態**：新聞最後抓取 `{last_crawl_at}` ｜ 行情快照 `{market_as_of}`（{delay_note}）
> **免責聲明**：本簡報僅根據公開新聞與延遲行情快照整理，不構成投資建議。
```

If `market_stale` is `true`, add immediately below:

```markdown
> ⚠️ **行情快照已過期（STALE）**：本次 `market.json` 未能更新最新報價，以下數字僅供歷史參考。
```

---

## Mode 1: `pre-market`（港股／美股盤前簡報）

1. **核心市場快照（Market Snapshot Table）**
   | 標的 | 最新價 | 單日變動 | 異常標記 | 24h 新聞數 / 情緒 |
   | --- | ---: | ---: | --- | --- |
   (Include HSI, HSTECH, S&P 500, NASDAQ 100, VIX, DXY, US10Y, Gold, WTI, and movers with `|change| >= 3%` or `VIX >= 25`.)

2. **P0 / P1 關鍵事件（已確認事實）**
   - Strictly separate confirmed actions (earnings, central bank decisions, policy orders, M&A) from expectations/rumors.
   - Cite ticker codes (`NVDA`, `0700.HK`), source count, and both original link + `#/news/{id}`.

3. **多來源聚類焦點（Multi-Source Angle Comparison）**
   - For clusters with `source_count >= 2`, summarize common facts and note distinct angles/emphasis across outlets (no subjective bias labels).

4. **追蹤標的與風險監控清單**
   - US / HK focus tickers appearing in recent P0–P2 stories or abnormal moves.
   - Mention any `rss_short` / `rss` items whose details rely on excerpt only.

5. **來源歸屬清單（Source Attribution）**
   | # | 級別 | 頻道 | 標題 | 來源 | 原文 / NewsWire |
   | --- | --- | --- | --- | --- | --- |

---

## Mode 2: `post-market`（盤後復盤簡報）

Same header banner and attribution table, ordering sections as:
1. **收盤／盤後指標異動總覽**（highlighting biggest gainers/losers and `VIX` / `US10Y` / commodities shifts）
2. **驅動盤勢的三大核心事件**（pairing market moves with timestamped news）
3. **跨市場與大宗商品聯動觀察**（US ↔ HK, rates ↔ semis/AI, geopolitics ↔ oil/gold）
4. **明日／次一交易日關注事項**（only items explicitly mentioned in reports）
5. **來源歸屬清單**

---

## Mode 3: `geo`（地緣政治風險專題）

1. **24h 區域風險評分（Regional CII Risk Table）**
   | 區域代碼 | 加權風險分（P0=10, P1=5, P2=2, P3=1） | 事件數 | 最高嚴重度 |
   | --- | ---: | ---: | --- |
2. **核心地緣事件脈絡**（conflict, sanctions, tariffs, chokepoints, diplomacy）
3. **多媒體敘事對照**（compare official statements vs market/analyst commentary）
4. **受影響資產與大宗商品傳導**（crude, gold, copper, shipping, semis export controls）
5. **來源歸屬清單**

---

## Mode 4: `daily`（每日綜合戰情簡報）

1. **市場快照與異常雷達**
2. **六大垂直頻道精要**（US Stocks、HK Stocks、Central Banks & Macro、Geopolitics、Semiconductors & AI、Commodities）
3. **24h 地緣風險 Top 區域**
4. **多來源聚類焦點**
5. **來源歸屬清單**
