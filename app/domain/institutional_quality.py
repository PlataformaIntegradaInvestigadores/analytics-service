"""Conservative institutional text policy; never rewrites the source delivery."""

import re
from html import unescape
from unicodedata import normalize

from app.domain.common import fingerprint
from app.domain.linguistic_quality import (
    BLOCK_MARKUP,
    BOILERPLATE,
    LEMMAS,
    MARKUP,
    SHORT_FORMS,
    language_hint,
)
from app.domain.linguistic_quality import PHRASES as V2_PHRASES

POLICY = "centinela-institutional-lexical-v3"
EN = {
    **LEMMAS["en"],
    "islands": "island",
    "students": "student",
    "universities": "university",
    "companies": "company",
    "tourists": "tourist",
    "cells": "cell",
    "patients": "patient",
    "studies": "study",
    "systems": "system",
    "devices": "device",
    "applications": "application",
    "technologies": "technology",
    "functions": "function",
    "inequalities": "inequality",
    "countries": "country",
    "populations": "population",
    "forests": "forest",
    "ecosystems": "ecosystem",
    "watersheds": "watershed",
    "habitats": "habitat",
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
    "teachers": "teacher",
    "properties": "property",
}
ES = {
    **LEMMAS["es"],
    "islas": "isla",
    "estudiantes": "estudiante",
    "universidades": "universidad",
    "empresas": "empresa",
    "turistas": "turista",
    "células": "célula",
    "bosques": "bosque",
    "pacientes": "paciente",
    "modelos": "modelo",
}
SAFE = dict(SHORT_FORMS)
PHRASES = {
    **V2_PHRASES,
    r"gal[aá]pagos[\s‐‑–-]+islands?": "galapagos_islands",
    r"islas?[\s‐‑–-]+gal[aá]pagos": "galapagos_islands",
    r"canary[\s‐‑–-]+islands?": "canary_islands",
    r"machine[\s‐‑–-]+learning": "machine_learning",
    r"deep[\s‐‑–-]+learning": "deep_learning",
    r"neural[\s‐‑–-]+networks?": "neural_network",
    r"public[\s‐‑–-]+health": "public_health",
    r"latin[\s‐‑–-]+america": "latin_america",
    r"sars[\s‐‑–-]+cov[\s‐‑–-]+2": "sars_cov_2",
    r"covid[\s‐‑–-]+19": "covid_19",
}
TOKEN_PATTERN = r"(?u)\b[^\W\d_]\w+\b"
STOPWORDS = tuple(sorted({*BOILERPLATE, "proposed"}))
RULES_SHA256 = fingerprint([EN, ES, SAFE, PHRASES, STOPWORDS, TOKEN_PATTERN])


def vocabulary_audit(model):
    """Report unresolved lexical pairs; never silently apply ambiguous rules."""
    vocabulary = set(model["vocabulary"])
    pairs = sorted(
        {
            (a, b)
            for rules in (EN, ES, SAFE)
            for a, b in rules.items()
            if a != b and a in vocabulary and b in vocabulary
        }
    )
    return {
        "vocabulary_size": len(vocabulary),
        "remaining_variant_pairs": [list(pair) for pair in pairs],
        "protected_phrase_count": sum("_" in term for term in vocabulary),
        "generic_terms_remaining": sorted(vocabulary & set(STOPWORDS)),
        "rules_sha256": RULES_SHA256,
        "review_required": True,
        "scope": (
            "Finite audited rules, not a universal lemmatizer. Unknown/mixed "
            "language and protected uppercase terms require contextual review."
        ),
    }


def normalize_record(title, abstract):
    """One language hint for both fields; fixed finite rules, no suffix stripping."""
    source = " ".join(x or "" for x in (title, abstract))
    cleaned = normalize("NFKC", unescape(source))
    cleaned = BLOCK_MARKUP.sub(" ", MARKUP.sub("", cleaned))
    cleaned = re.sub(r"[\u200b\ufeff]", " ", cleaned)
    lang = language_hint(cleaned)
    rules = {**SAFE, **({"en": EN, "es": ES}.get(lang, {}))}
    changed = {}
    fields = []
    for value in (title, abstract):
        text = normalize("NFKC", unescape(value or ""))
        text = BLOCK_MARKUP.sub(" ", MARKUP.sub("", text))
        text = re.sub(r"[\u200b\ufeff]", " ", text)
        for pattern, replacement in PHRASES.items():
            text, count = re.subn(
                r"\b(?:" + pattern + r")\b", replacement, text, flags=re.I
            )
            if count:
                changed[replacement] = changed.get(replacement, 0) + count

        def replace(match):
            token = match.group()
            result = token if token.isupper() else rules.get(token.casefold(), token)
            if result != token:
                changed[token.casefold() + "→" + result] = (
                    changed.get(token.casefold() + "→" + result, 0) + 1
                )
            return result

        text = re.sub(r"(?u)\b[^\W\d_]+\b", replace, text)
        fields.append(" ".join(text.split()))
    return fields, {
        "language_hint": lang,
        "changed": fields != [title or "", abstract or ""],
        "rule_counts": changed,
        "policy": POLICY,
        "rules_sha256": RULES_SHA256,
    }
