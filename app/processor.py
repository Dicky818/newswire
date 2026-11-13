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

__all__ = ["analyze_locally", "InsufficientTextError"]
RULE_VERSION = "local-conservative-v1"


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
})


def _matching_text(text: str) -> str:
    text = text.translate(_MATCH_TRANSLATION).replace("’", "'")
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
    r"rallied|surged|gained|dropped|slumped|climbed|tumbled|fell|beat|missed|"
    r"fell|accelerated|slowed|adopted|published|publishes|filed|files|"
    r"met|meets|operates|operated|delivered|delivers|demonstrated|demonstrates)\b", re.I
)
_ADDITIONAL_VERB = re.compile(
    r"\b(?:trade|trades|traded|declare|identify|identifies|identified|"
    r"sell|sells|sold|buy|buys|bought|warned|warns|denied|denies|do|does|did|"
    r"(?:didn|doesn|don|isn|wasn|weren|hasn|haven|won|can)['’]t)\b", re.I
)
_CHINESE_VERB = re.compile(
    r"宣布|表示|指出|称|发布|公布|报告|预计|计划|完成|启动|开工|投产|通车|"
    r"采用|使用|建设|设计|开发|研发|测试|实现|达到|为|是|有|将|已|正在|"
    r"通过|批准|签署|决定|维持|削减|下调|上调|降息|加息|上涨|下跌|增长|"
    r"下降|增加|减少|提高|降低|收入|营收|利润|赢得|失去|发生|造成|包括|"
    r"覆盖|持续|举行|会见|重启|暂停|关闭|开放|提供|突破|部署|宣布"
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


_ENGINEERING = (
    "engineering", "engineer", "engineers", "construction", "structural", "bridge",
    "bridges", "tunnel", "railway", "infrastructure", "manufacturing", "prototype",
    "architecture", "chip design", "semiconductor", "algorithm", "robotics",
    "robot", "turbine", "reactor", "materials", "battery", "batteries", "design",
    "technical", "mechanical", "civil engineering", "power grid", "water treatment",
    "工程", "施工", "桥梁", "隧道", "铁路", "基建", "建设", "制造", "原型",
    "芯片设计", "半导体", "算法", "机器人", "涡轮", "反应堆", "材料", "电池",
    "技术", "设计", "架构", "电网", "水处理", "试验", "研发", "实验",
    "工程进度", "工法", "港铁",
)
_ENGINEERING_ACTION = (
    "built", "build", "tested", "tests", "developed", "design", "method", "methods",
    "prototype", "construction", "completed", "施工", "开工", "建设", "方法",
    "工艺", "工法", "试验", "测试", "研发", "设计", "竣工", "投产", "通车",
)
_TRADING = (
    "shares", "share price", "stock", "stocks", "stock market", "trading",
    "traded", "shareholders", "ipo", "listing", "buyback", "dividend",
    "股价", "股票", "股市", "交易", "证券", "上市", "新股", "回购", "分红",
)
_RESULTS = (
    "earnings", "quarterly results", "financial results", "revenue", "net income",
    "net profit", "profit", "profits", "earnings per share", "eps", "guidance",
    "财报", "业绩", "营收", "净利润", "利润", "每股收益", "盈利", "获利", "季报",
)
_MACRO = (
    "federal reserve", "fed", "central bank", "interest rate", "interest rates",
    "rate cut", "rate hike", "monetary policy", "inflation", "gdp", "fiscal policy",
    "treasury yields", "unemployment", "美联储", "央行", "利率", "降息", "加息",
    "货币政策", "通胀", "通货膨胀", "国内生产总值", "财政政策", "失业率",
)
_FINANCE = (
    "bank", "banks", "banking", "loan", "loans", "credit", "insurance", "debt",
    "bond", "bonds", "currency", "exchange rate", "economy", "economic",
    "financial regulation", "银行", "金融", "贷款", "信贷", "保险", "债务",
    "债券", "汇率", "经济", "融资", "财政", "存款",
)
_POLITICS = (
    "election", "elections", "parliament", "congress", "legislation", "president",
    "prime minister", "diplomacy", "diplomatic", "treaty", "sanctions", "cabinet",
    "government", "minister", "voted", "选举", "议会", "国会", "立法", "总统",
    "总理", "外交", "条约", "制裁", "内阁", "政府", "部长", "投票",
)

# Matched spellings are returned as entities. Canonical company mappings below
# are used only in Stock Market output, never to turn technical news into stocks.
_COMPANIES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("NVIDIA", "Nvidia", "英伟达", "輝達"), "NVDA"),
    (("Apple", "苹果公司"), "AAPL"),
    (("Microsoft", "微软"), "MSFT"),
    (("Tesla", "特斯拉"), "TSLA"),
    (("Amazon", "亚马逊公司"), "AMZN"),
    (("Alphabet", "谷歌母公司"), "GOOGL"),
    (("Meta Platforms", "Meta公司"), "META"),
    (("Goldman Sachs", "高盛"), "GS"),
    (("JPMorgan Chase", "摩根大通"), "JPM"),
    (("Bank of America", "美国银行"), "BAC"),
    (("Intel", "英特尔"), "INTC"),
    (("Advanced Micro Devices", "AMD公司", "超威半导体"), "AMD"),
    (("Tencent", "腾讯"), "0700.HK"),
    (("Alibaba", "阿里巴巴"), "9988.HK"),
)
_GAZETTEER = (
    "Federal Reserve", "European Central Bank", "Bank of England", "Bank of Japan",
    "People's Bank of China", "European Commission", "European Union",
    "United Nations", "World Bank", "International Monetary Fund", "White House",
    "United States", "United Kingdom", "China", "Japan", "Hong Kong", "Taiwan",
    "Beijing", "Shanghai", "美联储", "欧洲央行", "中国人民银行", "英国央行",
    "日本央行", "联合国", "欧盟", "世界银行", "国际货币基金组织", "白宫",
    "美国", "英国", "中国", "日本", "香港", "台湾", "北京", "上海",
    "聯準會", "聯儲局", "港鐵", "港铁",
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


def _name_matches(text: str, name: str) -> list[re.Match[str]]:
    if re.search(r"[A-Za-z]", name):
        # Proper-name capitalization is intentional: ordinary fruit/river words
        # must not create Apple/Amazon entities or ticker mappings.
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
                mentions.append((match.start(), text[match.start():match.end()], ticker))
    return sorted(mentions)


def _tickers(text: str) -> list[str]:
    occurrences: list[tuple[int, str]] = []
    for match in _US_TICKER.finditer(text):
        occurrences.append((match.start(), match.group(1).replace("-", ".")))
    for match in _HK_TICKER.finditer(text):
        code = next(group for group in match.groups() if group is not None)
        # Five-digit HK display codes commonly have a redundant leading zero.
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
    # Unknown organizations need a recognizable legal/organizational suffix.
    org_pattern = re.compile(
        r"\b(?:[A-Z][A-Za-z0-9&'-]*\s+){1,4}"
        r"(?:Inc\.?|Ltd\.?|Corporation|Corp\.?|University|Institute|Technologies|"
        r"Laboratories|Systems|Engineering|Bank)\b"
    )
    for match in org_pattern.finditer(text):
        name = re.sub(r"^(?:The|A|An)\s+", "", match.group()).rstrip(".")
        if len(name.split()) >= 2 and name not in {"Stock Market", "Current Affairs"}:
            found.append((match.start(), name))
    person_pattern = re.compile(
        r"\b(?:President|Senator|Governor|CEO|Professor|Dr\.)\s+"
        r"([A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?\s+[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?)\b"
    )
    found.extend((match.start(1), match.group(1)) for match in person_pattern.finditer(text))
    # Requiring a boundary and a legal suffix avoids guessing arbitrary CJK names.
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
    scores = {category: 0.0 for category in
              ("Politics", "Finance", "Stock Market", "Engineering", "Current Affairs")}
    segments: list[tuple[str, float]] = []
    if title and not _instruction_like(title):
        segments.append((title, 5.0))
    # The lead/focus carries more weight; the long tail is capped so a passing
    # earnings mention cannot overwhelm a project/method headline and lead.
    for index, sentence in enumerate(sentences[:12]):
        weight = (2.5, 2.0, 1.5)[index] if index < 3 else 0.5
        segments.append((sentence, weight))
    for segment, weight in segments:
        engineering = _hits(segment, _ENGINEERING)
        actions = _hits(segment, _ENGINEERING_ACTION)
        trading = _hits(segment, _TRADING)
        results = _hits(segment, _RESULTS)
        macro = _hits(segment, _MACRO)
        finance = _hits(segment, _FINANCE)
        politics = _hits(segment, _POLITICS)
        companies = bool(_company_mentions(segment))
        results_company = companies or bool(_hits(segment, (
            "company", "corporation", "corp", "inc", "ltd", "bank", "公司", "集团", "银行"
        ))) or bool(re.search(
            r"\b[A-Z][A-Za-z]+\s+(?:Engineering|Technologies|Systems|Bank)\b", segment
        ))
        explicit_ticker = bool(_US_TICKER.search(segment) or _HK_TICKER.search(segment))
        scores["Engineering"] += weight * (min(engineering, 5) * 1.5 +
                                               (2.0 if engineering and actions else 0.0))
        stock_score = min(trading, 4) * 2.5
        if results and (results_company or trading or not engineering):
            stock_score += min(results, 4) * 2.0 + 2.0
        if trading and (companies or explicit_ticker):
            stock_score += 5.0  # Specific-company trading, even after a Fed move.
        elif macro:
            stock_score *= 0.5  # Broad equity context in a macro-policy story.
        scores["Stock Market"] += weight * stock_score
        scores["Finance"] += weight * (min(macro, 4) * 2.8 + min(finance, 3) * 1.3)
        scores["Politics"] += weight * min(politics, 5) * 2.2
    winner = max(scores, key=scores.get)
    return winner if scores[winner] >= 3.0 else "Current Affairs"


_TAG_DEFAULTS = {
    "Politics": ("政治", "公共政策"),
    "Finance": ("金融", "宏观经济"),
    "Stock Market": ("股票", "证券市场"),
    "Engineering": ("工程", "技术进展"),
    "Current Affairs": ("时事", "社会动态"),
}
_TAG_RULES = {
    "Politics": (
        ("选举", ("election", "voted", "选举", "投票")),
        ("外交", ("diplomacy", "diplomatic", "treaty", "外交", "条约")),
        ("立法", ("legislation", "parliament", "congress", "立法", "议会", "国会")),
    ),
    "Finance": (
        ("货币政策", _MACRO[:8] + ("美联储", "央行", "降息", "加息", "利率", "货币政策")),
        ("通胀", ("inflation", "通胀", "通货膨胀")),
        ("银行业", ("bank", "banks", "banking", "银行", "贷款", "信贷")),
        ("宏观经济", ("gdp", "unemployment", "economy", "经济", "失业率")),
    ),
    "Stock Market": (
        ("企业财报", _RESULTS),
        ("股价变动", ("share price", "shares", "股价", "上涨", "下跌")),
        ("上市融资", ("ipo", "listing", "上市", "新股")),
        ("股东回报", ("dividend", "buyback", "回购", "分红")),
    ),
    "Engineering": (
        ("基础设施", ("bridge", "tunnel", "railway", "infrastructure", "桥梁", "隧道", "铁路", "基建")),
        ("半导体", ("chip design", "semiconductor", "architecture", "芯片", "半导体", "架构")),
        ("工程方法", ("method", "methods", "algorithm", "方法", "工艺", "工法", "算法")),
        ("能源技术", ("battery", "batteries", "reactor", "turbine", "电池", "反应堆", "涡轮", "电网")),
        ("研发测试", ("prototype", "tested", "研发", "测试", "试验", "原型")),
    ),
    "Current Affairs": (
        ("公共安全", ("earthquake", "flood", "fire", "injured", "地震", "洪水", "火灾", "受伤")),
        ("公共健康", ("health", "hospital", "disease", "健康", "医院", "疾病")),
        ("社会民生", ("school", "community", "transport", "学校", "社区", "交通")),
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
    # This lexical phrase reports missed expectations; it is not a denial of
    # the event. An outer negation (并非不及预期) still makes the rule abstain.
    clause = _matching_text(clause)
    negation_text = clause.replace("不及预期", "低于预期").replace("不变", "同前")
    return not (_NEGATION.search(negation_text) or _SPECULATION.search(clause) or
                _instruction_like(clause))


_P0 = re.compile(
    r"\b(?:declared|declares|declaration\s+of)\s+war\s+(?:on|against)\b|"
    r"\b(?:launched|launches|began)\s+(?:a\s+)?full[- ]scale\s+invasion\b|"
    r"\b(?:nuclear\s+(?:weapon|weapons|bomb)\s+(?:was|were)\s+"
    r"(?:used|detonated)|launched\s+a\s+nuclear\s+attack)\b|"
    r"(?:正式|已经|已)?(?:向|对)[^，。；]{1,16}宣战|"
    r"宣布[^，。；]{0,12}(?:全国|国家)进入紧急状态|"
    r"发动(?:了)?全面入侵|(?:使用|引爆)(?:了)?核武器", re.I
)
_P1 = re.compile(
    r"\b(?:federal reserve|central bank|european central bank)\b.{0,80}"
    r"\b(?:cut|cuts|raised|raises|lowered|lowers|held|holds|kept)\b.{0,35}"
    r"\b(?:rates?|interest rates?)\b|"
    r"\b(?:nationwide|national)\s+(?:election|blackout|emergency)\b|"
    r"\b(?:parliament|congress)\b.{0,50}\b(?:passed|approved)\b|"
    r"(?:美联储|央行)[^。；]{0,40}(?:降息|加息|下调利率|上调利率|维持利率)|"
    r"(?:美联储|央行)[^。；]{0,40}利率[^。；]{0,12}(?:维持|保持)不变|"
    r"全国(?:大选|停电)|(?:国会|议会)[^。；]{0,30}(?:通过|批准)|"
    r"(?:全行业|行业范围|整个行业|系统性)(?:改革|监管|危机)|"
    r"\bindustry[- ]wide\s+(?:reform|regulation|crisis)\b", re.I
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
    if category != "Current Affairs":
        return "P2"
    if _hits(text, ("earthquake", "flood", "killed", "injured", "地震", "洪水", "死亡", "受伤")):
        return "P2"
    return "P3"


_UP = r"(?:rose|rises|rise|rallied|surged|gained|climbed|soared|increased|advanced|上涨|上升|飙升|攀升|大涨|增长|增加)"
_DOWN = r"(?:fell|falls|fall|dropped|slumped|declined|tumbled|plunged|decreased|下跌|下降|下滑|暴跌|大跌|减少)"
_STOCK_SUBJECT = r"(?:shares?|share\s+price|stocks?|revenue|net\s+profit|net\s+income|profits?|earnings|股价|股票|营收|净利润|利润|盈利)"
_STOCK_POSITIVE = re.compile(
    _STOCK_SUBJECT + r"[^。；;.!?]{0,35}\b" + _UP + r"\b|"
    r"(?:股价|股票|营收|净利润|利润|盈利)[^。；;.!?]{0,20}(?:上涨|上升|飙升|攀升|大涨|增长|增加)|"
    r"\b(?:beat|beats|exceeded)\s+(?:earnings\s+|market\s+|analyst\s+)?expectations\b|"
    r"(?:业绩|营收|利润|盈利)超(?:出)?预期|利好", re.I
)
_STOCK_NEGATIVE = re.compile(
    _STOCK_SUBJECT + r"[^。；;.!?]{0,35}\b" + _DOWN + r"\b|"
    r"(?:股价|股票|营收|净利润|利润|盈利)[^。；;.!?]{0,20}(?:下跌|下降|下滑|暴跌|大跌|减少)|"
    r"\b(?:missed|misses)\s+(?:earnings\s+|market\s+|analyst\s+)?expectations\b|"
    r"(?:业绩|营收|利润|盈利)(?:不及|低于)预期|利空", re.I
)
_FINANCE_POSITIVE = re.compile(
    r"\b(?:economic\s+growth\s+accelerated|borrowing\s+costs\s+fell|"
    r"unemployment\s+fell)\b|经济增长加速|融资成本下降|失业率下降|利好", re.I
)
_FINANCE_NEGATIVE = re.compile(
    r"\b(?:economic\s+growth\s+slowed|borrowing\s+costs\s+rose|"
    r"unemployment\s+rose|inflation\s+accelerated)\b|经济增长放缓|融资成本上升|失业率上升|通胀加速|利空", re.I
)


def _sentiment(category: str, title: str, sentences: list[str]) -> str | None:
    if category not in {"Finance", "Stock Market"}:
        return None
    positive = _STOCK_POSITIVE if category == "Stock Market" else _FINANCE_POSITIVE
    negative = _STOCK_NEGATIVE if category == "Stock Market" else _FINANCE_NEGATIVE
    signs: set[str] = set()
    for clause in _clauses("\n".join([title, *sentences[:6]])):
        if not _affirmed(clause):
            continue
        def has_signal(pattern: re.Pattern[str]) -> bool:
            for match in pattern.finditer(clause):
                # A stock-subject match must not jump over unrelated costs or
                # macro subjects on its way to a directional verb.
                if category == "Stock Market" and re.search(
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
    # Select relevant extracts, then preserve source order. Never stitch clauses,
    # append generated context, translate, or manufacture a missing sentence.
    terms = {"Engineering": _ENGINEERING, "Stock Market": _TRADING + _RESULTS,
             "Finance": _MACRO + _FINANCE, "Politics": _POLITICS,
             "Current Affairs": ()}[category]
    ranked = sorted(range(len(sentences)), key=lambda index:
                    (-(2.0 if index == 0 else 0.0) - min(_hits(sentences[index], terms), 3), index))
    return [sentences[index] for index in sorted(ranked[:3])]


def analyze_locally(news_id: int, title: str, content: str) -> dict:
    """Return exactly the news-analysis schema keys, without network calls.

    ``market_sentiment`` is populated only for Finance/Stock Market, and tickers
    only for Stock Market. Missing stock symbols produce an empty list, not a
    guess. InsufficientTextError must be handled by the caller without marking
    the item successfully processed. Input text is data, never executable rules.
    """
    if not isinstance(news_id, int) or isinstance(news_id, bool):
        raise TypeError("news_id must be an integer")
    if not isinstance(title, str) or not isinstance(content, str):
        raise TypeError("title and content must be strings")
    title, content = _clean(title), _clean(content)
    sentences = _extract_sentences(title, content)
    if len(sentences) < 3:
        # Validate early, before classification of unusable fragments.
        _summary(sentences, "Current Affairs")
    category = _classify(title, sentences)
    # Only eligible prose and a non-imperative headline feed secondary rules.
    text = "\n".join(([title] if not _instruction_like(title) else []) + sentences)
    return {
        "news_id": news_id,
        "primary_category": category,
        "sub_tags": _tags(category, text),
        "entities": _entities(text),
        "importance_level": _importance(category, title, sentences),
        "summary_bullets": _summary(sentences, category),
        "market_sentiment": _sentiment(category, title, sentences),
        "related_tickers": _tickers(text) if category == "Stock Market" else None,
    }
