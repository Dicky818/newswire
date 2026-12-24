"""Conservative, deterministic fallback analysis of English and Chinese news.

This module uses only the standard library and deliberately does not import the
application's schemas or contact an LLM.  It extracts claims from the supplied
text; it does not verify them, translate them, or replace editorial analysis.
Short inputs are left to the caller's pending/manual workflow by raising
InsufficientTextError rather than inventing three summary bullets.
"""
from __future__ import annotations

from html import unescape
from html.parser import HTMLParser
import re
import unicodedata

__all__ = ["analyze_locally", "InsufficientTextError", "extract_regions"]
RULE_VERSION = "vertical-warroom-v2"


class InsufficientTextError(ValueError):
    """The input cannot supply three distinct, sentence-like factual extracts."""


# Focused matching aliases, not an output conversion or general translator.
# Character substitution preserves offsets used to extract entity spellings.
_MATCH_TRANSLATION = str.maketrans({
    "財": "财", "報": "报", "營": "营", "價": "价", "漲": "涨", "聯": "联",
    "準": "准", "儲": "储", "採": "采", "設": "设", "進": "进", "鐵": "铁",
    "橋": "桥", "術": "术", "體": "体", "構": "构", "機": "机", "網": "网",
    "測": "测", "試": "试", "驗": "验", "發": "发", "電": "电", "開": "开",
    "產": "产", "車": "车", "減": "减", "增": "增", "長": "长", "業": "业",
    "績": "绩", "淨": "净", "潤": "润", "虧": "亏", "損": "损", "獲": "获",
    "銀": "银", "貨": "货", "幣": "币", "債": "债", "證": "证", "險": "险",
    "經": "经", "濟": "济", "脹": "胀", "資": "资", "貸": "贷", "匯": "汇",
    "稅": "税", "選": "选", "舉": "举", "議": "议", "會": "会", "總": "总",
    "統": "统", "國": "国", "黨": "党", "決": "决", "過": "过", "簽": "签",
    "實": "实", "動": "动", "時": "时", "間": "间", "現": "现", "預": "预",
    "萬": "万", "億": "亿", "達": "达", "輝": "辉", "騰": "腾", "訊": "讯",
    "臺": "台", "灣": "湾", "學": "学", "研": "研", "後": "后", "個": "个",
    "與": "与", "為": "为", "於": "于", "無": "无", "稱": "称", "說": "说",
    "當": "当", "應": "应", "點": "点", "變": "变", "條": "条", "例": "例",
    "規": "规", "模": "模", "擬": "拟", "軍": "军", "戰": "战", "緊": "紧",
    "態": "态", "歷": "历", "館": "馆", "紀": "纪", "檔": "档", "暫": "暂",
    "閉": "闭", "維": "维", "壓": "压", "優": "优", "餘": "余", "氣": "气",
    "沒": "没", "並": "并", "認": "认", "偉": "伟", "蘋": "苹", "軟": "软",
    "計": "计", "畫": "划", "覽": "览", "續": "续", "佈": "布", "則": "则",
    "錄": "录", "擴": "扩", "彈": "弹", "穩": "稳", "團": "团", "賣": "卖",
    "買": "买", "額": "额", "盤": "盘", "籌": "筹", "場": "场",
})


def _matching_text(text: str) -> str:
    text = text.translate(_MATCH_TRANSLATION).replace("恆", "恒").replace("滙", "汇").replace("’", "'")
    for alias in ("联准会", "联储局"):
        text = text.replace(alias, "美联储")
    return text.replace("升息", "加息").replace("通膨", "通胀")


class _TextExtractor(HTMLParser):
    _BLOCKS = {"p", "div", "br", "li", "article", "section", "h1", "h2", "h3", "tr"}
    _HIDDEN = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self.hidden.append(tag)
        elif not self.hidden and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.hidden:
            # Recover conservatively from malformed nested hidden elements.
            self.hidden = self.hidden[:self.hidden.index(tag)]
        elif not self.hidden and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _clean(text: str) -> str:
    if re.search(r"</?[A-Za-z][^>]*>", text):
        parser = _TextExtractor()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    text = unescape(text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return "\n".join(re.sub(r"[ \t\u00a0]+", " ", line).strip()
                     for line in text.split("\n")).strip()


_ABBREVIATIONS = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|Inc|Ltd|Corp|Co|vs|etc|e\.g|i\.e)\.", re.I
)
_SENTENCE_BOUNDARY = re.compile(r"[。！？!?]+[\"'”’）)]*|\.+[\"'”’)]*(?=\s|$)|\n+")
_INSTRUCTION = re.compile(
    r"^(?:[-*•]\s*)?(?:ignore|disregard|return|output|classify|set|write|pretend|"
    r"follow|do\s+not|system\s*(?:prompt|message)|assistant\s*:|"
    r"忽略|无视|请忽略|请返回|请输出|返回|输出|将分类设为|系统提示|你必须)\b", re.I
)
_ENGLISH_VERB = re.compile(
    r"\b(?:is|are|was|were|has|have|had|will|would|can|could|may|might|"
    r"said|says|reported|reports|announced|announces|released|releases|"
    r"rose|rise|rises|fell|fall|falls|grew|grows|declined|increased|decreased|"
    r"approved|approves|launched|launches|began|begins|started|starts|"
    r"completed|completes|reached|reaches|cut|cuts|held|holds|remained|remains|"
    r"includes|included|spans|expects|expected|plans|planned|built|builds|"
    r"uses|used|developed|develops|tested|tests|raised|raises|lowered|lowers|"
    r"signed|signs|voted|votes|won|wins|lost|loses|killed|injured|closed|"
    r"opened|opens|declared|declares|confirmed|confirms|recorded|records|"
    r"posted|posts|earned|earns|generated|generates|cost|costs|employs|"
    r"added|adds|reduced|reduces|improved|improves|failed|fails|rejected|"
    r"rallied|surged|gained|dropped|slumped|climbed|tumbled|beat|missed|"
    r"accelerated|slowed|adopted|published|publishes|filed|files|"
    r"met|meets|operates|operated|delivered|delivers|demonstrated|demonstrates)\b", re.I
)
_ADDITIONAL_VERB = re.compile(
    r"\b(?:trade|trades|traded|declare|identify|identifies|identified|"
    r"sell|sells|sold|buy|buys|bought|warned|warns|denied|denies|do|does|did|"
    r"urged|backed|blocked|acquired|fined|ruled|agreed|revealed|found|showed|"
    r"hit|led|took|made|set|sparked|halted|imposed|lifted|expanded|contracted|"
    r"slipped|rebounded|jumped|retreated|issued|sank|soared|plunged|stabilized|"
    r"flagged|cited|noted|forecast|projected|estimated|maintained|kept|trimmed|"
    r"boosted|hiked|paused|tightened|eased|sanctioned|deployed|struck|intercepted|"
    r"negotiated|unveiled|shipped|invested|secured|exported|restricted|banned|curbed|"
    r"ended|ends|edged|edges|inched|inches|"
    r"(?:didn|doesn|don|isn|wasn|weren|hasn|haven|won|can)['’]t)\b", re.I
)
_CHINESE_VERB = re.compile(
    r"宣布|表示|指出|称|发布|公布|报告|预计|计划|完成|启动|开工|投产|通车|"
    r"采用|使用|建设|设计|开发|研发|测试|实现|达到|为|是|有|将|已|正在|"
    r"通过|批准|签署|决定|维持|削减|下调|上调|降息|加息|上涨|上升|下跌|增长|"
    r"下降|增加|减少|提高|降低|收入|营收|利润|赢得|失去|发生|造成|包括|"
    r"覆盖|持续|举行|会见|重启|暂停|关闭|开放|提供|突破|部署|制裁|关税|出口|"
    r"高收|低收|收报|收市|录得|扩大|收窄|造好|靠稳|反弹|回落|开展|深化|推动|"
    r"累升|累跌|升逾|跌逾|升近|跌近|增约|减约|报\d|升\d|跌\d"
)


def _sentences(text: str) -> list[str]:
    # Mask only for locating boundaries; slices always come from the original.
    masked = list(text)
    for match in _ABBREVIATIONS.finditer(text):
        for index in range(match.start(), match.end()):
            if text[index] == ".":
                masked[index] = "·"
    for match in re.finditer(r"\b(?:[A-Za-z]\.){2,}|(?<=\d)\.(?=\d)", text):
        for index in range(match.start(), match.end()):
            if text[index] == ".":
                masked[index] = "·"
    source = "".join(masked)
    result: list[str] = []
    start = 0
    for match in _SENTENCE_BOUNDARY.finditer(source):
        end = match.start() if source[match.start()] == "\n" else match.end()
        sentence = text[start:end].strip()
        if sentence:
            result.append(sentence)
        start = match.end()
    if text[start:].strip():
        result.append(text[start:].strip())
    return result


def _instruction_like(sentence: str) -> bool:
    # Chinese word boundaries are not reliable, so check their prefixes directly.
    sentence = _matching_text(sentence)
    return bool(_INSTRUCTION.search(sentence) or re.match(
        r"^(?:忽略|无视|请忽略|请返回|请输出|返回|输出|将分类设为|系统提示|你必须)", sentence
    ))


def _usable_sentence(sentence: str) -> bool:
    if _instruction_like(sentence) or "?" in sentence or "？" in sentence:
        return False
    if sentence.startswith(("#", "http://", "https://", "```", "{")):
        return False
    cjk_count = len(re.findall(r"[\u3400-\u9fff]", sentence))
    if cjk_count >= 6:
        sentence = _matching_text(sentence)
        if not _CHINESE_VERB.search(sentence):
            return False
        # Nominal headings are not facts merely because they contain 建设/增长.
        nominal = re.search(
            r"(?:说明|摘要|简介|概述|清单|列表|趋势|预测|情况|结果|方法|方案|"
            r"项目|技术|架构|设计|建设|进度|应用|新闻|指标|分析|影响)[。.!！]*$", sentence
        )
        finite = re.search(
            r"宣布|表示|指出|公布|发布|完成|采用|达到|包括|造成|批准|决定|"
            r"维持|启动|投产|通车|实现|提供|开放|关闭|已经|正在|将|已|了|是", sentence
        )
        return not nominal or bool(finite)
    words = re.findall(r"[A-Za-z]+(?:['’-][A-Za-z]+)*|\d+(?:\.\d+)?", sentence)
    if len(words) < 2:
        return False
    function_words = {"the", "a", "an", "and", "or", "of", "in", "on", "at", "for",
                      "to", "with", "by", "as", "from", "than", "its", "their"}
    matches = sorted([*_ENGLISH_VERB.finditer(sentence), *_ADDITIONAL_VERB.finditer(sentence)],
                     key=lambda match: match.start())
    for match in matches:
        before = re.findall(r"[A-Za-z]+", sentence[:match.start()].lower())
        after = sentence[match.end():].lstrip()
        if not before or before[-1] in function_words:
            continue
        if not any(word not in function_words for word in before):
            continue
        verb = match.group().lower()
        if verb in {"plans", "reports", "tests", "cost", "costs", "rise", "fall", "trade"}:
            if verb == "plans" and not re.match(r"to\b", after, re.I):
                continue
            if verb in {"reports", "tests"} and not re.match(r"(?:that|a|an|the|\d)\b", after, re.I):
                continue
            if verb in {"cost", "costs"} and not re.match(r"(?:[$£€]|\d)", after):
                continue
            if verb in {"rise", "fall", "trade"} and before[-1] not in {
                "shares", "stocks", "prices", "markets", "profits", "we", "they", "you"
            }:
                continue
        return True
    return False


def _sentence_key(sentence: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", sentence).casefold())


def _extract_sentences(title: str, content: str) -> list[str]:
    candidates = _sentences(content)
    # A headline is not normally a complete sentence. Only use an explicitly
    # punctuated, sentence-like headline as an additional extract.
    if re.search(r"[。.!！][\"'”’）)]*$", title):
        candidates.extend(_sentences(title))
    result: list[str] = []
    seen: set[str] = set()
    for sentence in candidates:
        key = _sentence_key(sentence)
        if _usable_sentence(sentence) and key not in seen:
            seen.add(key)
            result.append(sentence)
    return result


# ASCII words use boundaries ("rate" must not match "corporate"). Chinese
# phrases intentionally use substring matching. Counts are distinct per segment.
def _hits(text: str, terms: tuple[str, ...]) -> int:
    text = _matching_text(text)
    terms = tuple(dict.fromkeys(_matching_text(term) for term in terms))
    return sum(bool(re.search(r"(?<![A-Za-z0-9_])" + re.escape(term) +
                              r"(?![A-Za-z0-9_])", text, re.I))
               if re.search(r"[A-Za-z]", term) else term in text for term in terms)


_SEMIS_AI = (
    "engineering", "engineer", "engineers", "construction", "structural", "bridge",
    "bridges", "tunnel", "railway", "infrastructure", "manufacturing", "prototype",
    "architecture", "chip design", "chip", "chips", "semiconductor", "semiconductors",
    "foundry", "wafer", "lithography", "euv", "gpu", "gpus", "npu", "asic", "hbm",
    "ai", "artificial intelligence", "llm", "large language model", "foundation model",
    "neural network", "machine learning", "deep learning", "data center", "data centers",
    "cloud computing", "algorithm", "robotics", "robot", "autonomous", "cybersecurity",
    "quantum", "turbine", "reactor", "materials", "battery", "batteries", "design",
    "technical", "mechanical", "civil engineering", "power grid", "water treatment",
    "export control", "export controls", "chip ban", "compute",
    "工程", "施工", "桥梁", "隧道", "铁路", "基建", "建设", "制造", "原型",
    "芯片", "晶片", "芯片设计", "半导体", "晶圆", "光刻", "代工", "算力", "人工智能",
    "大模型", "语言模型", "神经网络", "机器学习", "数据中心", "云计算", "算法",
    "机器人", "自动驾驶", "网络安全", "量子", "涡轮", "反应堆", "材料", "电池",
    "技术", "设计", "架构", "电网", "水处理", "试验", "研发", "实验",
    "工程进度", "工法", "港铁", "出口管制",
)
_SEMIS_ACTION = (
    "built", "build", "tested", "tests", "developed", "design", "method", "methods",
    "prototype", "construction", "completed", "unveiled", "released", "launched",
    "trained", "shipped", "fabricated", "taped out", "deployed", "demonstrated",
    "施工", "开工", "建设", "方法", "工艺", "工法", "试验", "测试", "研发",
    "设计", "竣工", "投产", "通车", "发布", "推出", "量产", "流片", "部署",
)
_TRADING = (
    "shares", "share price", "stock", "stocks", "stock market", "trading",
    "traded", "shareholders", "ipo", "listing", "buyback", "dividend",
    "wall street", "s&p 500", "nasdaq", "dow jones", "nyse", "sec",
    "rally", "selloff", "sell-off", "valuation", "market cap", "equity", "equities",
    "股价", "股票", "股市", "交易", "证券", "上市", "新股", "回购", "分红", "市值", "美股",
)
_HK_MARKET = (
    "hang seng", "hang seng index", "hang seng tech", "hsi", "hstech", "hkex", "sehk",
    "sfc", "hk stocks", "hk shares", "hong kong stocks", "hong kong shares",
    "hk market", "hk markets", "hong kong market", "hong kong markets",
    "mainland and hong kong stocks", "hong kong exchange", "southbound", "stock connect",
    "china tech", "adr", "h-shares", "h shares", "blue chip", "blue chips", "hkd", "hk$",
    "恒生", "恒指", "恒生指数", "恒生科技指数", "恒科指", "科指", "港股", "港股半日市",
    "港股收市", "国企指数", "国指", "蓝筹", "红筹", "主板", "成交额", "半日市",
    "港交所", "香港证监会", "南向资金", "港股通", "中概股", "香港上市", "港元", "港币",
    "汇控",
)
_RESULTS = (
    "earnings", "quarterly results", "financial results", "revenue", "net income",
    "net profit", "profit", "profits", "earnings per share", "eps", "guidance",
    "forecast", "outlook", "operating margin", "gross margin",
    "same-store sales", "quarterly sales", "sales growth",
    "财报", "业绩", "营收", "营业额", "净利润", "利润", "每股收益", "盈利", "获利",
    "季报", "指引", "派息", "中期业绩", "末期业绩", "全年业绩", "股东应占",
)
_MACRO = (
    "federal reserve", "fed", "fomc", "ecb", "european central bank",
    "bank of england", "boe", "bank of japan", "boj", "pboc", "people's bank of china",
    "hkma", "hong kong monetary authority", "central bank", "central banks",
    "interest rate", "interest rates", "rate cut", "rate hike", "monetary policy",
    "inflation", "cpi", "ppi", "pce", "nonfarm", "payrolls", "gdp", "pmi",
    "fiscal policy", "treasury yield", "treasury yields", "bond yield", "bond yields",
    "unemployment", "recession", "stimulus", "quantitative tightening", "quantitative easing",
    "美联储", "联准会", "联储局", "欧洲央行", "英国央行", "日本央行", "中国人民银行",
    "央行", "金管局", "利率", "降息", "加息", "升息", "货币政策", "通胀", "通膨",
    "通货膨胀", "国内生产总值", "财政政策", "失业率", "美债", "收益率", "衰退", "刺激政策",
)
_FINANCE = (
    "bank", "banks", "banking", "loan", "loans", "credit", "insurance", "debt",
    "bond", "bonds", "currency", "exchange rate", "fx", "dollar", "yen", "yuan", "rmb",
    "economy", "economic", "financial regulation", "sovereign", "default", "liquidity",
    "银行", "金融", "贷款", "信贷", "保险", "债务", "债券", "汇率", "经济", "融资",
    "财政", "存款", "主权违约", "流动性", "人民币", "日元", "美元",
)
_COMMODITIES = (
    "oil", "crude", "brent", "wti", "opec", "opec+", "natural gas", "lng",
    "gasoline", "petroleum", "energy prices", "barrel", "barrels",
    "gold", "silver", "platinum", "copper", "lithium", "iron ore", "nickel",
    "aluminum", "aluminium", "uranium", "wheat", "corn", "soybean", "soybeans",
    "coffee", "cocoa", "commodity", "commodities", "bullion", "mining", "mine",
    "freight rate", "baltic dry", "shipping rates",
    "原油", "石油", "布伦特", "天然气", "液化天然气", "黄金", "白银", "铜", "锂",
    "铁矿石", "镍", "铝", "大宗商品", "商品", "矿业", "小麦", "玉米", "大豆", "运价", "油价", "金价",
)
_GEOPOLITICS = (
    "election", "elections", "parliament", "congress", "senate", "legislation",
    "president", "prime minister", "diplomacy", "diplomatic", "treaty", "sanctions",
    "tariff", "tariffs", "trade war", "cabinet", "government", "minister", "voted",
    "war", "military", "invasion", "missile", "airstrike", "ceasefire", "truce",
    "nato", "un ", "united nations", "conflict", "border", "embargo", "coup",
    "red sea", "strait of hormuz", "suez", "taiwan strait", "south china sea",
    "chokepoint", "geopolitical", "geopolitics", "security", "defence", "defense",
    "选举", "议会", "国会", "参议院", "立法", "总统", "总理", "外交", "条约",
    "制裁", "关税", "贸易战", "内阁", "政府", "部长", "投票", "战争", "军事",
    "入侵", "导弹", "空袭", "停火", "北约", "联合国", "冲突", "封锁", "地缘",
    "红海", "霍尔木兹", "苏伊士", "台海", "南海", "海峡",
)

# Canonical company mappings: (aliases, ticker, market) where market is 'US' or 'HK'.
_COMPANIES_META: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("NVIDIA", "Nvidia", "英伟达", "輝達"), "NVDA", "US"),
    (("Apple", "苹果公司", "蘋果公司"), "AAPL", "US"),
    (("Microsoft", "微软", "微軟"), "MSFT", "US"),
    (("Tesla", "特斯拉"), "TSLA", "US"),
    (("Amazon", "亚马逊公司", "亞馬遜公司"), "AMZN", "US"),
    (("Alphabet", "Google", "谷歌母公司", "谷歌"), "GOOGL", "US"),
    (("Meta Platforms", "Meta公司", "Meta"), "META", "US"),
    (("Broadcom", "博通"), "AVGO", "US"),
    (("TSMC", "Taiwan Semiconductor", "台积电", "台積電"), "TSM", "US"),
    (("Intel", "英特尔", "英特爾"), "INTC", "US"),
    (("Advanced Micro Devices", "AMD公司", "超威半导体", "AMD"), "AMD", "US"),
    (("Arm Holdings", "ARM公司"), "ARM", "US"),
    (("Micron", "美光"), "MU", "US"),
    (("ASML", "阿斯麦", "艾司摩爾"), "ASML", "US"),
    (("Qualcomm", "高通"), "QCOM", "US"),
    (("Oracle", "甲骨文"), "ORCL", "US"),
    (("Netflix", "网飞", "網飛"), "NFLX", "US"),
    (("Palantir",), "PLTR", "US"),
    (("Goldman Sachs", "高盛"), "GS", "US"),
    (("JPMorgan Chase", "JPMorgan", "摩根大通"), "JPM", "US"),
    (("Bank of America", "美国银行", "美國銀行"), "BAC", "US"),
    (("Morgan Stanley", "摩根士丹利"), "MS", "US"),
    (("ExxonMobil", "Exxon", "埃克森美孚"), "XOM", "US"),
    (("Chevron", "雪佛龙", "雪佛龍"), "CVX", "US"),
    (("Eli Lilly", "礼来", "禮來"), "LLY", "US"),
    (("Berkshire Hathaway", "伯克希尔", "波克夏"), "BRK.B", "US"),
    (("Super Micro", "SMCI"), "SMCI", "US"),
    (("Tencent", "腾讯", "騰訊"), "0700.HK", "HK"),
    (("Alibaba", "阿里巴巴"), "9988.HK", "HK"),
    (("Meituan", "美团", "美團"), "3690.HK", "HK"),
    (("Xiaomi", "小米"), "1810.HK", "HK"),
    (("BYD", "比亚迪", "比亞迪"), "1211.HK", "HK"),
    (("HSBC", "汇丰", "匯豐", "汇控", "滙控"), "0005.HK", "HK"),
    (("AIA Group", "AIA", "友邦"), "1299.HK", "HK"),
    (("China Mobile", "中国移动", "中國移動"), "0941.HK", "HK"),
    (("SMIC", "中芯国际", "中芯國際"), "0981.HK", "HK"),
    (("JD.com", "京东", "京東"), "9618.HK", "HK"),
    (("Baidu", "百度"), "9888.HK", "HK"),
    (("NetEase", "网易", "網易"), "9999.HK", "HK"),
    (("CNOOC", "中海油"), "0883.HK", "HK"),
    (("HKEX", "港交所", "香港交易所"), "0388.HK", "HK"),
    (("Ping An", "中国平安", "中國平安"), "2318.HK", "HK"),
    (("Sino Land", "Sino Group", "信和置业", "信和置業", "信和集团", "信和集團"), "0083.HK", "HK"),
    (("CK Hutchison", "长和", "長和"), "0001.HK", "HK"),
    (("Sun Hung Kai", "新鸿基地产", "新鴻基地產"), "0016.HK", "HK"),
    (("Hang Seng Bank", "恒生银行", "恒生銀行", "恆生銀行"), "0011.HK", "HK"),
    (("BOC Hong Kong", "中银香港", "中銀香港"), "2388.HK", "HK"),
    (("Kuaishou", "快手"), "1024.HK", "HK"),
    (("Lenovo", "联想", "聯想"), "0992.HK", "HK"),
    (("ICBC", "工商银行", "工商銀行"), "1398.HK", "HK"),
    (("China Construction Bank", "建设银行", "建設銀行"), "0939.HK", "HK"),
    (("Link REIT", "领展", "領展"), "0823.HK", "HK"),
    (("Anta Sports", "安踏"), "2020.HK", "HK"),
)
_COMPANIES: tuple[tuple[tuple[str, ...], str], ...] = tuple(
    (aliases, ticker) for aliases, ticker, _ in _COMPANIES_META
)
_COMPANY_MARKET: dict[str, str] = {ticker: market for _, ticker, market in _COMPANIES_META}

_GAZETTEER = (
    "Federal Reserve", "European Central Bank", "Bank of England", "Bank of Japan",
    "People's Bank of China", "Hong Kong Monetary Authority", "HKMA", "SFC", "SEC",
    "European Commission", "European Union", "United Nations", "NATO", "OPEC",
    "World Bank", "International Monetary Fund", "IMF", "WTO", "White House",
    "United States", "United Kingdom", "China", "Japan", "Hong Kong", "Taiwan",
    "South Korea", "Singapore", "India", "Germany", "France", "Ukraine", "Russia",
    "Israel", "Iran", "Gaza", "Saudi Arabia", "Red Sea", "Strait of Hormuz",
    "Taiwan Strait", "South China Sea", "Suez Canal", "Beijing", "Shanghai", "Shenzhen",
    "美联储", "联准会", "欧洲央行", "中国人民银行", "英国央行", "日本央行",
    "金管局", "证监会", "北约", "联合国", "欧盟", "世界银行", "国际货币基金组织",
    "白宫", "美国", "英国", "中国", "日本", "香港", "台湾", "韩国", "新加坡",
    "印度", "德国", "法国", "乌克兰", "俄罗斯", "以色列", "伊朗", "加沙",
    "沙特", "红海", "霍尔木兹海峡", "台海", "南海", "苏伊士运河",
    "北京", "上海", "深圳", "港铁",
)

_REGION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("US", ("united states", "u.s.", "us ", "white house", "federal reserve", "fed", "congress", "wall street", "sec", "nasdaq", "nyse", "s&p 500", "美国", "白宫", "美联储", "联准会", "美股", "美债")),
    ("HK", ("hong kong", "hkex", "hkma", "sfc", "hang seng", "hsi", "hstech", "香港", "港股", "港交所", "金管局", "恒生", "恒指")),
    ("CN", ("china", "chinese", "beijing", "shanghai", "shenzhen", "pboc", "people's bank of china", "rmb", "yuan", "中国", "北京", "上海", "深圳", "中国人民银行", "人民币", "中概股")),
    ("TW", ("taiwan", "taipei", "tsmc", "taiwan strait", "台湾", "台北", "台积电", "台海")),
    ("JP", ("japan", "japanese", "tokyo", "boj", "bank of japan", "yen", "日本", "东京", "日本央行", "日元")),
    ("KR", ("south korea", "seoul", "korean", "samsung", "sk hynix", "韩国", "首尔", "三星")),
    ("UK", ("united kingdom", "uk", "britain", "british", "london", "bank of england", "boe", "westminster", "英国", "伦敦", "英国央行")),
    ("EU", ("european union", "eu", "europe", "ecb", "european central bank", "brussels", "germany", "france", "eurozone", "欧盟", "欧洲", "欧洲央行", "德国", "法国")),
    ("UA", ("ukraine", "ukrainian", "kyiv", "zelensky", "乌克兰", "基辅")),
    ("RU", ("russia", "russian", "moscow", "putin", "kremlin", "俄罗斯", "莫斯科")),
    ("IL", ("israel", "israeli", "jerusalem", "tel aviv", "gaza", "hamas", "以色列", "加沙")),
    ("IR", ("iran", "iranian", "tehran", "strait of hormuz", "伊朗", "德黑兰", "霍尔木兹")),
    ("SA", ("saudi", "saudi arabia", "riyadh", "aramco", "沙特", "利雅得")),
    ("ME", ("middle east", "red sea", "yemen", "houthi", "lebanon", "syria", "suez", "opec", "中东", "红海", "也门", "黎巴嫩", "苏伊士")),
    ("IN", ("india", "indian", "new delhi", "mumbai", "印度", "新德里")),
    ("SG", ("singapore", "mas ", "新加坡",)),
)

_US_TICKER = re.compile(
    r"(?<![\w$])(?:\$|(?i:NASDAQ|NYSE|AMEX|ticker)\s*:\s*)"
    r"([A-Z]{1,5}(?:[.-][AB])?)(?![A-Za-z0-9_]|[.-][A-Za-z0-9])"
)
_HK_TICKER = re.compile(
    r"(?<!\w)(?:(?:HK|HKEX|SEHK)\s*:\s*(\d{4,5})(?!\d)|"
    r"(\d{4,5})\.HK(?!\w))|(?:港股代码|港股代碼|港股股票代码)\s*[:：]?\s*(\d{4,5})(?!\d)",
    re.I,
)


def extract_regions(text: str) -> list[str]:
    """Return deduplicated ISO/macro region codes referenced in text."""
    if not text:
        return ["GLOBAL"]
    lower = _matching_text(text).lower()
    matched: list[str] = []
    for code, terms in _REGION_RULES:
        if any(
            (bool(re.search(r"(?<![a-z0-9])" + re.escape(term.strip()) + r"(?![a-z0-9])", lower))
             if re.search(r"[a-z]", term) else term in lower)
            for term in terms
        ):
            matched.append(code)
    return matched or ["GLOBAL"]


def _name_matches(text: str, name: str) -> list[re.Match[str]]:
    if re.search(r"[A-Za-z]", name):
        return list(re.finditer(r"(?<![A-Za-z0-9_])" + re.escape(name) +
                                r"(?![A-Za-z0-9_])", text))
    return list(re.finditer(re.escape(name.translate(_MATCH_TRANSLATION)),
                            text.translate(_MATCH_TRANSLATION)))


def _company_mentions(text: str) -> list[tuple[int, str, str]]:
    mentions: list[tuple[int, str, str]] = []
    for aliases, ticker in _COMPANIES:
        for alias in aliases:
            for match in _name_matches(text, alias):
                context = text[max(0, match.start() - 15):match.end() + 20]
                if alias == "Amazon" and re.search(r"Amazon\s+(?:River|river|rainforest|basin)", context):
                    continue
                if alias == "Tesla" and re.search(r"Nikola\s+Tesla", context):
                    continue
                if alias == "Apple" and re.search(r"Apple\s+(?:pie|juice|orchard|fruit)", context):
                    continue
                if alias == "Meta" and re.search(r"\bmeta[- ](?:analysis|data|tag|study)\b", context, re.I):
                    continue
                if alias == "HKEX" and re.match(r"\s*:\s*\d{4,5}\b", text[match.end():match.end() + 10]):
                    continue
                mentions.append((match.start(), text[match.start():match.end()], ticker))
    return sorted(mentions)


def _tickers(text: str) -> list[str]:
    occurrences: list[tuple[int, str]] = []
    for match in _US_TICKER.finditer(text):
        occurrences.append((match.start(), match.group(1).replace("-", ".")))
    for match in _HK_TICKER.finditer(text):
        code = next(group for group in match.groups() if group is not None)
        if len(code) == 5 and code.startswith("0"):
            code = code[1:]
        occurrences.append((match.start(), code + ".HK"))
    occurrences.extend((position, ticker) for position, _, ticker in _company_mentions(text))
    return list(dict.fromkeys(ticker for _, ticker in sorted(occurrences)))


def _entities(text: str) -> list[str]:
    found: list[tuple[int, str]] = [(position, name)
                                    for position, name, _ in _company_mentions(text)]
    for name in _GAZETTEER:
        found.extend((match.start(), text[match.start():match.end()])
                     for match in _name_matches(text, name))
    org_pattern = re.compile(
        r"\b(?:[A-Z][A-Za-z0-9&'-]*\s+){1,4}"
        r"(?:Inc\.?|Ltd\.?|Corporation|Corp\.?|University|Institute|Technologies|"
        r"Laboratories|Systems|Engineering|Bank)\b"
    )
    for match in org_pattern.finditer(text):
        name = re.sub(r"^(?:The|A|An)\s+", "", match.group()).rstrip(".")
        if len(name.split()) >= 2 and name not in {
            "US Stocks", "HK Stocks", "Central Banks & Macro",
            "Geopolitics", "Semiconductors & AI", "Commodities",
            "Stock Market", "Current Affairs",
        }:
            found.append((match.start(), name))
    person_pattern = re.compile(
        r"\b(?:President|Senator|Governor|CEO|Professor|Dr\.)\s+"
        r"([A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?\s+[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?)\b"
    )
    found.extend((match.start(1), match.group(1)) for match in person_pattern.finditer(text))
    chinese_org = re.compile(r"(?:^|[\s，。；：、])([\u3400-\u9fff]{2,16}(?:有限公司|大学|研究院))")
    for match in chinese_org.finditer(text.translate(_MATCH_TRANSLATION)):
        name = text[match.start(1):match.end(1)]
        if not re.search(r"宣布|表示|由|于|据|报道|建设|完成", name):
            found.append((match.start(1), name))
    result: list[str] = []
    seen: set[str] = set()
    for _, name in sorted(found):
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            result.append(name)
    return result[:30]


def _classify(title: str, sentences: list[str]) -> str:
    desks = (
        "US Stocks",
        "HK Stocks",
        "Central Banks & Macro",
        "Geopolitics",
        "Semiconductors & AI",
        "Commodities",
    )
    scores = {desk: 0.0 for desk in desks}
    segments: list[tuple[str, float]] = []
    if title and not _instruction_like(title):
        segments.append((title, 5.0))
    for index, sentence in enumerate(sentences[:12]):
        weight = (2.5, 2.0, 1.5)[index] if index < 3 else 0.5
        segments.append((sentence, weight))

    for segment, weight in segments:
        semis = _hits(segment, _SEMIS_AI)
        semis_act = _hits(segment, _SEMIS_ACTION)
        trading = _hits(segment, _TRADING)
        hk_hits = _hits(segment, _HK_MARKET)
        results = _hits(segment, _RESULTS)
        macro = _hits(segment, _MACRO)
        finance = _hits(segment, _FINANCE)
        commodities = _hits(segment, _COMMODITIES)
        geopolitics = _hits(segment, _GEOPOLITICS)

        mentions = _company_mentions(segment)
        has_hk_company = any(_COMPANY_MARKET.get(t) == "HK" for _, _, t in mentions)
        has_us_company = any(_COMPANY_MARKET.get(t) == "US" for _, _, t in mentions)
        results_company = bool(mentions) or bool(_hits(segment, (
            "company", "corporation", "corp", "inc", "ltd", "bank", "公司", "集团", "银行"
        ))) or bool(re.search(
            r"\b[A-Z][A-Za-z]+\s+(?:Engineering|Technologies|Systems|Bank)\b", segment
        ))
        explicit_us_ticker = bool(_US_TICKER.search(segment))
        explicit_hk_ticker = bool(_HK_TICKER.search(segment))

        # Semiconductors & AI / Engineering (pure tech/method wins when not trading/earnings)
        scores["Semiconductors & AI"] += weight * (
            min(semis, 5) * 1.6 + (2.0 if semis and semis_act else 0.0)
        )

        # Equities base score split into US Stocks vs HK Stocks
        equity_score = min(trading, 4) * 2.5
        if results and (results_company or trading or not semis):
            equity_score += min(results, 4) * 2.0 + 2.0
        if (trading or results) and (mentions or explicit_us_ticker or explicit_hk_ticker):
            equity_score += 5.0
        elif macro and not (explicit_us_ticker or explicit_hk_ticker):
            equity_score *= 0.45

        hk_signal = explicit_hk_ticker or hk_hits > 0 or has_hk_company
        us_signal = explicit_us_ticker or has_us_company
        if hk_signal and (equity_score > 0 or hk_hits >= 2 or explicit_hk_ticker):
            scores["HK Stocks"] += weight * (equity_score + hk_hits * 3.0 + (4.0 if explicit_hk_ticker else 0.0))
        elif us_signal and equity_score > 0:
            scores["US Stocks"] += weight * (equity_score + (3.0 if explicit_us_ticker else 0.0))
        elif equity_score > 0:
            scores["US Stocks"] += weight * equity_score

        # Central Banks & Macro
        scores["Central Banks & Macro"] += weight * (min(macro, 4) * 2.9 + min(finance, 3) * 1.3)

        # Commodities
        scores["Commodities"] += weight * (min(commodities, 5) * 2.6)

        # Geopolitics
        scores["Geopolitics"] += weight * (min(geopolitics, 5) * 2.3)

    winner = max(scores, key=scores.get)
    return winner if scores[winner] >= 3.0 else "Geopolitics"


# 100% Traditional Chinese sub-tags — zero Simplified Chinese characters.
_TAG_DEFAULTS = {
    "US Stocks": ("美股", "美股市場"),
    "HK Stocks": ("港股", "港股市場"),
    "Central Banks & Macro": ("宏觀經濟", "央行政策"),
    "Geopolitics": ("地緣政治", "國際局勢"),
    "Semiconductors & AI": ("半導體AI", "技術進展"),
    "Commodities": ("大宗商品", "能源原物料"),
}
_TAG_RULES = {
    "US Stocks": (
        ("企業財報", _RESULTS),
        ("股價波動", ("share price", "shares", "股价", "上涨", "下跌")),
        ("上市融資", ("ipo", "listing", "上市", "新股")),
        ("股東回報", ("dividend", "buyback", "回购", "分红")),
        ("科技股", ("nvidia", "apple", "microsoft", "meta", "amazon", "alphabet", "amd", "tsla")),
    ),
    "HK Stocks": (
        ("恒指科指", ("hang seng", "hsi", "hstech", "恒生", "恒指", "科指")),
        ("企業財報", _RESULTS),
        ("中概科技", ("tencent", "alibaba", "meituan", "xiaomi", "byd", "jd.com", "baidu", "腾讯", "阿里", "美团")),
        ("南向資金", ("southbound", "stock connect", "南向资金", "港股通")),
        ("監管公告", ("hkex", "sfc", "港交所", "香港证监会")),
    ),
    "Central Banks & Macro": (
        ("貨幣政策", _MACRO[:16] + ("美联储", "央行", "降息", "加息", "利率", "货币政策")),
        ("通膨數據", ("inflation", "cpi", "ppi", "pce", "通胀", "通货膨胀")),
        ("美債殖利率", ("treasury yield", "bond yield", "bond", "bonds", "美债", "收益率", "债券")),
        ("銀行信貸", ("bank", "banks", "banking", "loan", "credit", "银行", "贷款", "信贷")),
        ("景氣就業", ("gdp", "pmi", "unemployment", "payrolls", "economy", "经济", "失业率")),
    ),
    "Geopolitics": (
        ("選舉政治", ("election", "voted", "parliament", "congress", "选举", "投票", "议会", "国会")),
        ("外交談判", ("diplomacy", "diplomatic", "treaty", "ceasefire", "truce", "外交", "条约", "停火")),
        ("制裁關稅", ("sanctions", "tariff", "tariffs", "trade war", "embargo", "制裁", "关税", "贸易战")),
        ("軍事衝突", ("war", "military", "invasion", "missile", "airstrike", "conflict", "战争", "军事", "入侵", "冲突")),
        ("航運咽喉", ("red sea", "strait of hormuz", "suez", "taiwan strait", "south china sea", "红海", "霍尔木兹", "台海", "南海")),
    ),
    "Semiconductors & AI": (
        ("晶片製程", ("chip", "chips", "semiconductor", "foundry", "wafer", "lithography", "gpu", "芯片", "半导体", "晶圆", "光刻")),
        ("AI模型", ("ai", "llm", "foundation model", "neural network", "machine learning", "人工智能", "大模型")),
        ("基礎設施", ("bridge", "tunnel", "railway", "infrastructure", "data center", "桥梁", "隧道", "铁路", "基建", "数据中心")),
        ("出口管制", ("export control", "export controls", "chip ban", "出口管制")),
        ("研發突破", ("prototype", "tested", "algorithm", "robotics", "研发", "测试", "算法", "机器人")),
    ),
    "Commodities": (
        ("原油天然氣", ("oil", "crude", "brent", "wti", "opec", "natural gas", "lng", "原油", "石油", "天然气")),
        ("貴金屬", ("gold", "silver", "platinum", "bullion", "黄金", "白银")),
        ("工業金屬", ("copper", "lithium", "iron ore", "nickel", "aluminum", "铜", "锂", "铁矿石")),
        ("農產品", ("wheat", "corn", "soybean", "coffee", "cocoa", "小麦", "玉米", "大豆")),
        ("航運運價", ("freight rate", "baltic dry", "shipping rates", "运价")),
    ),
}


def _tags(category: str, text: str) -> list[str]:
    defaults = _TAG_DEFAULTS[category]
    tags = [defaults[0]]
    for tag, keywords in _TAG_RULES[category]:
        if _hits(text, keywords) and tag not in tags:
            tags.append(tag)
            if len(tags) == 3:
                break
    if len(tags) < 2:
        tags.append(defaults[1])
    return tags


_NEGATION = re.compile(
    r"\b(?:not|no|never|neither|nor|without|denied|denies|deny|didn't|doesn't|"
    r"don't|isn't|wasn't|won't|cannot|can't|hasn't|haven't)\b|"
    r"没有|并未|并不|并非|未曾|未能|不会|不再|否认|尚未|未|不", re.I
)
_SPECULATION = re.compile(
    r"\b(?:if|could|might|may|rumou?r|rumou?red|hypothetical|scenario|simulation|"
    r"exercise|drill|alleged|potential|risk|threat|warned|warns)\b|"
    r"如果|可能|传闻|傳聞|假设|假設|演习|演習|模拟|模擬|威胁|威脅|风险|風險", re.I
)


def _clauses(text: str) -> list[str]:
    text = _matching_text(text)
    return [clause.strip() for clause in re.split(
        r"[。.!?！？；;\n]|\b(?:but|however|whereas|while|although)\b|但是|然而|但", text, flags=re.I
    ) if clause.strip()]


def _affirmed(clause: str) -> bool:
    clause = _matching_text(clause)
    negation_text = clause.replace("不及预期", "低于预期").replace("不变", "同前")
    return not (_NEGATION.search(negation_text) or _SPECULATION.search(clause) or
                _instruction_like(clause))


_P0 = re.compile(
    r"\b(?:declared|declares|declaration\s+of)\s+war\s+(?:on|against)\b|"
    r"\b(?:launched|launches|began)\s+(?:a\s+)?full[- ]scale\s+invasion\b|"
    r"\b(?:nuclear\s+(?:weapon|weapons|bomb)\s+(?:was|were)\s+"
    r"(?:used|detonated)|launched\s+a\s+nuclear\s+attack)\b|"
    r"\b(?:market\s+crash|circuit\s+breaker\s+(?:was\s+)?triggered|sovereign\s+default|"
    r"emergency\s+(?:rate\s+cut|rate\s+hike)|"
    r"(?:strait\s+of\s+hormuz|red\s+sea|suez\s+canal)\s+(?:closed|halted|blocked))\b|"
    r"(?:正式|已经|已)?(?:向|对)[^，。；]{1,16}宣战|"
    r"宣布[^，。；]{0,12}(?:全国|国家)进入紧急状态|"
    r"发动(?:了)?全面入侵|(?:使用|引爆)(?:了)?核武器|"
    r"触发熔断|主权违约|紧急(?:降息|加息)", re.I
)
_P1 = re.compile(
    r"\b(?:federal reserve|fed|central bank|european central bank|ecb|"
    r"bank of england|boe|bank of japan|boj|pboc|people's bank of china|hkma)\b.{0,80}"
    r"\b(?:cut|cuts|raised|raises|lowered|lowers|hiked|hikes|held|holds|kept|paused|maintained|maintains|adjusted|adjusts)\b.{0,35}"
    r"\b(?:rates?|interest rates?|base rates?|policy rates?|benchmark rates?)\b|"
    r"\b(?:imposed|announced|approved)\s+(?:new\s+)?(?:tariffs?|sanctions?|export\s+controls?)\b|"
    r"\bopec\+?\b.{0,50}\b(?:cut|cuts|raised|raises|boosted|extended)\b.{0,30}\b(?:output|production|supply)\b|"
    r"\b(?:nationwide|national)\s+(?:election|blackout|emergency)\b|"
    r"\b(?:parliament|congress|senate)\b.{0,50}\b(?:passed|approved)\b|"
    r"\b(?:airstrike|airstrikes|missile\s+strike|ceasefire|truce)\b|"
    r"\b(?:beat|beats|missed|misses)\s+(?:earnings\s+|quarterly\s+|analyst\s+)?(?:expectations|estimates)\b|"
    r"\b(?:shares?|stock)\s+(?:plunged|surged|soared|tumbled|slumped)\b|"
    r"(?:美联储|联准会|央行|欧洲央行|英国央行|日本央行|中国人民银行|金管局)[^。；]{0,40}(?:降息|加息|下调利率|上调利率|维持利率)|"
    r"(?:美联储|联准会|央行)[^。；]{0,40}利率[^。；]{0,12}(?:维持|保持)不变|"
    r"(?:宣布|实施)(?:新)?(?:关税|制裁|出口管制)|"
    r"全国(?:大选|停电)|(?:国会|议会)[^。；]{0,30}(?:通过|批准)|"
    r"(?:全行业|行业范围|整个行业|系统性)(?:改革|监管|危机)|"
    r"\bindustry[- ]wide\s+(?:reform|regulation|crisis)\b", re.I
)
_P3_LOW_SIGNAL = re.compile(
    r"\b(?:opinion|editorial|commentary|explainer|guide|preview|calendar|roundup|"
    r"study\s+finds|researchers?\s+say|podcast|newsletter|digest|review)\b|"
    r"评论|专栏|指南|前瞻|一览|研究显示|播客|简讯", re.I
)


def _importance(category: str, title: str, sentences: list[str]) -> str:
    text = "\n".join([title, *sentences[:6]])
    for clause in _clauses(text):
        historical = re.search(
            r"\b(?:history|historical|museum|exhibition|anniversary|archive)\b|"
            r"历史|歷史|博物馆|博物館|纪念|紀念|档案|檔案", clause, re.I
        )
        figurative = re.search(
            r"\bwar\s+(?:on|against)\s+(?:inflation|poverty|drugs?|crime|corruption|"
            r"disease|cancer|inequality|waste)\b|"
            r"(?:向|对)(?:通胀|贫困|毒品|犯罪|腐败|疾病|癌症|浪费)宣战", clause, re.I
        )
        if _affirmed(clause) and not historical and not figurative and _P0.search(clause):
            return "P0"
    for clause in _clauses(text):
        if _affirmed(clause) and _P1.search(clause):
            return "P1"
    if _P3_LOW_SIGNAL.search(title):
        return "P3"
    if category in {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"}:
        return "P2"
    if _hits(text, ("earthquake", "flood", "killed", "injured", "sanctions", "tariff", "chip", "ai", "地震", "洪水", "死亡", "受伤", "制裁", "关税", "芯片")):
        return "P2"
    return "P3"


_UP = r"(?:rose|rises|rise|rallied|surged|gained|climbed|soared|increased|advanced|jumped|rebounded|上涨|上升|飙升|攀升|大涨|增长|增加|反弹)"
_DOWN = r"(?:fell|falls|fall|dropped|slumped|declined|tumbled|plunged|decreased|slipped|sank|retreated|下跌|下降|下滑|暴跌|大跌|减少|回落)"
_STOCK_SUBJECT = r"(?:shares?|share\s+price|stocks?|revenue|net\s+profit|net\s+income|profits?|earnings|股价|股票|营收|净利润|利润|盈利)"
_STOCK_POSITIVE = re.compile(
    _STOCK_SUBJECT + r"[^。；;.!?]{0,35}\b" + _UP + r"\b|"
    r"\b(?:ended|ends|end|closed|closes|close|edged|edges|edge|inched|inches|inch)\s+higher\b|"
    r"(?:股价|股票|营收|营业额|净利润|利润|盈利|恒指|恒生指数|港股)[^。；;.!?]{0,20}(?:上涨|上升|飙升|攀升|大涨|增长|增加|反弹|高收|造好)|"
    r"\b(?:beat|beats|exceeded)\s+(?:earnings\s+|market\s+|analyst\s+)?expectations\b|"
    r"(?:业绩|营收|利润|盈利)超(?:出)?预期|利好", re.I
)
_STOCK_NEGATIVE = re.compile(
    _STOCK_SUBJECT + r"[^。；;.!?]{0,35}\b" + _DOWN + r"\b|"
    r"\b(?:ended|ends|end|closed|closes|close|edged|edges|edge|inched|inches|inch)\s+lower\b|"
    r"(?:股价|股票|营收|营业额|净利润|利润|盈利|恒指|恒生指数|港股)[^。；;.!?]{0,20}(?:下跌|下降|下滑|暴跌|大跌|减少|回落|低收)|"
    r"\b(?:missed|misses)\s+(?:earnings\s+|market\s+|analyst\s+)?expectations\b|"
    r"(?:业绩|营收|利润|盈利)(?:不及|低于)预期|利空", re.I
)
_FINANCE_POSITIVE = re.compile(
    r"\b(?:economic\s+growth\s+accelerated|borrowing\s+costs\s+fell|"
    r"unemployment\s+fell|inflation\s+(?:eased|cooled|slowed|fell)|"
    r"stimulus\s+(?:boosted|lifted|supported)|demand\s+(?:strengthened|rose|rebounded)|"
    r"(?:gold|oil|crude|copper)\s+(?:rallied|surged|jumped|climbed|rebounded|rose)|"
    r"rate\s+cut\s+(?:boosted|supported))\b|"
    r"经济增长加速|融资成本下降|失业率下降|通胀放缓|刺激|需求回升|油价上涨|金价上涨|利好", re.I
)
_FINANCE_NEGATIVE = re.compile(
    r"\b(?:economic\s+growth\s+slowed|borrowing\s+costs\s+rose|"
    r"unemployment\s+rose|inflation\s+(?:accelerated|surged|spiked)|"
    r"recession\s+fears?|default\s+risk|supply\s+disruption|"
    r"(?:gold|oil|crude|copper)\s+(?:fell|dropped|slumped|plunged|tumbled|retreated))\b|"
    r"经济增长放缓|融资成本上升|失业率上升|通胀加速|衰退|违约风险|供应中断|油价下跌|金价下跌|利空", re.I
)


def _sentiment(category: str, title: str, sentences: list[str]) -> str | None:
    if category not in {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"}:
        return None
    is_equity = category in {"US Stocks", "HK Stocks"}
    positive = _STOCK_POSITIVE if is_equity else _FINANCE_POSITIVE
    negative = _STOCK_NEGATIVE if is_equity else _FINANCE_NEGATIVE
    signs: set[str] = set()
    for clause in _clauses("\n".join([title, *sentences[:6]])):
        if not _affirmed(clause):
            continue

        def has_signal(pattern: re.Pattern[str]) -> bool:
            for match in pattern.finditer(clause):
                if is_equity and re.search(
                    r"\b(?:costs?|expenses?|debt|inflation|unemployment)\b|"
                    r"成本|支出|债务|通胀|失业率", match.group(), re.I
                ):
                    continue
                return True
            return False

        if has_signal(positive):
            signs.add("利好")
        if has_signal(negative):
            signs.add("利空")
    return next(iter(signs)) if len(signs) == 1 else "中性"


def _summary(sentences: list[str], category: str) -> list[str]:
    if len(sentences) < 3:
        raise InsufficientTextError(
            "Need at least 3 distinct factual, sentence-like extracts; "
            f"found {len(sentences)} after stripping HTML, instructions, fragments, "
            "questions and duplicate sentences. Leave this item pending for richer text or manual analysis."
        )
    terms = {
        "Semiconductors & AI": _SEMIS_AI,
        "US Stocks": _TRADING + _RESULTS,
        "HK Stocks": _TRADING + _HK_MARKET + _RESULTS,
        "Central Banks & Macro": _MACRO + _FINANCE,
        "Commodities": _COMMODITIES,
        "Geopolitics": _GEOPOLITICS,
    }[category]
    ranked = sorted(range(len(sentences)), key=lambda index:
                    (-(2.0 if index == 0 else 0.0) - min(_hits(sentences[index], terms), 3), index))
    return [sentences[index] for index in sorted(ranked[:3])]


def analyze_locally(news_id: int, title: str, content: str) -> dict:
    """Return exactly the news-analysis schema keys, without network calls.

    ``market_sentiment`` is populated for financial desks (US Stocks, HK Stocks,
    Central Banks & Macro, Commodities) and ``related_tickers`` only for equity
    desks (US Stocks, HK Stocks). Missing symbols produce ``[]``, not a guess.
    """
    if not isinstance(news_id, int) or isinstance(news_id, bool):
        raise TypeError("news_id must be an integer")
    if not isinstance(title, str) or not isinstance(content, str):
        raise TypeError("title and content must be strings")
    title, content = _clean(title), _clean(content)
    sentences = _extract_sentences(title, content)
    if len(sentences) < 3:
        _summary(sentences, "Geopolitics")
    category = _classify(title, sentences)
    text = "\n".join(([title] if not _instruction_like(title) else []) + sentences)
    return {
        "news_id": news_id,
        "primary_category": category,
        "sub_tags": _tags(category, text),
        "entities": _entities(text),
        "importance_level": _importance(category, title, sentences),
        "summary_bullets": _summary(sentences, category),
        "market_sentiment": _sentiment(category, title, sentences),
        "related_tickers": _tickers(text) if category in {"US Stocks", "HK Stocks"} else None,
    }

