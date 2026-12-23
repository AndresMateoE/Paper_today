"""Motor de relevancia determinístico y explicable.

Cada paper recibe un puntaje transparente y la lista exacta de motivos
por los cuales apareció en el muro (autor seguido, revista, keyword en título/abstract).
"""

from __future__ import annotations

import re
import unicodedata

from paper_today.engine.dedup import normalize_journal_name
from paper_today.models import (
    AuthorRef,
    EvaluationResult,
    FollowedAuthor,
    FollowedJournal,
    KeywordRule,
    Paper,
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_text(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return _NON_ALNUM_RE.sub(" ", ascii_text).strip()


def _normalize_orcid(orcid: str | None) -> str | None:
    if not orcid:
        return None
    return orcid.strip().lower().rstrip("/").split("/")[-1] or None


def _term_in_text(term: str, normalized_text: str) -> bool:
    """Verifica si un término (o frase) aparece con límites de palabra."""
    if not normalized_text:
        return False
    norm_term = _normalize_text(term)
    if not norm_term:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(norm_term)}(?![a-z0-9])"
    return re.search(pattern, normalized_text) is not None


class RelevanceEngine:
    """Evalúa cada paper contra autores seguidos, revistas y reglas temáticas."""

    AUTHOR_MATCH_SCORE = 100.0
    RMN_JOURNAL_SCORE = 25.0
    GENERAL_JOURNAL_BONUS = 10.0

    def __init__(
        self,
        followed_authors: list[FollowedAuthor] | None = None,
        followed_journals: list[FollowedJournal] | None = None,
        keyword_rules: list[KeywordRule] | None = None,
    ) -> None:
        self.followed_authors = [a for a in (followed_authors or []) if a.enabled]
        self.followed_journals = [j for j in (followed_journals or []) if j.enabled]
        self.keyword_rules = [r for r in (keyword_rules or []) if r.enabled]

    def _matches_author(self, followed: FollowedAuthor, paper_author: AuthorRef) -> bool:
        # 1. Match por rol (any / last / first)
        if followed.role_filter == "last" and paper_author.position != "last":
            return False
        if followed.role_filter == "first" and paper_author.position != "first":
            return False

        # 2. Match exacto por OpenAlex ID
        if followed.openalex_id and paper_author.openalex_id:
            if followed.openalex_id.upper() == paper_author.openalex_id.upper():
                return True

        # 3. Match exacto por ORCID
        f_orcid = _normalize_orcid(followed.orcid)
        p_orcid = _normalize_orcid(paper_author.orcid)
        if f_orcid and p_orcid and f_orcid == p_orcid:
            return True

        # 4. Fallback por nombre normalizado
        f_name = _normalize_text(followed.display_name)
        p_name = _normalize_text(paper_author.name)
        if f_name and p_name and f_name == p_name:
            return True

        return False

    def evaluate(self, paper: Paper) -> EvaluationResult:
        """Calcula puntaje y razones explicables de un `Paper`."""
        score = 0.0
        reasons: list[str] = []
        matched_author = False
        matched_journal = False
        matched_rules: list[str] = []

        # 1. Autores seguidos (máxima prioridad)
        seen_followed_names: set[str] = set()
        for followed in self.followed_authors:
            for paper_author in paper.authors:
                if self._matches_author(followed, paper_author):
                    key = followed.openalex_id or _normalize_text(followed.display_name)
                    if key in seen_followed_names:
                        break
                    seen_followed_names.add(key)
                    matched_author = True
                    score += self.AUTHOR_MATCH_SCORE
                    if paper_author.position == "last" and followed.role_filter in ("any", "last"):
                        reasons.append(f"Autor seguido (PI): {followed.display_name}")
                    elif paper_author.position == "first" and followed.role_filter == "first":
                        reasons.append(f"Autor seguido (1er autor): {followed.display_name}")
                    else:
                        reasons.append(f"Autor seguido: {followed.display_name}")
                    break

        # 2. Detección de revista seguida
        norm_journal = normalize_journal_name(paper.journal)
        is_pure_rmn_journal = False
        matched_general_journal_name: str | None = None
        if norm_journal:
            for journal in self.followed_journals:
                if normalize_journal_name(journal.name) == norm_journal:
                    if journal.kind == "rmn":
                        is_pure_rmn_journal = True
                        matched_journal = True
                        score += self.RMN_JOURNAL_SCORE
                        reasons.append(f"Revista RMN: {paper.journal}")
                    else:
                        matched_general_journal_name = paper.journal
                    break

        # 3. Reglas de palabras clave
        norm_title = _normalize_text(paper.title)
        norm_abstract = _normalize_text(paper.abstract)
        norm_topics = _normalize_text(" ".join(paper.topics))
        norm_title_abs = f"{norm_title} {norm_abstract}".strip()
        norm_all = f"{norm_title_abs} {norm_topics}".strip()

        for rule in self.keyword_rules:
            # Exclusiones primero
            if any(_term_in_text(exc, norm_title_abs) for exc in rule.exclude):
                continue

            # Contexto obligatorio (ej. 'nmr' para 'porous media'), salvo revista RMN pura
            if rule.require_any and not is_pure_rmn_journal:
                if not any(_term_in_text(req, norm_all) for req in rule.require_any):
                    continue

            in_title = any(_term_in_text(term, norm_title) for term in rule.terms)
            in_abstract = any(_term_in_text(term, norm_abstract) for term in rule.terms)
            in_topics = any(_term_in_text(term, norm_topics) for term in rule.terms)

            if in_title:
                score += rule.weight
                matched_rules.append(rule.name)
                reasons.append(f"Keyword: {rule.name} (título)")
            elif in_abstract:
                score += rule.weight * 0.7
                matched_rules.append(rule.name)
                reasons.append(f"Keyword: {rule.name} (abstract)")
            elif in_topics:
                score += rule.weight * 0.5
                matched_rules.append(rule.name)
                reasons.append(f"Keyword: {rule.name} (topics)")

        # Bonus por revista general solo si además hubo señal de autor o keyword
        if matched_general_journal_name and (matched_author or matched_rules):
            matched_journal = True
            score += self.GENERAL_JOURNAL_BONUS
            reasons.append(f"Revista: {matched_general_journal_name}")

        return EvaluationResult(
            score=round(score, 1),
            match_reasons=reasons,
            matched_author=matched_author,
            matched_journal=matched_journal,
            matched_rules=matched_rules,
        )
