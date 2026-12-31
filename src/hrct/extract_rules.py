"""Rules-based extractor: explicit changes written in the articles of an act (issue #13).

It reads only ``ParseResult.extraction_blocks`` that are inside an article. In each sentence it
looks for a verb that orders a change ("Modifíquese", "deroga"), and then for the acts and the
parts that the verb affects.

Nothing is guessed. A named act whose affected part is unclear gives an UNRESOLVED event. An
order that names no concrete act ("y sus modificatorias") gives no event: it goes to
``not_understood`` for a person to read.

Not extracted: publication and effective dates, and changes that an act makes to itself.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from hrct.models import (
    ANNEX_SECTION_RE,
    Block,
    ChangeEvent,
    Effect,
    Extractor,
    LegalAct,
    Scope,
    UnitRef,
    short_act_id,
)
from hrct.parse import ParseResult

UNKNOWN_ISSUER = "unknown"  # the text does not always say who issued an act outside the corpus

# All patterns run on text without accents and in lowercase (see _plain).
_LEFT = r"queda(?:ra)?n?\s+(?:\w+mente\s+)?"  # "quedan expresamente derogadas"
_ORDERS: tuple[tuple[Effect | None, str], ...] = (
    (
        Effect.DEROGA,
        rf"derogu?[ae]n?se|{_LEFT}derogad[oa]s?|(?P<now0>derogan?)|(?P<inf0>derogar)",
    ),
    (
        Effect.MODIFICA,
        rf"modifi(?:qu|c)[ea]n?se|{_LEFT}modificad[oa]s?|(?P<now1>modifican?)|(?P<inf1>modificar)",
    ),
    (
        Effect.SUSTITUYE,
        rf"sustituy[ae]n?se|{_LEFT}sustituid[oa]s?|(?P<now2>sustituyen?)|(?P<inf2>sustituir)",
    ),
    (
        Effect.ADICIONA,
        rf"adicion[ea]n?se|{_LEFT}adicionad[oa]s?|(?P<now3>adicionan?)|(?P<inf3>adicionar)",
    ),
    # Orders without an effect of their own in the model: never an event.
    (
        None,
        r"(?:reemplac[ea]|suprim[ae]|elimin[ea]|prorrogu[ea]|subrogu?[ea]|corrij[ae]|aclar[ea])n?se"
        r"|dej[ea]n?(?:se)?\s+sin\s+(?:efectos?|vigencia)"
        r"|(?P<now4>reemplazan?|suprimen?|subrogan?)",
    ),
)
_ORDER_RE = re.compile(
    r"\b(?:" + "|".join(f"(?P<e{i}>{pattern})" for i, (_, pattern) in enumerate(_ORDERS)) + r")\b"
)
# "deroga" is an order only if this act is the one speaking: "La presente resolución rige a
# partir de ... y deroga ...". "Se deroga ..." is one too.
_THIS_ACT_RE = re.compile(r"\b(?:presente|este|esta)\b|\brigen?\b")
_START_RE = re.compile(r"(?:^|[.:;])\s*(?:se\s+)?$")

_SENTENCE_RE = re.compile(r"(?<=[.;])\s+(?=[A-ZÁÉÍÓÚÑ¿“\"(])")
_QUOTED_RE = re.compile(r"[\"“«][^\"“”«»]*(?:[\"”»]|$)")
_HEADING_RE = re.compile(r"^(?:articulo|paragrafo)(?:\s+(?:\d+|transitorio))?\s*[a-z]?\s*[.:]\s*")

_TYPES = {"resolucion": "res", "decreto": "dec", "ley": "ley", "circular": "cir"}
_NUMBER = r"\d{1,3}(?:\.\d{3})+|\d+"
_DATE = r"(?:\d{1,2}\s+de\s+[a-z]+\s+del?\s+)?"
_YEAR = rf"\s+del?\s+{_DATE}(?:19|20)\d{{2}}\b"
_AND = r"\s*(?:,\s*(?:[ye]\s+)?|\s[ye]\s+)\s*"
_NUMBER_SIGN = r"(?:numeros?|nos?\.?|n[º°])"
# A list ends in a number with a year, so "la Resolución 9000 de 2098 y 5 de ..." leaves out the 5
_ACT_LIST = (
    rf"(?:(?:{_NUMBER})(?:{_YEAR})?{_AND}(?:{_NUMBER_SIGN}\s*)?)*(?:{_NUMBER}){_YEAR}"
    rf"|(?:{_NUMBER})\b(?:{_AND}(?:{_NUMBER})\b)*"
)
# "la Resolución 9000 de 2098", "las Resoluciones números 9000, 9001 y 9002 de 2098"
_ACTS_RE = re.compile(
    r"\b(?P<type>resolucion|decreto|ley|circular)(?:es|s)?(?:\s+(?:ley|unico|reglamentario|externa))*"
    rf"\s+(?:{_NUMBER_SIGN}\s*)?(?P<list>{_ACT_LIST})"
)
_ONE_RE = re.compile(
    rf"(?P<number>{_NUMBER})(?:\s+del?\s+{_DATE}(?P<year>(?:19|20)\d{{2}})\b)?(?:{_AND}|$)"
    rf"(?:{_NUMBER_SIGN}\s*)?"
)

_LABEL = r"\d+(?:\.\d+)*(?:-?[a-z]\b)?|[a-z]{1,2}\b\)?"
_PARTS_RE = re.compile(
    r"\b(?P<level>articulo|paragrafo|numeral|literal|anexo)(?:e?s)?(?:\s+tecnicos?)?"
    rf"(?:\s+{_NUMBER_SIGN})?"
    rf"(?:\s+(?P<list>(?!(?:y|e|a|de|al|la|el|en)\b)(?:{_LABEL}|unico)"
    rf"(?:{_AND}(?!(?:el|la|al|de|en)\b)(?:{_LABEL}))*))?"
)
_LEVELS = {
    "articulo": "article", "paragrafo": "paragraph", "numeral": "numeral", "literal": "literal",
}  # fmt: skip

# What happened to the affected part before: "modificado por el artículo 1 de la Resolución ..."
_HISTORY_RE = re.compile(
    r",?\s*\(?\b(?:a\s+su\s+vez\s+)?(?:modificatori[oa]s?\s+del?|(?:modificad|adicionad|sustituid|derogad|subrogad|prorrogad"
    r"|corregid|aclarad)[oa]s?\s+(?:parcialmente\s+)?(?:por|mediante))\s+"
    rf"(?:(?:el|los)\s+articulos?\s+(?:{_LABEL})(?:{_AND}(?:{_LABEL}))*\s+de\s+)?(?:la|el|las|los|del)?\s*"
    + _ACTS_RE.pattern.replace("?P<type>", "?:").replace("?P<list>", "?:")
    + r"\)?,?"
)
# "... el cual quedará así:", "..., cuyo texto es el siguiente:"
_NEW_TEXT_RE = re.compile(
    r",?\s*(?:\b(?:el|la|los|las)\s+cual(?:es)?\b|\bque\s+quedar|\bquedar|\bcuyo\b|\bpor\s+el\s+siguiente"
    r"|\basi\s*:|\bconforme\s+al?\b).*$"
)
# "por la cual se modifica la Resolución ...": the name of an act, which may name others
_ACT_NAME_RE = re.compile(r",?\s*\bpor\s+(?:la|el|medio\s+de\s+la|medio\s+del)\s+cual\b.*$")
# When the change takes effect does not change what is affected
_FROM_DATE_RE = re.compile(
    r",?\s*\ba\s+partir\s+del?\s+(?:\d{1,2}\s+de\s+[a-z]+\s+del?\s+(?:19|20)\d{2}\b"
    r"|(?:la\s+fecha\s+de\s+)?(?:su|la)\s+(?:expedicion|publicacion|(?:entrada\s+en\s+)?vigencia)\b)"
)
# Acts that are not named: no event may be invented for them
_UNNAMED_RE = re.compile(
    r"(?:,|\by|\be|\bjunto\s+con|\bcon)?\s*(?:todas?\s+|todos?\s+)?\bsus\s+(?:respectiv[oa]s\s+)?"
    r"(?:modificatori[oa]s|modificaciones|adiciones|reformas)"
    r"(?:\s*(?:,|y|o)\s*(?:modificatori[oa]s|modificaciones|adiciones|reformas|complementari[oa]s))*"
    r"|(?:,|\by|\be)?\s*(?:las?|los?|aquellas?|demas)\s+(?:\w+\s+){0,2}que\s+l[aoe]s?\s+"
    r"(?:hayan?\s+)?(?:modifi|adicion|sustitu|complement)\w+"
    r"(?:\s*(?:,|y|o)\s*(?:modifi|adicion|sustitu|complement)\w+)*"
)
# "todas las disposiciones que le sean contrarias": no event (guide, answer 2)
_GENERIC_RE = re.compile(
    r"(?:,|\by|\be|\basi\s+como)?\s*(?:a\s+)?(?:tod[oa]s?\s+)?(?:l[ao]s?\s+)?(?:demas\s+)?"
    r"(?:disposicion(?:es)?|normas?|actos?)(?:\s+administrativ[oa]s)?\s*(?:que\s+(?:le|l[ea]s|se)\s+(?:sean?\s+)?)?"
    r"(?:contrari\w+|opong\w+)(?:\s+a\s+(?:la|el|esta|este)(?:\s+presente)?(?:\s+\w+)?)?"
)
_OWN_ACT_RE = re.compile(
    r"\b(?:la|el|esta|este)\s+(?:presente\s+)?(?:resolucion|decreto|ley|circular|acto(?:\s+administrativo)?)\b"
    r"(?!\s+(?:numero|no|n)?\W{0,2}\d)"
)
_EXCEPT_RE = re.compile(r"\b(?:salvo|excepto|excepcion|parcial(?:mente)?|unicamente|solo)\b")
_CONNECTORS_RE = re.compile(
    r"\b(?:el|la|los|las|un|una|de|del|al|a|y|e|en|su|integridad|totalidad|expresamente|integralmente"
    r"|totalmente|integramente|asi|como)\b|[\s,;.:()]+"
)


@dataclass(frozen=True)
class NotUnderstood:
    """A sentence that orders a change, or part of it, that gives no event."""

    block_id: str
    reason: str
    text: str


@dataclass
class Extraction:
    events: list[ChangeEvent] = field(default_factory=list)
    not_understood: list[NotUnderstood] = field(default_factory=list)


@dataclass(frozen=True)
class _Change:
    """One affected act, or one part of it, before it is joined with its repetitions."""

    effect: Effect
    act: str  # short id: res-9000-2098
    unit: UnitRef | None
    scope: Scope


def extract_changes(result: ParseResult, corpus: Iterable[LegalAct]) -> Extraction:
    """Candidate events of one act. The same change in two articles is one event."""
    known = {act.short_id: act.id for act in corpus}
    source = short_act_id(result.act_id)
    out = Extraction()
    found: dict[_Change, list[Block]] = {}
    for block in result.extraction_blocks:
        if block.unit.article is None:
            continue
        for sentence in _SENTENCE_RE.split(block.text_normalized):
            changes, reasons = _read_sentence(sentence)
            for change in changes:
                if change.act != source and block not in found.setdefault(change, []):
                    found[change].append(block)
            out.not_understood += [NotUnderstood(block.block_id, r, sentence) for r in reasons]
    out.events = [
        ChangeEvent(
            source_act_id=result.act_id,
            source_unit=blocks[0].unit,
            target_act_id=known.get(change.act, f"co-{UNKNOWN_ISSUER}-{change.act}"),
            target_unit=change.unit,
            effect=change.effect,
            scope=change.scope,
            evidence_block_ids=[b.block_id for b in blocks],
            extractor=Extractor.RULES,
            target_in_corpus=change.act in known,
        )
        for change, blocks in found.items()
    ]
    return out


# ----------------------------------------------------------------------- internals


def _plain(text: str) -> str:
    """Lowercase and without accents. "ñ" is kept as "nn", like in unit labels."""
    text = unicodedata.normalize("NFD", text.lower().replace("ñ", "nn"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"(?<=\d)\s?(?:[º°]|o\b)\.?", "", text)  # "5o" is 5
    return " ".join(text.split())


def _read_sentence(sentence: str) -> tuple[list[_Change], list[str]]:
    text = _HEADING_RE.sub("", _plain(_QUOTED_RE.sub(" ", sentence)))
    orders, reasons = _find_orders(text)
    changes: list[_Change] = []
    waiting: list[Effect | None] = []  # "modifica y adiciona la Resolución ...": same object
    for i, (effect, _, end) in enumerate(orders):
        stop = orders[i + 1][1] if i + 1 < len(orders) else len(text)
        affected = text[end:stop]
        waiting.append(effect)
        if i + 1 < len(orders) and not _CONNECTORS_RE.sub("", affected):
            continue
        for each in waiting:
            new, why = _read_affected(each, affected)
            changes += new
            reasons += why
        waiting = []
    return changes, list(dict.fromkeys(reasons))


def _find_orders(text: str) -> tuple[list[tuple[Effect | None, int, int]], list[str]]:
    """Verbs that order a change, and why others that could do it are not taken."""
    orders: list[tuple[Effect | None, int, int]] = []
    reasons: list[str] = []
    for match in _ORDER_RE.finditer(text):
        groups = match.groupdict()
        [index] = [i for i in range(len(_ORDERS)) if groups[f"e{i}"]]
        before = text[: match.start()]
        starts = _START_RE.search(before) is not None
        after_order = bool(orders) and not _CONNECTORS_RE.sub("", before[orders[-1][2] :])
        if groups.get(f"inf{index}") and not (starts or after_order):
            continue  # "no podrán modificar", "para adicionar": not an order
        if groups.get(f"now{index}") and not (starts or after_order):
            if re.search(r"\b(?:no|cual(?:\s+se)?)\s+$", before):
                continue  # "no modifica", "por la cual se modifica"
            if re.search(r"\bque\s+$", before) or not _THIS_ACT_RE.search(before):
                reasons.append(f"cannot tell who makes the change: {match[0]!r}")
                continue
        orders.append((_ORDERS[index][0], match.start(), match.end()))
    return orders, reasons


def _read_affected(effect: Effect | None, text: str) -> tuple[list[_Change], list[str]]:
    """Acts and parts named after a verb."""
    reasons: list[str] = []
    text = _FROM_DATE_RE.sub(" ", _HISTORY_RE.sub(" ", text))
    if name := _ACT_NAME_RE.search(text):
        if _ACTS_RE.search(name[0]):
            reasons.append("the name of an act names others; cannot tell if they are affected")
        text = text[: name.start()]
    text = _NEW_TEXT_RE.sub("", text)
    if _UNNAMED_RE.search(text):
        reasons.append("it affects acts that are not named")
        text = _UNNAMED_RE.sub(" ", text)
    generic = _GENERIC_RE.search(text) is not None
    text = _GENERIC_RE.sub(" ", text)

    groups = list(_ACTS_RE.finditer(text))
    if effect is None:
        return [], [*reasons, "a change without an effect in the model"]
    if not groups:
        if not (generic or reasons or _OWN_ACT_RE.search(text)):
            reasons.append("no act is named")
        return [], reasons

    changes: list[_Change] = []
    limited = _EXCEPT_RE.search(text) is not None
    position = 0
    for i, group in enumerate(groups):
        acts, complete = _read_acts(group)
        if not complete:
            reasons.append(f"act without a year: {group[0]!r}")
        units, clear = _read_units(text[position : group.start()])
        position = group.end()
        last = i + 1 == len(groups)
        rest = _CONNECTORS_RE.sub("", text[position:]) if last else ""
        clear = clear and not limited and not rest
        for act in acts:
            if not clear or (units and len(acts) > 1):
                changes.append(_Change(effect, act, None, Scope.UNRESOLVED))
            elif units:
                changes += [_Change(effect, act, unit, Scope.SPECIFIC_UNIT) for unit in units]
            elif effect is Effect.DEROGA:
                changes.append(_Change(effect, act, None, Scope.WHOLE_ACT))
            else:  # "modifica la Resolución ...": which part?
                changes.append(_Change(effect, act, None, Scope.UNRESOLVED))
    return changes, reasons


def _read_acts(group: re.Match[str]) -> tuple[list[str], bool]:
    """Short ids. "9000, 9001 y 9002 de 2098": a number without a year takes the next one."""
    ids: list[str] = []
    year: str | None = None
    complete = True
    for item in reversed(list(_ONE_RE.finditer(group["list"]))):
        year = item["year"] or year
        if year is None:
            complete = False
            continue
        number = int(item["number"].replace(".", ""))
        ids.append(f"{_TYPES[group['type']]}-{number}-{year}")
    return ids[::-1], complete


def _read_units(text: str) -> tuple[list[UnitRef], bool]:
    """Units named before an act, and whether all the text was understood.

    "el parágrafo 2 del artículo 5" is one unit; "el artículo 5 y el anexo 1" are two.
    """
    chains: list[dict[str, list[str]]] = []
    end = None
    for match in _PARTS_RE.finditer(text):
        labels = re.findall(rf"{_LABEL}|unico", match["list"] or "")
        labels = [re.sub(r"[\s)-]", "", label) for label in labels]
        labels = ["unnumbered" if label == "unico" else label for label in labels if label != "y"]
        level = match["level"]
        joined = end is not None and re.fullmatch(
            r"\s*(?:de|del|al|a)(?:\s+(?:la|el|los))?\s*", text[end : match.start()]
        )
        if joined and level not in chains[-1]:
            chains[-1][level] = labels
        else:
            chains.append({level: labels})
        end = match.end()
    if _CONNECTORS_RE.sub("", _PARTS_RE.sub(" ", text)):
        return [], False

    units: list[UnitRef] = []
    for chain in chains:
        if "anexo" in chain:
            sections = [f"annex-{label}" for label in chain["anexo"]] or ["annex"]
            if len(chain) > 1 or not all(ANNEX_SECTION_RE.match(s) for s in sections):
                return [], False
            units += [UnitRef(section=section) for section in sections]
            continue
        several = [level for level, labels in chain.items() if len(labels) != 1]
        inner = next(iter(chain))
        if "articulo" not in chain or not all(chain.values()) or several not in ([], [inner]):
            return [], False
        fixed = {_LEVELS[level]: labels[0] for level, labels in chain.items()}
        units += [UnitRef(**fixed | {_LEVELS[inner]: label}) for label in chain[inner]]
    return units, True
