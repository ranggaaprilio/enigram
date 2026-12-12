"""Glossary terms (plans/ontology-features.md, feature 3): a business word, what it means, the
other words people use for it, and where it lives in the code and documents.

A term is not an Annotation: a note has exactly one target and no synonyms. Terms follow the
notes' approval flow: a draft or a contributor's term is `proposed`, a maintainer verifies or
rejects it. Each link records how it was made (`human`, `name_match` or `llm_pick`, most trusted
first) so a reader knows which ones a person chose."""

import re
from dataclasses import dataclass
from datetime import datetime

TERM_STATUSES = ("proposed", "verified", "rejected")
GENERATION_STATUSES = ("ok", "fallback")  # fallback: the model's name was unusable
LINK_KINDS = ("symbol", "document")
LINK_METHODS = ("human", "name_match", "llm_pick")
NAME_MAX = 80
DESCRIPTION_MAX = 2000
MAX_SYNONYMS = 10
MAX_LINKS = 50
JUNK_NAMES = {"", "unnamed", "unknown", "none", "null", "n/a", "term"}


@dataclass(frozen=True)
class TermLink:
    kind: str  # one of LINK_KINDS
    ref: str  # a symbol id ("<file>#<qualified_name>") or a document name
    repo_id: int | None  # code_repos.id, symbol links only
    method: str  # one of LINK_METHODS


@dataclass(frozen=True)
class Term:
    id: int
    name: str
    description: str
    synonyms: tuple[str, ...]
    status: str
    generation_status: str
    links: tuple[TermLink, ...]
    author: str
    verified_by: str | None
    verified_at: datetime | None
    created_at: datetime
    updated_at: datetime


def clean_name(name: str) -> str:
    """Spacing squashed; '' for a name that says nothing (JUNK_NAMES) or is too long."""
    name = " ".join(str(name).split())
    if name.lower() in JUNK_NAMES or len(name) > NAME_MAX:
        return ""
    return name


def written_in(word: str, text: str) -> bool:
    """`word` appears in `text` as whole words, any case: a synonym must be written in the source,
    never inferred, and "rate" must not match inside "generate"."""
    words = word.split()
    if not words:
        return False
    pattern = r"\b" + r"\s+".join(re.escape(w) for w in words) + r"\b"
    return re.search(pattern, text, re.IGNORECASE) is not None
