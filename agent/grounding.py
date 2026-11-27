"""Deterministic checks that terms returned by the model really appear in the source text.

LLMs sometimes add plausible-sounding skills that are not in the document (a "hallucination").
These helpers do not need a model: they flag terms that cannot be found, so the app can show
them as unverified. This is a cheap, reliable guardrail on top of the model's output.
"""

import re

# A "token" is a word-like chunk. The pattern keeps characters that matter in tech names:
# "node.js", "c++", "c#", ".net". Starts with an optional dot, then a letter or digit.
_TOKEN_RE = re.compile(r"\.?[a-z0-9][a-z0-9+#.]*")
# Filler words we ignore when matching multi-word terms like "Experience with Django".
_STOPWORDS = {"a", "an", "and", "or", "of", "for", "with", "the", "in", "on", "to", "using"}


def _stem(token: str) -> str:
    """Very small plural fix so 'APIs' matches 'API'. Applied to both sides."""
    # Leave tech names alone: "node.js" must not become "node.j".
    if "." in token or "+" in token or "#" in token:
        return token
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Lowercase the text and split it into normalized tokens.

    Example: "Uses Node.js, REST APIs." -> ["use", "node.js", "rest", "api"]
    """
    tokens = []
    for raw in _TOKEN_RE.findall(text.lower()):
        token = raw.rstrip(".")  # drop a sentence-ending dot: "python." -> "python"
        if token:
            tokens.append(_stem(token))
    return tokens


def is_grounded(term: str, source_text: str) -> bool:
    """True if the term, or all its meaningful words, appear in the source text."""
    term_tokens = tokenize(term)
    if not term_tokens:
        return False
    source_tokens = tokenize(source_text)

    # Check 1: the whole phrase appears in order ("django rest framework" in the text).
    # Spaces around both sides stop partial-word matches ("go" inside "django").
    phrase = " " + " ".join(term_tokens) + " "
    if phrase in " " + " ".join(source_tokens) + " ":
        return True

    # Check 2 (more lenient): every meaningful word appears SOMEWHERE in the text.
    # Ignore filler words and bare version numbers ("Python 3" is grounded by "Python").
    meaningful = [t for t in term_tokens if t not in _STOPWORDS and not t.isdigit()]
    source_set = set(source_tokens)
    return bool(meaningful) and all(t in source_set for t in meaningful)


def find_ungrounded(terms: list[str], source_text: str) -> list[str]:
    """Return the terms that cannot be found in the source text, keeping their order."""
    return [term for term in terms if not is_grounded(term, source_text)]
