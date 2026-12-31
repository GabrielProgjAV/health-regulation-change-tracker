"""Annotation spreadsheet: create it empty, and convert it into gold events (issue #10).

The sheet has three tabs, in Spanish because a person fills them in:

- ``Lectura``: text to read, with the id of each block. Articles and annexes are apart.
- ``Cambios``: one row per change.
- ``Control``: one row per act, so "no changes" is not mistaken for "not read yet".

It must not suggest answers. Marked blocks (quoted, or given by another act) only say that they
are marked: naming the other act would point at a change, and that name comes from editorial
notes, which an annotator must not use (ADR 0002). No wording is highlighted.

The sheet holds legal text, so it is never committed. The converted files hold only ids.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import ValidationError

from hrct.models import (
    ACT_TYPE_SLUG,
    ActType,
    AnnotatedAct,
    Block,
    ChangeEvent,
    Effect,
    Extractor,
    LegalAct,
    ReviewStatus,
    Scope,
    UnitRef,
)
from hrct.parse import ParseResult

READING, CHANGES, CONTROL = "Lectura", "Cambios", "Control"
READING_COLUMNS = {
    "Norma": 24,
    "Zona": 13,
    "Lugar": 30,
    "Marca": 20,
    "ID del bloque": 38,
    "Texto": 100,
}
CHANGES_COLUMNS = {
    "Norma que cambia": 26, "Bloques de evidencia": 38, "Efecto": 13, "Norma afectada": 28,
    "Entidad": 16, "Alcance": 17, "Parte afectada": 20, "Fecha de efecto": 16, "Duda": 8,
    "Comentario": 50,
}  # fmt: skip
CONTROL_COLUMNS = {
    "Norma": 26, "Leer artículos": 16, "Leer anexos": 14, "Revisada": 11, "Fecha": 13,
    "Minutos": 10, "Observaciones": 60,
}  # fmt: skip
CHANGE_ROWS = 500  # rows prepared with drop-down lists

ARTICLES, ANNEXES = "Artículos", "Anexos"
QUOTED_MARK, TEXT_FROM_MARK = "Citado", "Dado por otra norma"
NOT_ANNOTATED = "no se anota"
EFFECTS = {
    "Deroga": Effect.DEROGA, "Modifica": Effect.MODIFICA, "Sustituye": Effect.SUSTITUYE,
    "Adiciona": Effect.ADICIONA,
}  # fmt: skip
SCOPES = {
    "Toda la norma": Scope.WHOLE_ACT, "Una parte": Scope.SPECIFIC_UNIT,
    "No se sabe": Scope.UNRESOLVED,
}  # fmt: skip
ACT_TYPE_NAMES = {
    ActType.RESOLUCION: "Resolución", ActType.DECRETO: "Decreto", ActType.LEY: "Ley",
    ActType.CIRCULAR: "Circular",
}  # fmt: skip

_ACT_NAME_RE = re.compile(
    r"^(?P<type>resolucion|decreto|ley|circular)\s+(?:numero\s+)?0*(?P<number>[1-9]\d*)"
    r"\s+de\s+(?P<year>\d{4})$"
)
_PART_RE = re.compile(
    r"(?P<level>articulo|art|paragrafo|par|numeral|num|literal|lit)\.?\s+(?P<label>[0-9a-zñ.]+)"
)
# "anexo 1", "anexo técnico 1" and "anexo técnico número 1" are the same annex
_ANNEX_RE = re.compile(
    r"^anexo(?:\s+tecnico)?(?:\s+(?:numero|no\.?))?(?:\s+(?P<label>\d+|[a-z]|[ivx]+))?\.?$"
)
_LEVELS = {"art": "article", "par": "paragraph", "num": "numeral", "lit": "literal"}
_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_BAND_FILL = PatternFill("solid", fgColor="D9E1F2")
_MARK_FILL = PatternFill("solid", fgColor="EDEDED")
_WRAP = Alignment(wrap_text=True, vertical="top")


@dataclass
class SheetConversion:
    events: list[ChangeEvent] = field(default_factory=list)
    reviewed: list[AnnotatedAct] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # to fix; nothing is written
    pending: list[str] = field(default_factory=list)  # left out on purpose, with the reason
    warnings: list[str] = field(default_factory=list)  # converted, but worth a second look


def act_name(act: LegalAct) -> str:
    return f"{ACT_TYPE_NAMES[act.act_type]} {act.number} de {act.year}"


# ------------------------------------------------------------------------- create


def create_sheet(path: Path, acts: list[tuple[LegalAct, ParseResult | None]]) -> None:
    """Write an empty annotation sheet. Never overwrites: it could hold hours of work.

    An act without a usable capture (``None``) is listed in Control but not annotated.
    """
    if path.exists():
        raise FileExistsError(path)
    book = Workbook()
    reading, changes, control = book.active, book.create_sheet(CHANGES), book.create_sheet(CONTROL)
    reading.title = READING
    first_rows = _fill_reading(reading, acts)
    _fill_control(control, acts, first_rows)
    _fill_changes(changes, len(acts))
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)


def _fill_reading(
    sheet: Worksheet, acts: list[tuple[LegalAct, ParseResult | None]]
) -> dict[tuple[str, str], int]:
    """Returns the row where the articles and the annexes of each act start."""
    _header(sheet, READING_COLUMNS)
    first_rows: dict[tuple[str, str], int] = {}
    for act, result in acts:
        if result is None:
            continue
        name = act_name(act)
        zones = {ARTICLES: [], ANNEXES: []}
        for block in result.body_blocks:
            is_annex = (block.unit.section or "").startswith("annex")
            zones[ANNEXES if is_annex else ARTICLES].append(block)
        for zone, blocks in zones.items():
            if not blocks:
                continue
            row = sheet.max_row + 1
            first_rows[name, zone] = row
            _write_row(sheet, row, [name, zone, None, None, None, f"{name} · {zone}".upper()])
            for cell in sheet[row]:
                cell.font, cell.fill = Font(bold=True), _BAND_FILL
            for block in blocks:
                row += 1
                mark = _mark(block)
                values = [name, zone, _place(block.unit), mark, block.block_id, _text(block)]
                _write_row(sheet, row, values)
                if mark:
                    sheet.cell(row, 4).fill = _MARK_FILL
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(READING_COLUMNS))}{sheet.max_row}"
    return first_rows


def _fill_changes(sheet: Worksheet, act_count: int) -> None:
    _header(sheet, CHANGES_COLUMNS)
    acts = f"{CONTROL}!$A$2:$A${act_count + 1}"
    _drop_down(sheet, "A", f"={acts}")
    _drop_down(sheet, "C", _choices(EFFECTS))
    _drop_down(sheet, "D", f"={acts}", strict=False)  # acts outside the corpus are typed in
    _drop_down(sheet, "F", _choices(SCOPES))
    _drop_down(sheet, "I", _choices(["sí"]))
    for row in sheet.iter_rows(min_row=2, max_row=CHANGE_ROWS + 1, max_col=len(CHANGES_COLUMNS)):
        for cell in row:
            cell.alignment = _WRAP
        row[7].number_format = "yyyy-mm-dd"


def _fill_control(
    sheet: Worksheet,
    acts: list[tuple[LegalAct, ParseResult | None]],
    first_rows: dict[tuple[str, str], int],
) -> None:
    _header(sheet, CONTROL_COLUMNS)
    for row, (act, result) in enumerate(acts, start=2):
        name = act_name(act)
        _write_row(sheet, row, [name])
        for column, zone in ((2, ARTICLES), (3, ANNEXES)):
            if target := first_rows.get((name, zone)):
                cell = sheet.cell(row, column, "Ir")
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{READING}'!A{target}")
                cell.font = Font(color="0563C1", underline="single")
        if result is None:
            sheet.cell(row, 4, NOT_ANNOTATED)
            sheet.cell(row, 7, "Cobertura insuficiente: la página no tiene la norma completa.")
        sheet.cell(row, 5).number_format = "yyyy-mm-dd"
    _drop_down(sheet, "D", _choices(["sí", "no", NOT_ANNOTATED]), rows=len(acts))


def _header(sheet: Worksheet, columns: dict[str, int]) -> None:
    for i, (name, width) in enumerate(columns.items(), start=1):
        cell = sheet.cell(1, i, name)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), _HEADER_FILL
        sheet.column_dimensions[get_column_letter(i)].width = width
    sheet.freeze_panes = "A2"


def _write_row(sheet: Worksheet, row: int, values: list[str | None]) -> None:
    for column, value in enumerate(values, start=1):
        cell: Cell = sheet.cell(row, column)
        cell.alignment = _WRAP
        if value is not None:
            cell.value = value
            cell.data_type = "s"  # a text that starts with "=" is not a formula


def _choices(values: Iterable[str]) -> str:
    return f'"{",".join(values)}"'


def _drop_down(
    sheet: Worksheet, column: str, source: str, *, strict: bool = True, rows: int = CHANGE_ROWS
) -> None:
    rule = DataValidation(type="list", formula1=source, allow_blank=True, showErrorMessage=strict)
    sheet.add_data_validation(rule)
    rule.add(f"{column}2:{column}{rows + 1}")


def _mark(block: Block) -> str | None:
    if block.quoted is not None:
        return QUOTED_MARK
    return TEXT_FROM_MARK if block.text_from is not None else None


def _text(block: Block) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", block.text_normalized)


def _place(unit: UnitRef) -> str:
    if unit.section:
        kind, _, label = unit.section.partition("-")
        names = {"annex": "Anexo", "chapter": "Capítulo", "closing": "Cierre"}
        return f"{names.get(kind, kind)} {label.replace('-', ' ')}".strip()
    if not unit.article:
        return "Preámbulo"
    parts = [("Art.", unit.article), ("par.", unit.paragraph), ("num.", unit.numeral)]
    parts.append(("lit.", unit.literal and unit.literal.replace("nn", "ñ")))
    return " ".join(
        f"{name} {'único' if label == 'unnumbered' else label}" for name, label in parts if label
    )


# ------------------------------------------------------------------------ convert


def convert_sheet(
    path: Path, corpus: list[LegalAct], results: Iterable[ParseResult]
) -> SheetConversion:
    """Read a filled-in sheet. Every message names the tab and the row to look at."""
    book = load_workbook(path, data_only=True)
    out = SheetConversion()
    rows: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for tab, columns in (
        (READING, READING_COLUMNS), (CHANGES, CHANGES_COLUMNS), (CONTROL, CONTROL_COLUMNS),
    ):  # fmt: skip
        if tab not in book.sheetnames:
            out.problems.append(f"tab {tab!r} is missing")
        elif missing := [c for c in columns if c not in [cell.value for cell in book[tab][1]]]:
            out.problems.append(f"tab {tab!r} has no column {', '.join(missing)}")
        else:
            rows[tab] = _read_rows(book[tab])
    if out.problems:
        return out
    out.problems += _formulas_without_result(path, book)

    results = list(results)
    names = {_plain(act_name(act)): act for act in corpus}
    reader = _ChangeReader(
        names=names,
        blocks={b.block_id: b for r in results for b in r.body_blocks},
        shown={row["ID del bloque"]: row["Texto"] for _, row in rows[READING]},
    )
    done = _read_control(rows[CONTROL], names, {r.act_id for r in results}, out)
    seen: dict[tuple, int] = {}
    for number, row in rows[CHANGES]:
        where = f"{CHANGES} row {number}"
        try:
            event, reason = reader.read(row)
        except ValidationError as error:
            out.problems += [f"{where}: {e['msg']}" for e in error.errors()]
            continue
        except ValueError as error:
            out.problems.append(f"{where}: {error}")
            continue
        if event is None:
            out.pending.append(f"{where}: {reason}")
            continue
        key = (event.source_unit, event.source_act_id, event.target_act_id, event.target_unit)
        key = (*key, event.effect)
        if key in seen:
            out.problems.append(f"{where}: same change as row {seen[key]}")
            continue
        seen[key] = number
        if warning := reader.entity_warning(row, event):
            out.warnings.append(f"{where}: {warning}")
        if event.source_act_id not in done:
            out.pending.append(f"{where}: its act is not marked as 'Revisada' in {CONTROL}")
            continue
        out.events.append(event)
    return out


def _read_rows(sheet: Worksheet) -> list[tuple[int, dict[str, Any]]]:
    header, *body = sheet.iter_rows(values_only=True)
    rows = []
    for number, values in enumerate(body, start=2):
        cleaned = [v.strip() or None if isinstance(v, str) else v for v in values]
        if any(v is not None for v in cleaned):
            rows.append((number, dict(zip(header, cleaned, strict=False))))
    return rows


def _formulas_without_result(path: Path, values: Workbook) -> list[str]:
    """Formulas whose result is not saved in the file: they would be read as empty cells."""
    problems = []
    with_formulas = load_workbook(path)
    for tab in (CHANGES, CONTROL):
        for cells in with_formulas[tab].iter_rows(min_row=2):
            problems += [
                f"{tab} row {cell.row}: {with_formulas[tab].cell(1, cell.column).value!r} is a "
                "formula without a saved result; write the value"
                for cell in cells
                if cell.data_type == "f" and values[tab][cell.coordinate].value is None
            ]
    return problems


def _read_control(
    rows: list[tuple[int, dict[str, Any]]],
    names: dict[str, LegalAct],
    usable: set[str],
    out: SheetConversion,
) -> set[str]:
    done: set[str] = set()
    for number, row in rows:
        where = f"{CONTROL} row {number}"
        act = names.get(_plain(row["Norma"]))
        if act is None:
            out.problems.append(f"{where}: {row['Norma']!r} is not in the corpus")
        elif _plain(row["Revisada"]) == "si" and act.id not in usable:
            out.problems.append(
                f"{where}: 'Revisada' cannot be 'sí': {act_name(act)} has no usable capture"
            )
        elif _plain(row["Revisada"]) == "si":
            try:
                reviewed = AnnotatedAct(
                    act_id=act.id, reviewed_on=_read_date(row["Fecha"]), minutes=row["Minutos"]
                )
            except ValidationError:
                out.problems.append(f"{where}: 'Minutos' must be a whole number")
            except ValueError as error:
                out.problems.append(f"{where}: {error}")
            else:
                out.reviewed.append(reviewed)
                done.add(act.id)
    return done


@dataclass
class _ChangeReader:
    names: dict[str, LegalAct]
    blocks: dict[str, Block]
    shown: dict[str, str]  # block id -> text the annotator saw

    def read(self, row: dict[str, Any]) -> tuple[ChangeEvent | None, str]:
        """The event, or ``None`` and why it is left out. ``ValueError`` if it needs a fix."""
        if row["Duda"] is not None:
            return None, "marked as 'Duda'"
        required = ("Norma que cambia", "Bloques de evidencia", "Efecto", "Norma afectada")
        if empty := [c for c in (*required, "Alcance") if row[c] is None]:
            raise ValueError(f"empty: {', '.join(empty)}")

        source = self.names.get(_plain(row["Norma que cambia"]))
        if source is None:
            raise ValueError(f"{row['Norma que cambia']!r} is not in the corpus")
        evidence = [
            self._block(i, source)
            for i in re.split(r"[\s,;]+", str(row["Bloques de evidencia"]).strip(" ,;"))
        ]
        marked = [b for b in evidence if b.quoted or b.text_from]
        if marked and len(marked) < len(evidence):
            raise ValueError("evidence mixes marked and unmarked blocks; keep only one kind")

        effect = _pick(EFFECTS, row, "Efecto")
        scope = _pick(SCOPES, row, "Alcance")
        target_id, in_corpus = self._target(row)
        if target_id == source.id:
            raise ValueError("an act that changes itself is out of scope (guide, answer 5)")
        effective = _read_date(row["Fecha de efecto"])
        part = _plain(row["Parte afectada"])
        if marked:
            return None, "change inside marked text: to review, not evaluated (guide, answer 6)"
        if scope is Scope.SPECIFIC_UNIT and not part:
            raise ValueError("'Alcance' is 'Una parte' but 'Parte afectada' is empty")
        if scope is Scope.WHOLE_ACT and part:
            raise ValueError("'Alcance' is 'Toda la norma' but 'Parte afectada' is not empty")
        event = ChangeEvent(
            source_act_id=source.id,
            source_unit=evidence[0].unit,
            target_act_id=target_id,
            target_unit=read_part(part) if part else None,
            effect=effect,
            scope=scope,
            evidence_block_ids=[b.block_id for b in evidence],
            effective_date=effective,
            review_status=ReviewStatus.ACCEPTED,
            extractor=Extractor.MANUAL,
            target_in_corpus=in_corpus,
        )
        return event, ""

    def _block(self, block_id: str, source: LegalAct) -> Block:
        block = self.blocks.get(block_id)
        if block is None:
            raise ValueError(f"block {block_id!r} does not exist")
        if block.act_id != source.id:
            raise ValueError(f"block {block_id!r} is not from {act_name(source)}")
        if self.shown.get(block_id) != _text(block):
            raise ValueError(f"block {block_id!r} has changed since the sheet was created")
        return block

    def entity_warning(self, row: dict[str, Any], event: ChangeEvent) -> str | None:
        """'Entidad' is not needed for an act of the corpus, but it must not contradict it."""
        written = _entity(row["Entidad"])
        if not written or not event.target_in_corpus:
            return None
        act = next(a for a in self.names.values() if a.id == event.target_act_id)
        if written in (act.id.split("-")[1], _entity(act.issuer)):
            return None
        return (
            f"'Entidad' says {row['Entidad']!r}, but {act_name(act)} of the corpus is from "
            f"{act.issuer}; converted as the act of the corpus"
        )

    def _target(self, row: dict[str, Any]) -> tuple[str, bool]:
        name = _plain(row["Norma afectada"])
        if name in self.names:
            return self.names[name].id, True
        match = _ACT_NAME_RE.match(name)
        if match is None:
            raise ValueError("'Norma afectada' must read like 'Resolución 9000 de 2099'")
        normal = f"{match['type']} {match['number']} de {match['year']}"  # without leading zeros
        if normal in self.names:
            return self.names[normal].id, True
        issuer = _entity(row["Entidad"])
        if not issuer:
            raise ValueError("'Entidad' is needed: the affected act is not in the corpus")
        slug = ACT_TYPE_SLUG[ActType(match["type"].upper())]
        return f"co-{issuer}-{slug}-{match['number']}-{match['year']}", False


def read_part(text: str) -> UnitRef:
    """``"art 5 par 2 lit b"`` or ``"anexo 1"`` -> the affected unit. One part per row."""
    plain = re.sub(r"(?<=\d)(?:[º°]|o\b)", "", _plain(text))  # "5o" is 5
    if annex := _ANNEX_RE.match(plain):
        return UnitRef(section=f"annex-{annex['label']}" if annex["label"] else "annex")
    levels: dict[str, str] = {}
    for match in _PART_RE.finditer(plain):
        level = _LEVELS[match["level"][:3]]
        if level in levels:
            raise ValueError(f"'Parte afectada' {text!r} names two parts; use one row for each")
        label = match["label"].strip(".").replace("ñ", "nn")
        levels[level] = "unnumbered" if label == "unico" else label
    rest = re.sub(r"[\s,;.]+|\bdel?\b|\bla\b", "", _PART_RE.sub("", plain))
    if "article" not in levels or rest:
        raise ValueError(
            f"'Parte afectada' {text!r} must read like 'art 5 par 2 num 1 lit b' or 'anexo 1'"
        )
    return UnitRef(**levels)


def _entity(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _plain(value))


def _pick(options: dict[str, Any], row: dict[str, Any], column: str) -> Any:
    found = {_plain(name): value for name, value in options.items()}.get(_plain(row[column]))
    if found is None:
        raise ValueError(f"{column!r} must be one of: {', '.join(options)}")
    return found


def _read_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(value), pattern).date()
        except ValueError:
            continue
    raise ValueError(f"date {value!r} must be written as 2099-12-31")


def _plain(value: Any) -> str:
    """Lowercase, without accents (ñ is kept) and with single spaces."""
    text = str(value if value is not None else "").lower().replace("ñ", "\0")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return " ".join(text.replace("\0", "ñ").split())
