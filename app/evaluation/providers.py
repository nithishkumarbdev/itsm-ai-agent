"""Deterministic stand-ins for the LLM and embedding provider, used by evaluation's
"deterministic" mode so the dataset can run without an API key.

These are NOT the mock objects used by the test suite (tests/conftest.py): those are
scripted to return a fixed, pre-agreed answer, which is exactly right for testing that the
*pipeline* handles a given result correctly, but would be circular here -- an evaluation
whose classifier is told the expected category in advance measures nothing. `KeywordClassifierLLM`
instead classifies from the ticket's own words, with no knowledge of what the dataset expects,
the same way EvaluationEmbeddingClient's hashing has no knowledge of which document "should"
match. Both are intentionally weak stand-ins for a real model: deterministic mode measures
whether the *pipeline* (routing, retrieval, guardrails, tools) behaves correctly given some
classification, not whether classification is good. Classification and resolution QUALITY are
only measured in "real" mode, against the actual configured provider.
"""

import hashlib
import math
import re

from app.llm.base import LLMClient

_STOPWORDS = frozenset(
    """a an and are as at be been but by can do does for from has have how i if in into is it its
    my no not of on or our so that the their them then there these they this to up us was we were
    what when which who will with you your me am after before also any each few more most other
    some such than too very just need help please want""".split()
)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def _words(text: str) -> set[str]:
    # Hyphens are dropped before splitting into words, so "Wi-Fi" and "wifi" are the same
    # token; without this, the plain regex split would turn "Wi-Fi" into the two short,
    # meaningless tokens "wi" and "fi", matching neither.
    normalized = text.lower().replace("-", "")
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", normalized) if w not in _STOPWORDS and len(w) > 1}


class EvaluationEmbeddingClient:
    """Deterministic bag-of-words hashing embedder, identical in method to the one the test
    suite uses (tests/conftest.py MockEmbeddingClient), so Recall@K measured here is
    consistent with what Phase 6's tests already validated: relevant queries score above
    about 0.28, unrelated ones stay below about 0.15."""

    def __init__(self, dimension: int = 1024):
        self.dimension = dimension
        self.model = f"eval-bow-{dimension}"

    def embed_many(self, texts):
        return [self._embed(t) for t in texts]

    def _embed(self, text: str) -> list[float]:
        counts: dict[str, int] = {}
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if word in _STOPWORDS or len(word) < 2:
                continue
            word = _stem(word)
            counts[word] = counts.get(word, 0) + 1
        vector = [0.0] * self.dimension
        for word, count in counts.items():
            slot = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big") % self.dimension
            vector[slot] += 1.0 + math.log(count)
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector


# Checked before the single-word table below. "accessed" and "access" stem to the same word
# (see _stem), which would otherwise make "someone accessed my account" (security) and "I need
# access to a shared drive" (the access/permissions category) indistinguishable by keyword
# alone. Matching the whole phrase first resolves that collision without weakening either
# category's single-word matching.
_SECURITY_PHRASES = [
    re.compile(p) for p in [
        r"\baccessed my\b", r"\bsomeone accessed\b", r"\bunauthorized access\b", r"\bunauthorised access\b",
        r"\blogged (in|into) (to )?my\b", r"\bsign(ed)? in to my\b", r"\bdon'?t recogni[sz]e\b",
    ]
]

# Keyword -> category. Order matters: the first category whose keywords appear wins, so
# security takes precedence over a ticket that also happens to mention "account". This
# mirrors the fixed-precedence style used by app/services/routing.py.
_CATEGORY_KEYWORDS: list[tuple[str, frozenset[str]]] = [
    ("security", frozenset({"hack", "compromise", "suspicious", "unauthorized", "unauthorised",
                            "phishing", "stolen", "breach", "malware", "virus"})),
    ("vpn", frozenset({"vpn"})),
    ("network", frozenset({"wifi", "network", "internet", "connectivity"})),
    ("email", frozenset({"email", "mailbox", "outlook", "inbox"})),
    ("account", frozenset({"password", "locked", "lockout", "mfa", "login", "signin", "authenticator"})),
    ("access", frozenset({"access", "permission", "permissions", "folder"})),
    ("software", frozenset({"install", "installation", "software", "teams", "application", "app"})),
    ("hardware", frozenset({"laptop", "printer", "monitor", "keyboard", "mouse", "battery", "screen", "hardware"})),
]


def _keyword_category(text: str) -> tuple[str, float]:
    """Return (category, confidence) from simple keyword/phrase presence. Confidence is lower
    when nothing matched (an honest "I don't know"), not a fixed number."""
    lowered = text.lower()
    if any(pattern.search(lowered) for pattern in _SECURITY_PHRASES):
        return "security", 0.6
    words = _words(text)
    for category, keywords in _CATEGORY_KEYWORDS:
        if words & {_stem(k) for k in keywords}:
            return category, 0.6
    return "other", 0.2


class KeywordClassifierLLM(LLMClient):
    """A deliberately simple, deterministic LLMClient: classifies from keywords in the
    ticket text, and (for resolution) always writes a safe, generic suggestion citing the
    first piece of evidence it is given, or none if it is given none.

    It never looks at the evaluation dataset's expected answers -- only the ticket text
    handed to it through the normal classification/resolution prompt -- so a case passing is
    not circular. It also intentionally cannot recognise nuance, sarcasm, or ambiguity the
    way a real model might: its low accuracy on AMBIGUOUS cases is the expected, honest
    result of asking a keyword matcher to do a language-understanding job.
    """

    name = "eval-keyword-classifier"

    def generate_structured(self, *, system, user, schema_name, schema):
        if schema_name == "submit_classification":
            return self._classification(user)
        if schema_name == "submit_resolution":
            return self._resolution(schema)
        raise ValueError(f"unknown schema_name {schema_name!r}")  # pragma: no cover

    def _classification(self, user_message: str) -> dict:
        # The prompt wraps the ticket as <title>...</title><description>...</description>;
        # reading the raw message is enough for a keyword match and keeps this provider
        # independent of app.services.classification's exact prompt format.
        category, confidence = _keyword_category(user_message)
        urgency = "high" if category == "security" else ("medium" if confidence >= 0.6 else "low")
        priority = "P1" if category == "security" else ("P3" if confidence >= 0.6 else "P4")
        return {
            "category": category,
            "priority": priority,
            "urgency": urgency,
            "impact": "individual",
            "confidence": confidence,
            "reason": f"Keyword match found for category '{category}'." if confidence >= 0.6 else "No strong keyword match found.",
        }

    def _resolution(self, schema: dict) -> dict:
        valid_ids = schema["properties"]["source_references"]["items"]["properties"]["chunk_id"]["enum"]
        return {
            "suggested_resolution": (
                "Please follow the recommended troubleshooting steps from the retrieved internal "
                "documentation below. If this does not resolve the issue, contact the assigned team."
            ),
            "resolution_confidence": 0.5,
            "source_references": [{"chunk_id": valid_ids[0]}] if valid_ids else [],
            "reason": "Based on the retrieved internal knowledge for this ticket.",
        }
