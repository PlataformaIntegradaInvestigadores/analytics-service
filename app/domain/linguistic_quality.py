"""Conservative, versioned normalization for Centinela titles and abstracts."""

import re
from collections import Counter
from html import unescape

POLICY = "centinela-lexical-v1"
LEMMAS = {
    "en": {
        "islands": "island",
        "populations": "population",
        "forests": "forest",
        "ecosystems": "ecosystem",
        "watersheds": "watershed",
        "habitats": "habitat",
    },
    "es": {
        "islas": "isla",
        "poblaciones": "población",
        "bosques": "bosque",
        "ecosistemas": "ecosistema",
        "cuencas": "cuenca",
        "hábitats": "hábitat",
    },
}
MARKERS = {
    "en": {
        "the",
        "and",
        "with",
        "were",
        "from",
        "have",
        "these",
        "was",
        "which",
        "this",
    },
    "es": {
        "los",
        "las",
        "del",
        "que",
        "para",
        "como",
        "entre",
        "una",
        "fueron",
        "este",
    },
}
WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
MARKUP = re.compile(r"<\s*/?\s*(inf|sub|sup)\s*>", re.I)
PROPER = re.compile(
    r"\b(?:Gal[aá]pagos Islands|Islas Gal[aá]pagos|Canary Islands)\b", re.I
)
AUDIT_WORDS = (
    "island",
    "islands",
    "population",
    "populations",
    "forest",
    "forests",
    "isla",
    "islas",
    "población",
    "poblaciones",
    "bosque",
    "bosques",
    "inf",
    "based",
    "paper",
    "new",
    "use",
)

LEMMA_PATTERNS = {
    lang: re.compile(r"\b(?:" + "|".join(lemmas) + r")\b", re.I)
    for lang, lemmas in LEMMAS.items()
}
AUDIT_PATTERN = re.compile(r"\b(?:" + "|".join(AUDIT_WORDS) + r")\b", re.I)


def language_hint(text):
    tokens = Counter(WORDS.findall(text.casefold()))
    scores = {
        lang: sum(tokens[word] for word in markers) for lang, markers in MARKERS.items()
    }
    primary, other = sorted(scores, key=scores.get, reverse=True)
    return (
        primary
        if scores[primary] >= 4 and scores[primary] >= 3 * scores[other]
        else "unknown"
    )


def normalize_model_text(text):
    decoded = unescape(text)
    clean = MARKUP.sub("", decoded)
    lang = language_hint(clean)
    if lang == "unknown":
        return clean, lang
    lemmas = LEMMAS[lang]
    names = [m.span() for m in PROPER.finditer(clean)]

    def replace(match):
        token = match.group()
        if token.isupper() or any(a <= match.start() < b for a, b in names):
            return token
        return lemmas.get(token.casefold(), token)

    return LEMMA_PATTERNS[lang].sub(replace, clean), lang


def audit_tokens(text):
    decoded = unescape(text)
    tags = sum(m.group(1).casefold() == "inf" for m in MARKUP.finditer(decoded))
    clean = MARKUP.sub("", decoded)
    return {word.casefold() for word in AUDIT_PATTERN.findall(clean)}, tags
