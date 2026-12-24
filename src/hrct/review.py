"""Changes that must not be lost although no act can be credited with them yet.

An article such as "ARTÍCULO 20. DEROGATORIAS" can reach us twice: in the page of the act it
belongs to, with text given by a later act, and quoted in that later act. Extractors read
neither (ADR 0002, ADR 0005), so a repeal written there would disappear. Here every such
article becomes one item to review, with the evidence of each act. Who makes the change is an
open question of the annotation guide (#9): nothing here answers it, and no event is created.
"""

import re
from collections.abc import Iterable

from hrct.models import (
    ArticleRef,
    Block,
    EvidenceOrigin,
    ReviewEvidence,
    ReviewItem,
    short_act_id,
)
from hrct.parse import ParseResult

# Any wording of a change. It is broad on purpose: a needless review is cheaper than a loss.
_CHANGE_RE = re.compile(
    r"\b(?:der[óo]g\w*|modif[ií]\w*|sustit[uú]\w*|adici[óo]n(?!al)\w*|reempl[aá]\w*"
    r"|supr[ií]m\w*|sin\s+efectos?)",
    re.IGNORECASE,
)
# "... o la norma que la modifique, adicione o sustituya", "y sus modificatorias": no change.
_BOILERPLATE_RE = re.compile(
    r"\bsus\s+modificatori[ao]s\b|\bque\s+(?:l[aoe]s?\s+)?(?:(?:modifi|sustitu|adicion|reempla|derog)\w+(?:\s*,\s*|\s+[oyu]\s+)?)+",
    re.IGNORECASE,
)


def mentions_change(text: str) -> bool:
    return _CHANGE_RE.search(_BOILERPLATE_RE.sub(" ", text)) is not None


def changes_to_review(results: Iterable[ParseResult]) -> list[ReviewItem]:
    """Articles whose text mentions a change and was quoted or given by another act."""
    found: dict[tuple[str, ...], tuple[ArticleRef, list[ReviewEvidence]]] = {}
    for result in results:
        for block in result.body_blocks:
            if (block.quoted or block.text_from) and mentions_change(block.text_normalized):
                article, evidence = _evidence(block)
                if article.act and article.article:
                    key = (article.act, article.article)
                else:
                    key = (block.block_id,)  # unknown article: never merged with another
                found.setdefault(key, (article, []))[1].append(evidence)
    return [ReviewItem(article=article, evidence=items) for article, items in found.values()]


def _evidence(block: Block) -> tuple[ArticleRef, ReviewEvidence]:
    if block.quoted is not None:
        origin, given_by = EvidenceOrigin.QUOTED, None
        article = block.quoted
    else:
        origin, given_by = EvidenceOrigin.TEXT_FROM_ANOTHER_ACT, block.text_from
        article = ArticleRef(act=short_act_id(block.act_id), article=block.unit.article)
    return article, ReviewEvidence(block_id=block.block_id, origin=origin, text_from=given_by)
