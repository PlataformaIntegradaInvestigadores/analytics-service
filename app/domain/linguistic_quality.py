"""Conservative, versioned normalization for Centinela titles and abstracts."""

import re
from collections import Counter
from html import unescape
from unicodedata import normalize

POLICY = "centinela-lexical-v2"
LEMMAS = {
    "en": {
        "islands": "island",
        "populations": "population",
        "forests": "forest",
        "ecosystems": "ecosystem",
        "watersheds": "watershed",
        "habitats": "habitat",
        "patients": "patient",
        "trees": "tree",
        "jets": "jet",
        "crystals": "crystal",
        "tortoises": "tortoise",
        "waters": "water",
        "lesions": "lesion",
        "networks": "network",
        "models": "model",
        "algorithms": "algorithm",
        "isolates": "isolate",
        "genes": "gene",
    },
    "es": {
        "islas": "isla",
        "poblaciones": "población",
        "bosques": "bosque",
        "ecosistemas": "ecosistema",
        "cuencas": "cuenca",
        "hábitats": "hábitat",
        "pacientes": "paciente",
        "árboles": "árbol",
        "cristales": "cristal",
        "tortugas": "tortuga",
        "lesiones": "lesión",
        "redes": "red",
        "modelos": "modelo",
        "algoritmos": "algoritmo",
        "genes": "gen",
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
# These forms are lexical equivalents even in short or mixed-language records.
# Ambiguous forms such as genes, models and redes remain language-gated.
SHORT_FORMS = {
    "islands": "island",
    "patients": "patient",
    "trees": "tree",
    "jets": "jet",
    "crystals": "crystal",
    "islas": "isla",
    "tortoises": "tortoise",
    "tortugas": "tortuga",
}
PHRASES = {
    r"gal[aá]pagos[\s‐‑–-]+islands?": "galapagos_islands",
    r"islas?[\s‐‑–-]+gal[aá]pagos": "galapagos_islands",
    r"canary[\s‐‑–-]+islands?": "canary_islands",
    r"cross[\s‐‑–-]+sections?": "cross_section",
    r"neural[\s‐‑–-]+networks?": "neural_network",
    r"public[\s‐‑–-]+health": "public_health",
}
PROPER = re.compile(r"\b(?:" + "|".join(PHRASES) + r")\b", re.I)
BLOCK_MARKUP = re.compile(
    r"</?(?:p|div|br|span|li|ul|ol|em|strong|b|i)(?:\s+[^<>]*)?\s*/?>",
    re.I,
)
BOILERPLATE = ("based", "paper", "using", "study", "studies", "results", "new")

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
    lang: re.compile(r"\b(?:" + "|".join({**SHORT_FORMS, **lemmas}) + r")\b", re.I)
    for lang, lemmas in {**LEMMAS, "unknown": {}}.items()
}
AUDIT_WORDS = (
    *AUDIT_WORDS,
    *sorted(
        set(SHORT_FORMS)
        | {word for group in LEMMAS.values() for word in (*group, *group.values())}
    ),
)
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
    clean = normalize("NFKC", unescape(text))
    clean = MARKUP.sub("", clean)
    clean = BLOCK_MARKUP.sub(" ", clean).replace("\u200b", " ")
    lang = language_hint(clean)
    lemmas = {**SHORT_FORMS, **LEMMAS.get(lang, {})}

    def phrase(match):
        value = match.group()
        return next(
            label
            for pattern, label in PHRASES.items()
            if re.fullmatch(pattern, value, re.I)
        )

    def replace(match):
        token = match.group()
        return token if token.isupper() else lemmas[token.casefold()]

    clean = PROPER.sub(phrase, clean)
    return LEMMA_PATTERNS[lang].sub(replace, clean), lang


def audit_tokens(text):
    decoded = unescape(text)
    tags = sum(m.group(1).casefold() == "inf" for m in MARKUP.finditer(decoded))
    clean = MARKUP.sub("", decoded)
    return {word.casefold() for word in AUDIT_PATTERN.findall(clean)}, tags
