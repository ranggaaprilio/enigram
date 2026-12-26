"""Glossary use cases (plans/ontology-features.md, feature 3, G1): create, change, verify,
reject and delete terms. A contributor writes `proposed` terms; a maintainer's are `verified`
unless asked otherwise. Only a maintainer changes a status, or the content of a term that is no
longer proposed: a person's verified wording is never overwritten by someone with less say."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from enigram.application.ports import CodeGraphRepository, TermRepository
from enigram.domain.access import at_least
from enigram.domain.errors import EnigramError, Forbidden, NotFound
from enigram.domain.term import (
    DESCRIPTION_MAX,
    LINK_KINDS,
    LINK_METHODS,
    MAX_LINKS,
    MAX_SYNONYMS,
    NAME_MAX,
    TERM_STATUSES,
    Term,
    TermLink,
    clean_name,
)

log = logging.getLogger(__name__)
CONTENT = ("name", "description", "synonyms", "links")


@dataclass(frozen=True)
class NewTerm:
    name: str
    description: str = ""
    synonyms: tuple[str, ...] = ()
    links: tuple[dict[str, Any], ...] = ()  # {kind, ref, repo_id?, method?}
    proposed: bool = False  # a maintainer's term waits for review too


def _name(name: str) -> str:
    cleaned = clean_name(name)
    if not cleaned:
        raise EnigramError(f"A term needs a name of 1-{NAME_MAX} characters that says something")
    return cleaned


def _description(text: str) -> str:
    text = text.strip()
    if len(text) > DESCRIPTION_MAX:
        raise EnigramError(f"A description is at most {DESCRIPTION_MAX} characters")
    return text


def _synonyms(values: tuple[str, ...] | list[str], name: str) -> tuple[str, ...]:
    """Spacing squashed, the name and repeats (any case) dropped."""
    seen, out = {name.lower()}, []
    for value in values:
        word = " ".join(str(value).split())
        if not word or word.lower() in seen:
            continue
        if len(word) > NAME_MAX:
            raise EnigramError(f"A synonym is at most {NAME_MAX} characters")
        seen.add(word.lower())
        out.append(word)
    if len(out) > MAX_SYNONYMS:
        raise EnigramError(f"A term has at most {MAX_SYNONYMS} synonyms")
    return tuple(out)


def clean_term(name: str, description: str, synonyms: list[str]) -> dict[str, Any]:
    """A term's own words, checked; EnigramError when one is refused."""
    name = _name(name)
    return {
        "name": name,
        "description": _description(description),
        "synonyms": _synonyms(synonyms, name),
    }


async def links_of(
    graph: CodeGraphRepository | None, links: tuple[dict[str, Any], ...] | list[dict[str, Any]]
) -> tuple[TermLink, ...]:
    """Checked links, repeats dropped; a symbol link must name an indexed symbol."""
    out: dict[tuple[str, str, int | None], TermLink] = {}
    for raw in links:
        kind, ref = str(raw.get("kind", "")), str(raw.get("ref", "")).strip()
        method = str(raw.get("method") or "human")
        repo_id = raw.get("repo_id")
        if kind not in LINK_KINDS or not ref:
            raise EnigramError(f"A link needs kind ({' or '.join(LINK_KINDS)}) and ref")
        if method not in LINK_METHODS:
            raise EnigramError(f"A link's method is one of {LINK_METHODS}")
        if kind == "symbol":
            if not isinstance(repo_id, int) or graph is None:
                raise EnigramError("A symbol link needs repo_id (an indexed repository)")
            if ref not in await graph.symbols_by_id(repo_id, [ref]):
                raise NotFound(f"No symbol {ref} in repository {repo_id}")
        else:
            repo_id = None
        out.setdefault((kind, ref, repo_id), TermLink(kind, ref, repo_id, method))
    if len(out) > MAX_LINKS:
        raise EnigramError(f"A term has at most {MAX_LINKS} links")
    return tuple(out.values())


def _status_fields(status: str, actor: str) -> dict[str, Any]:
    if status == "verified":
        return {"status": status, "verified_by": actor, "verified_at": datetime.now(UTC)}
    return {"status": status, "verified_by": None, "verified_at": None}


async def _free(terms: TermRepository, name: str, own_id: int | None = None) -> None:
    taken = await terms.find_name(name)
    if taken is not None and taken.id != own_id:
        raise EnigramError(f"A term named {taken.name!r} already exists ({taken.status})")


async def create_term(
    graph: CodeGraphRepository | None,
    terms: TermRepository,
    new: NewTerm,
    actor: str,
    role: str | None,
) -> Term:
    name = _name(new.name)
    await _free(terms, name)
    status = "verified" if at_least(role, "maintainer") and not new.proposed else "proposed"
    term = await terms.create(
        {
            "name": name,
            "description": _description(new.description),
            "synonyms": _synonyms(new.synonyms, name),
            "links": await links_of(graph, new.links),
            "generation_status": "ok",
            **_status_fields(status, actor),
        },
        actor,
    )
    log.info("[terms] %s created %d (%s)", actor, term.id, status)
    return term


async def change_term(
    graph: CodeGraphRepository | None,
    terms: TermRepository,
    term_id: int,
    changes: dict[str, Any],
    actor: str,
    role: str | None,
) -> Term:
    """`changes`: any of name, description, synonyms, links, status."""
    term = await terms.get(term_id)
    if term is None:
        raise NotFound(f"No term {term_id}")
    maintainer = at_least(role, "maintainer")
    if "status" in changes and not maintainer:
        raise Forbidden("Only a maintainer verifies or rejects a term")
    if any(k in changes for k in CONTENT) and term.status != "proposed" and not maintainer:
        raise Forbidden(f"Only a maintainer edits a {term.status} term")
    fields: dict[str, Any] = {}
    name = term.name
    if "name" in changes:
        name = _name(changes["name"])
        await _free(terms, name, term.id)
        fields["name"] = name
    if "description" in changes:
        fields["description"] = _description(changes["description"])
    if "synonyms" in changes or "name" in changes:
        fields["synonyms"] = _synonyms(changes.get("synonyms", term.synonyms), name)
    if "links" in changes:
        fields["links"] = await links_of(graph, changes["links"])
    if "status" in changes:
        if changes["status"] not in TERM_STATUSES:
            raise EnigramError(f"status must be one of {TERM_STATUSES}")
        fields |= _status_fields(changes["status"], actor)
    if not fields:
        return term
    updated = await terms.update(term_id, fields)
    log.info("[terms] %s changed %d: %s", actor, term_id, sorted(changes))
    return updated


async def delete_term(terms: TermRepository, term_id: int, actor: str) -> None:
    if not await terms.delete(term_id):
        raise NotFound(f"No term {term_id}")
    log.info("[terms] %s deleted %d", actor, term_id)
