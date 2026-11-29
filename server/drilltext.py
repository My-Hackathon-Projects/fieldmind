"""Word tokens for drilling report text: pipe and hole sizes as one token, the crews' shorthand
and its spelled-out form as one token, light stemming, no question words.
"""

import re

INCH_SUFFIX = "in"
# Sizes are written 17 1/2", 17-1/2", 17½, 9.5" or 9,5"; a fraction after a whole number is
# always a size in these reports, a plain number only when an inch mark follows it.
_FRACTION_CHARS = {"½": 0.5, "¼": 0.25, "¾": 0.75}
_INCH_MARK = r"(?:\"|''|”|″|\s?inch(?:es)?\b)"
SIZE = re.compile(
    r"(?<![\d/.,])(?P<whole>\d{1,2})(?:"
    rf"(?:[ -](?P<num>\d{{1,2}})/(?P<den>2|4|8|16)){_INCH_MARK}?"
    rf"|\s?(?P<char>[½¼¾]){_INCH_MARK}?"
    rf"|[.,](?P<dec>\d{{1,3}}){_INCH_MARK}"
    rf"|{_INCH_MARK})"
    r"(?![\d/])")
# Each pattern and the token it becomes, so "pulled out of hole" and "POOH" match each other.
_SHORTHAND = (
    (r"\bpull(?:ed|ing|s)? out(?: of(?: the)? hole)?\b|\bpoo?h\b", "pooh"),
    (r"\b(?:run|ran|running|runs) in(?:to)?(?: the)? hole\b|\b[rt]ih\b", "rih"),
    (r"\btop ?drive(?: system)?\b|\btds\b", "tds"),
    (r"\bwait(?:ed|ing|s)? on weather\b|\bwow\b", "wow"),
    (r"\blo(?:st|se|sing|ss of) (?:circulation|returns|mud)\b|\bcirculation loss\b"
     r"|\bmud loss(?:es)?\b|\bno returns\b|\bpartial returns\b|\blosses\b", "losses"),
    (r"\bpack(?:ed|ing|s)?[ -]?off\b", "packoff"),
    (r"\bcasing\b|\bcsg\b", "csg"),
    (r"\bcement(?:ed|ing)?\b|\bcmt\b", "cmt"),
    (r"\bwire ?line\b|\bwl\b", "wireline"),
    (r"\bdrill ?pipe\b|\bdp\b", "dp"),
    (r"\biron roughneck\b|\birn\b", "irn"),
    (r"\bbottoms? up\b|\bbtms up\b|\bb/u\b", "bottomsup"),
    (r"\bmade up\b|\bmake up\b|\bm/u\b", "mu"),
    (r"\bpick(?:ed|ing)? up\b|\bp/u\b", "pu"),
    (r"\blaid (?:down|out)\b|\blay(?:ing)? (?:down|out)\b|\bl/[do]\b", "ld"),
    (r"\bmud pumps?\b|\bmp\b", "mudpump"),
    (r"\bshut ?down\b|\bshut off\b", "shutdown"),
    (r"\bwithout (?:suc+es+|success)\b|\bno suc+es+\b|\bnegative\b|\bno go\b", "nosuccess"),
)
SHORTHAND = tuple((re.compile(pattern), token) for pattern, token in _SHORTHAND)
WORD = re.compile(r"[a-z][a-z0-9]*|\d+(?:[.,]\d+)?")
# "Fixed" in a question asks whether a problem ended, which the problem boost already serves; as a
# word it matches short "Fixed same." repair entries of any kind.
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "before", "by", "can", "could", "did", "do",
    "does", "during", "fix", "fixed", "fixes", "fixing", "for", "from", "had", "has", "have",
    "how", "i", "if", "in", "into", "is", "it", "its", "of", "on", "or", "our", "so", "that",
    "the", "their", "them", "then", "there", "they", "this", "to", "us", "was", "we", "were",
    "what", "when", "where", "which", "while", "who", "why", "will", "with", "would"
})
MIN_STEM = 4


def size_inches(match: re.Match[str]) -> float:
    """The size a SIZE match names, in inches."""
    value = float(match["whole"])
    if match["num"]:
        return value + int(match["num"]) / int(match["den"])
    if match["char"]:
        return value + _FRACTION_CHARS[match["char"]]
    if match["dec"]:
        return float(f"{match['whole']}.{match['dec']}")
    return value


def size_token(inches: float) -> str:
    return f"{inches:g}{INCH_SUFFIX}"


def sizes(text: str) -> set[float]:
    return {size_inches(match) for match in SIZE.finditer(text)}


def _stem(word: str) -> str:
    if len(word) <= MIN_STEM or not word.isalpha():
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= MIN_STEM - 1:
            return word[:-len(suffix)]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text: str) -> list[str]:
    """Lower-case word tokens with sizes, shorthand and stems folded together."""
    lowered = text.lower()
    found = [size_token(size_inches(match)) for match in SIZE.finditer(lowered)]
    rest = SIZE.sub(" ", lowered)
    for pattern, token in SHORTHAND:
        rest, count = pattern.subn(" ", rest)
        found.extend([token] * count)
    for word in WORD.findall(rest):
        if word in STOPWORDS or (word.isalpha() and len(word) == 1):
            continue
        found.append(_stem(word.replace(",", ".")))
    return found
