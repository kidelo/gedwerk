"""PDF renderer for a :class:`~gedwerk.viz.data.RenderPayload`.

2-page A4 PDF via :mod:`reportlab`.  Sections (top-to-bottom):

* **Page 1** — KPI banner; KPI definitions table (what each number means);
  sex breakdown (stacked bar); birth-year histogram (recorded/estimated/
  private stacked); age-at-death histogram; parent-child gap histogram;
  Methodik paragraph (privacy rules, estimator, learned-prior).
  Every chart carries a one-line caption explaining what it shows.
* **Page 2** — dynamic Summary block; estimation-outcome matrix
  (confidence x outcome) + outcome legend; confidence x prior-column
  matrix (M / P / FS / Grand / Great); prior-gate panel (5 rows, one per
  prior column); findings table (validate codes, error first); footer
  (title / source SHA-256 / UTC timestamp / version).

Bar charts use :class:`reportlab.graphics.shapes.Rect` + a
:class:`reportlab.graphics.shapes.Drawing`.  Everything else is a plain
:class:`reportlab.platypus.Table`.  This file holds no business logic — the
:class:`~gedwerk.viz.data.RenderPayload` carries every value.
"""

from __future__ import annotations

import os

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from .. import __version__
from .data import RenderPayload


def _caption(text: str) -> Paragraph:
    """Return a short italic 7pt gray caption paragraph for one chart."""
    return Paragraph(text, _CAPTION_STYLE)


def _caption_style() -> object:
    from reportlab.lib.styles import ParagraphStyle

    return ParagraphStyle(
        "viz_caption",
        fontSize=7,
        leading=8,
        textColor=colors.HexColor("#475569"),
        alignment=0,
    )


_CAPTION_STYLE = _caption_style()


def _methodik_style() -> object:
    from reportlab.lib.styles import ParagraphStyle

    return ParagraphStyle(
        "viz_methodik",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#334155"),
        alignment=0,
        spaceBefore=2,
        spaceAfter=2,
    )


_METHODIK_STYLE = _methodik_style()

PAGE_W, PAGE_H = A4
MARGIN = 1.2 * cm

_C_GRID = colors.HexColor("#cbd5e1")
_C_AXIS = colors.HexColor("#6b7280")
_C_TEXT = colors.HexColor("#111827")
_C_BAR_PRIMARY = colors.HexColor("#3347c9")
_C_BAR_EST = colors.HexColor("#a5b4fc")
_C_BAR_PRIV = colors.HexColor("#f87171")
_C_OK = colors.HexColor("#047857")
_C_BAD = colors.HexColor("#b91c1c")
_C_KPI_FILL = colors.HexColor("#eef2ff")
_C_KPI_TEXT = colors.HexColor("#111827")


# ──────────────────────────────────────────────────────────────────────────
# small helpers
# ──────────────────────────────────────────────────────────────────────────


def _pct(n: int, total: int) -> str:
    if not total:
        return "-"
    return f"{n * 100.0 / total:.0f}%"


def _range(min_y: int | None, max_y: int | None) -> str:
    if min_y is None and max_y is None:
        return "-"
    return f"{min_y if min_y is not None else '?'}-{max_y if max_y is not None else '?'}"


# ──────────────────────────────────────────────────────────────────────────
# Section 1: KPI banner
# ──────────────────────────────────────────────────────────────────────────


def _kpi_banner(payload: RenderPayload) -> Table:
    k = payload.kpis
    cells = [
        ("individuals", str(k.individuals)),
        ("families", str(k.families)),
        ("orphans", f"{k.orphans} ({_pct(k.orphans, k.individuals)})"),
        ("sex M", str(k.sex_m)),
        ("sex F", str(k.sex_f)),
        ("other sex", str(k.sex_other)),
        ("birth range", _range(k.birth_min, k.birth_max)),
        ("est.", f"{k.est_count}/{k.total_missing_birth}"),
        ("privacy", f"{k.privacy_yes}/{k.individuals}"),
        ("errors", str(k.errors)),
        ("warnings", str(k.warnings)),
    ]
    labels = [c[0] for c in cells]
    values = [c[1] for c in cells]
    col_w = (PAGE_W - 2 * MARGIN) / len(cells)
    tbl = Table([labels, values], colWidths=[col_w] * len(cells))
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, 0), 7),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#475569")),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 1), (-1, 1), 11),
                ("TEXTCOLOR", (0, 1), (-1, 1), _C_KPI_TEXT),
                ("BACKGROUND", (0, 0), (-1, -1), _C_KPI_FILL),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#94a3b8")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, _C_GRID),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# Section 2: sex breakdown (single stacked bar, M/F/Other)
# ──────────────────────────────────────────────────────────────────────────


def _sex_bar(payload: RenderPayload) -> Drawing:
    k = payload.kpis
    width = PAGE_W - 2 * MARGIN
    height = 40
    d = Drawing(width, height)
    total = max(1, k.sex_m + k.sex_f + k.sex_other)
    bar_y = 16
    bar_h = 14
    x = 0.0
    parts = [
        (k.sex_m, _C_BAR_PRIMARY, "M"),
        (k.sex_f, _C_BAR_PRIV, "F"),
        (k.sex_other, colors.HexColor("#94a3b8"), "Other"),
    ]
    for count, color, _label in parts:
        if not count:
            continue
        w = width * count / total
        d.add(Rect(x, bar_y, w, bar_h, fillColor=color, strokeColor=None))
        if w > 20:
            d.add(String(x + 3, bar_y + 3, f"{_label} {count}", fontSize=7, fillColor=colors.white))
        x += w
    d.add(Line(0, 0, width, 0, strokeColor=_C_AXIS, strokeWidth=0.5))
    d.add(
        String(
            0, height - 5, "Sex breakdown", fontSize=8, fontName="Helvetica-Bold", fillColor=_C_TEXT
        )
    )
    d.add(
        String(
            width - 3, bar_y + 3, f"total {total}", fontSize=7, textAnchor="end", fillColor=_C_AXIS
        )
    )
    return d


# ──────────────────────────────────────────────────────────────────────────
# shared bar-chart helpers
# ──────────────────────────────────────────────────────────────────────────


def _draw_axes(d: Drawing, ox: float, oy: float, plot_w: float, plot_h: float) -> None:
    d.add(Line(ox, oy, ox + plot_w, oy, strokeColor=_C_AXIS, strokeWidth=0.75))
    d.add(Line(ox, oy, ox, oy + plot_h, strokeColor=_C_AXIS, strokeWidth=0.75))


def _draw_year_tickmarks(
    d: Drawing, ox: float, oy: float, ymin: int, ymax: int, span: int, plot_w: float
) -> None:
    step = max(1, span // 8)
    for year in range(ymin, ymax + 1, step):
        x = ox + (year - ymin) * plot_w / span
        d.add(Line(x, oy, x, oy - 3, strokeColor=_C_AXIS, strokeWidth=0.5))
        d.add(String(x, oy - 9, str(year), fontSize=6, textAnchor="middle", fillColor=_C_AXIS))


def _draw_int_tickmarks(
    d: Drawing, ox: float, oy: float, imin: int, imax: int, ispan: int, plot_w: float, label: str
) -> None:
    step = max(1, ispan // 8)
    for i in range(imin, imax + 1, step):
        x = ox + (i - imin) * plot_w / ispan
        d.add(Line(x, oy, x, oy - 3, strokeColor=_C_AXIS, strokeWidth=0.5))
        d.add(String(x, oy - 9, str(i), fontSize=6, textAnchor="middle", fillColor=_C_AXIS))
    d.add(String(ox + plot_w, oy - 6, label, fontSize=6, textAnchor="end", fillColor=_C_AXIS))


def _draw_bar(d: Drawing, ox: float, oy: float, n: int, max_count: int, plot_h: float) -> float:
    return n * plot_h / max_count


# ──────────────────────────────────────────────────────────────────────────
# Section 3: birth-year histogram (stacked recorded/estimated/private)
# ──────────────────────────────────────────────────────────────────────────


def _birth_histogram(payload: RenderPayload) -> Drawing:
    width = PAGE_W - 2 * MARGIN
    height = 140
    d = Drawing(width, height)
    buckets = payload.birth_buckets
    if not buckets:
        d.add(
            String(
                width / 2,
                height / 2,
                "no birth data",
                fontSize=8,
                textAnchor="middle",
                fillColor=_C_AXIS,
            )
        )
        d.add(
            String(
                0,
                height - 5,
                "Birth year",
                fontSize=8,
                fontName="Helvetica-Bold",
                fillColor=_C_TEXT,
            )
        )
        return d

    years = sorted({b.year for b in buckets})
    ymin, ymax = min(years), max(years)
    span = max(ymax - ymin, 1)
    ox, oy = 18, 14
    plot_w = width - 30
    plot_h = height - 45

    by_year: dict[int, dict[str, int]] = {}
    for b in buckets:
        d0 = by_year.setdefault(b.year, {})
        d0[b.kind] = d0.get(b.kind, 0) + b.count
    max_count = max(sum(v.values()) for v in by_year.values()) if by_year else 1

    _draw_axes(d, ox, oy, plot_w, plot_h)
    _draw_year_tickmarks(d, ox, oy, ymin, ymax, span, plot_w)

    bar_w = plot_w / max(span, 1)
    for year, counts in by_year.items():
        x = ox + (year - ymin) * plot_w / span
        base_y: float = oy
        for kind, color in (
            ("recorded", _C_BAR_PRIMARY),
            ("estimated", _C_BAR_EST),
            ("private", _C_BAR_PRIV),
        ):
            n = counts.get(kind, 0)
            if not n:
                continue
            h = _draw_bar(d, ox, oy, n, max_count, plot_h)
            d.add(Rect(x + 1, base_y, max(bar_w - 2, 1.5), h, fillColor=color, strokeColor=None))
            base_y += h

    d.add(
        String(
            0,
            height - 5,
            "Birth year (kept / estimated / private)",
            fontSize=8,
            fontName="Helvetica-Bold",
            fillColor=_C_TEXT,
        )
    )
    legends = [
        (ox + plot_w * 0.65, oy - 18, _C_BAR_PRIMARY, "recorded"),
        (ox + plot_w * 0.78, oy - 18, _C_BAR_EST, "estimated"),
        (ox + plot_w * 0.88, oy - 18, _C_BAR_PRIV, "private"),
    ]
    for x, y, c, label in legends:
        d.add(Rect(x, y - 4, 8, 6, fillColor=c, strokeColor=None))
        d.add(String(x + 10, y - 4, label, fontSize=6, fillColor=_C_TEXT))
    return d


# ──────────────────────────────────────────────────────────────────────────
# Section 4: age-at-death histogram
# ──────────────────────────────────────────────────────────────────────────


def _age_at_death_histogram(payload: RenderPayload) -> Drawing:
    width = PAGE_W - 2 * MARGIN
    height = 150
    d = Drawing(width, height)
    buckets = payload.death_buckets
    if not buckets:
        d.add(
            String(
                width / 2,
                height / 2,
                "no death data",
                fontSize=8,
                textAnchor="middle",
                fillColor=_C_AXIS,
            )
        )
        d.add(
            String(
                0,
                height - 5,
                "Death year",
                fontSize=8,
                fontName="Helvetica-Bold",
                fillColor=_C_TEXT,
            )
        )
        return d
    years = sorted({b.year for b in buckets})
    ymin, ymax = min(years), max(years)
    span = max(ymax - ymin, 1)
    ox, oy = 18, 14
    plot_w = width - 30
    plot_h = height - 45

    counts: dict[int, int] = {}
    for b in buckets:
        counts[b.year] = counts.get(b.year, 0) + b.count
    max_count = max(counts.values()) if counts else 1

    _draw_axes(d, ox, oy, plot_w, plot_h)
    _draw_year_tickmarks(d, ox, oy, ymin, ymax, span, plot_w)

    bar_w = plot_w / max(span, 1)
    for year, n in counts.items():
        x = ox + (year - ymin) * plot_w / span
        h = _draw_bar(d, ox, oy, n, max_count, plot_h)
        d.add(Rect(x + 1, oy, max(bar_w - 2, 1.5), h, fillColor=_C_BAR_PRIMARY, strokeColor=None))
    d.add(
        String(
            0, height - 5, "Death year", fontSize=8, fontName="Helvetica-Bold", fillColor=_C_TEXT
        )
    )
    return d


# ──────────────────────────────────────────────────────────────────────────
# Section 5: parent-child gap histogram
# ──────────────────────────────────────────────────────────────────────────


def _gap_histogram(payload: RenderPayload) -> Drawing:
    width = PAGE_W - 2 * MARGIN
    height = 150
    d = Drawing(width, height)
    gaps = payload.gap_histogram
    if not gaps:
        d.add(
            String(
                width / 2,
                height / 2,
                "no parent-child pairs with both birth years",
                fontSize=8,
                textAnchor="middle",
                fillColor=_C_AXIS,
            )
        )
        d.add(
            String(
                0,
                height - 5,
                "Parent-child gap (years)",
                fontSize=8,
                fontName="Helvetica-Bold",
                fillColor=_C_TEXT,
            )
        )
        return d
    values = list(gaps)
    imin = min(k for k, _v in values)
    imax = max(k for k, _v in values)
    ispan = max(imax - imin, 1)
    ox, oy = 18, 14
    plot_w = width - 30
    plot_h = height - 45
    max_count = max(v for _k, v in values)

    _draw_axes(d, ox, oy, plot_w, plot_h)
    _draw_int_tickmarks(d, ox, oy, imin, imax, ispan, plot_w, "gap (years)")

    bar_w = plot_w / max(ispan, 1)
    for i, n in values:
        x = ox + (i - imin) * plot_w / ispan
        h = _draw_bar(d, ox, oy, n, max_count, plot_h)
        d.add(Rect(x + 1, oy, max(bar_w - 2, 1.5), h, fillColor=_C_BAR_PRIMARY, strokeColor=None))
    d.add(
        String(
            0,
            height - 5,
            "Parent-child gap",
            fontSize=8,
            fontName="Helvetica-Bold",
            fillColor=_C_TEXT,
        )
    )
    return d


# ──────────────────────────────────────────────────────────────────────────
# Section 6: estimation-outcome matrix
# ──────────────────────────────────────────────────────────────────────────


def _outcome_matrix(payload: RenderPayload) -> Table:
    headers: list[object] = ["confidence", "written", "below", "no_anchor", "coarse", "best_guess"]
    order = ("written", "below", "no_anchor", "coarse", "best_guess")
    outcomes = list(payload.outcomes)

    by_conf: dict[str, dict[str, int]] = {}
    for o in outcomes:
        by_conf.setdefault(o.confidence, {})[o.outcome] = o.count
    total_rows = {c: sum(v.values()) for c, v in by_conf.items()}
    grand = sum(total_rows.values())

    rows: list[list[object]] = [headers]
    for conf in ("low", "medium", "high", "unknown"):
        if conf not in by_conf:
            continue
        data: list[object] = [
            conf,
            f"{total_rows[conf]} ({_pct(total_rows[conf], grand)} of total)",
        ]
        for label in order:
            n = by_conf[conf].get(label, 0)
            data.append(str(n) if n else ".")
        rows.append(data)
    col_w_header = (PAGE_W - 2 * MARGIN) * 0.25
    col_w_data = (PAGE_W - 2 * MARGIN) * 0.75 / 5
    tbl = Table(rows, colWidths=[col_w_header] + [col_w_data] * 5)
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, 0), _C_KPI_FILL),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, _C_GRID),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
            ]
        )
    )
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# Section 7: prior-gate panel
# ──────────────────────────────────────────────────────────────────────────


def _prior_gate_panel(payload: RenderPayload) -> Table:
    prior = payload.prior
    headers: list[object] = ["column", "enabled", "n", "band [lo, hi]", "centroid", "reason"]
    rows: list[list[object]] = [headers]
    if prior.reasons:
        global_row: list[object] = [
            f"global: {'PASS' if prior.enabled else 'REJECT'}",
            "-",
            "-",
            "-",
            "-",
            prior.reasons,
        ]
        rows.append(global_row)
    for c in prior.columns:
        band = f"[{c.lo}, {c.hi}]" if c.lo is not None and c.hi is not None else "-"
        centroid = str(c.centroid) if c.centroid is not None else "-"
        enabled = "yes" if c.enabled else "no"
        reason = c.reason if c.reason else "-"
        rows.append([c.name, enabled, str(c.n), band, centroid, reason])
    widths = [0.12, 0.08, 0.06, 0.16, 0.10, 0.48]
    col_w = [w * (PAGE_W - 2 * MARGIN) for w in widths]
    tbl = Table(rows, colWidths=col_w)
    base_style: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), _C_KPI_FILL),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, _C_GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for i, c in enumerate(prior.columns, start=1):
        base_style.append(("TEXTCOLOR", (1, i), (1, i), _C_OK if c.enabled else _C_BAD))
    tbl.setStyle(TableStyle(base_style))
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# Section 8: findings table
# ──────────────────────────────────────────────────────────────────────────


def _findings_table(payload: RenderPayload) -> Table | Paragraph:
    findings = payload.findings
    if not findings:
        return Paragraph("No findings from validation.", _BODY)
    headers: list[object] = ["severity", "code", "count"]
    rows: list[list[object]] = [headers]
    for f in findings:
        row: list[object] = [f.severity, f.code, str(f.count)]
        rows.append(row)
    widths = [0.15, 0.45, 0.40]
    col_w = [w * (PAGE_W - 2 * MARGIN) for w in widths]
    tbl = Table(rows, colWidths=col_w)
    style: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), _C_KPI_FILL),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, _C_GRID),
        ("ALIGN", (2, 1), (2, -1), "CENTER"),
    ]
    for i, f in enumerate(findings, start=1):
        col = _C_BAD if f.severity == "error" else colors.HexColor("#a16207")
        style.append(("TEXTCOLOR", (0, i), (0, i), col))
        style.append(("FONTNAME", (0, i), (0, i), "Helvetica-Bold"))
    tbl.setStyle(TableStyle(style))
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# KPI definitions (what does each number mean?)
# ──────────────────────────────────────────────────────────────────────────


def _kpi_definitions(payload: RenderPayload) -> Table:
    """A short table defining every KPI on the banner (no hover tooltips in PDF)."""
    defs: list[tuple[str, str, str, str]] = [
        (
            "individuals",
            "top-level ``INDI`` records in the source GEDCOM",
            "families",
            "top-level ``FAM`` records in the source GEDCOM",
        ),
        (
            "orphans",
            "``INDI`` records with no ``FAMS``/``FAMC`` link",
            "sex M / F / other",
            "count by ``SEX M`` / ``SEX F`` / other on each ``INDI``",
        ),
        (
            "birth range",
            "earliest / latest recorded ``BIRT`` year in the source",
            "errors / warnings",
            "structural / chronology findings from ``gedwerk-analyze validate``",
        ),
        (
            "est. X/Y",
            "X of Y individuals had no recorded ``BIRT`` and received a decade estimate",
            "privacy X/Y",
            "individuals classified private (assume-living + DEAT/BURI rule)",
        ),
    ]
    rows: list[list[object]] = [list(d) for d in defs]
    widths = [0.22, 0.28, 0.22, 0.28]
    col_w = [w * (PAGE_W - 2 * MARGIN) for w in widths]
    tbl = Table(rows, colWidths=col_w)
    base: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, 0), (0, -1), _C_KPI_FILL),
        ("BACKGROUND", (2, 0), (2, -1), _C_KPI_FILL),
        ("BOX", (0, 0), (-1, -1), 0.25, _C_GRID),
    ]
    tbl.setStyle(TableStyle(base))
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# Methodik block
# ──────────────────────────────────────────────────────────────────────────


def _methodik_block(payload: RenderPayload) -> Paragraph:
    k = payload.kpis
    est = (
        f"<b>{k.est_count}</b> of {k.total_missing_birth} missing birth decades were filled"
        if k.est_count
        else "no estimates were produced (``--estimate-birth`` was not enabled)"
    )
    text = (
        "<b>Methodik</b> — an individual is <i>private</i> when assume-living fires "
        "(no BIRT, DEAT, or BURI) or DEAT shows them long dead; private records keep only "
        "``FAMS``/``FAMC`` plus a privacy name.  The estimator (audit-only, it never classifies "
        "private) then fills the missing birth decades: in this run, "
        f"{est}.  The learned-prior gate reports N/band per column (M and PS reserved in v1)."
    )
    return Paragraph(text, _METHODIK_STYLE)


# ──────────────────────────────────────────────────────────────────────────
# dynamic summary (page 2)
# ──────────────────────────────────────────────────────────────────────────


def _summary_lines(payload: RenderPayload) -> list[str]:
    k = payload.kpis
    lines: list[str] = []
    if k.individuals:
        pcts = k.privacy_yes * 100.0 / k.individuals
        lines.append(
            f"<b>{pcts:.0f}%</b> of individuals "
            f"({k.privacy_yes} of {k.individuals}) are classified private."
        )
    if k.est_count:
        lines.append(
            f"Estimator filled <b>{k.est_count}</b> of <b>{k.total_missing_birth}</b> "
            "missing birth decades (see the light-blue 'estimated' bars in the Birth-year chart)."
        )
    else:
        lines.append(
            "No estimates were produced — re-run <b>``gedwerk-anonymize --estimate-birth``</b> "
            "to fill the Confidence matrices and the 'estimated' bars."
        )
    if k.individuals and k.orphans and k.orphans * 100 / k.individuals >= 5:
        lines.append(
            f"Orphan rate is high: <b>{k.orphans}</b> of {k.individuals} "
            "individuals have no FAMS/FAMC link."
        )
    if k.errors:
        lines.append(
            f"<b>{k.errors}</b> structural error(s) detected from "
            f"``gedwerk-analyze validate`` — see Findings below."
        )
    prior = payload.prior
    if prior.reasons:
        lines.append(
            f"Learned-prior gate: <b>REJECT</b> — {prior.reasons} "
            "(falling back to heuristic anchors)."
        )
    else:
        passed = [c.name for c in prior.columns if c.enabled]
        rejected = [c.name for c in prior.columns if not c.enabled]
        passed_txt = ", ".join(passed) if passed else "none"
        rejected_txt = ", ".join(rejected) if rejected else "none"
        lines.append(
            f"Learned-prior gate: <b>PASS</b> — enabled: {passed_txt}; "
            f"rejected / not yet filled: {rejected_txt}. "
            "M and PS are reserved (v1 never emits)."
        )
    return lines


def _summary_block(payload: RenderPayload) -> list[Paragraph]:
    return [Paragraph("Summary", _BODY)] + [
        Paragraph(line, _BODY) for line in _summary_lines(payload)
    ]


# ──────────────────────────────────────────────────────────────────────────
# Confidence x Column matrix (M / P / FS / Grand / Great)
# ──────────────────────────────────────────────────────────────────────────


def _confidence_column_matrix(payload: RenderPayload) -> Table:
    columns = ("M", "P", "FS", "Grand", "Great")
    cells: dict[tuple[str, str], int] = {}
    for c in payload.confidence_column:
        cells[(c.confidence, c.column)] = cells.get((c.confidence, c.column), 0) + c.count
    headers: list[object] = ["confidence", *columns, "row total"]
    rows: list[list[object]] = [headers]
    row_totals: dict[str, int] = {}
    col_totals: dict[str, int] = {}
    for conf in ("high", "medium", "low", "unknown"):
        if not any((conf, col) in cells for col in columns):
            continue
        row: list[object] = [conf]
        row_total = 0
        for col in columns:
            n = cells.get((conf, col), 0)
            row.append(str(n) if n else ".")
            row_total += n
            col_totals[col] = col_totals.get(col, 0) + n
        row.append(str(row_total) if row_total else ".")
        row_totals[conf] = row_total
        rows.append(row)
    total_row: list[object] = ["col total"]
    grand = 0
    for col in columns:
        n = col_totals.get(col, 0)
        total_row.append(str(n) if n else ".")
        grand += n
    total_row.append(str(grand) if grand else ".")
    rows.append(total_row)
    n_cols = len(columns) + 2
    col_w = (PAGE_W - 2 * MARGIN) / n_cols
    tbl = Table(rows, colWidths=[col_w] * n_cols)
    style: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), _C_KPI_FILL),
        ("BACKGROUND", (0, -1), (-1, -1), _C_KPI_FILL),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, _C_GRID),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
    ]
    tbl.setStyle(TableStyle(style))
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# outcome legend (under the existing Conf × Outcome matrix)
# ──────────────────────────────────────────────────────────────────────────


def _outcome_legend(payload: RenderPayload) -> Table:
    legend = [
        ("conf", "high / medium / low (from the estimator's score + band width); '' → unknown"),
        ("written", "decade written to ``BIRT`` / ``ABT`` in the anonymized GEDCOM"),
        ("below", "estimate produced but below ``--min-confidence``; not written"),
        ("no_anchor", "no usable anchor (no relatives, no events, no prior)"),
        ("coarse", "only a coarse cohort anchor (no direct relationship)"),
        ("best_guess", "live-year fallback (CENS AGE, DEAT inversion, lifespan prior)"),
    ]
    rows = [[a, b] for a, b in legend]
    widths = [0.18, 0.82]
    col_w = [w * (PAGE_W - 2 * MARGIN) for w in widths]
    tbl = Table(rows, colWidths=col_w)
    style: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]
    tbl.setStyle(TableStyle(style))
    return tbl


# ──────────────────────────────────────────────────────────────────────────
# footer
# ──────────────────────────────────────────────────────────────────────────


def _footer(payload: RenderPayload) -> Paragraph:
    sha = payload.source_sha256 or "- (no hash supplied)"
    text = (
        f"gedwerk v{__version__}  |  source sha256: {sha}  |  "
        f"generated {payload.generated_utc}  |  {payload.title}"
    )
    return Paragraph(text, _FOOTER_STYLE)


_BODY = None  # set in render() to avoid a circular import of styles


def _body_style() -> object:
    from reportlab.lib.styles import getSampleStyleSheet

    return getSampleStyleSheet()["BodyText"]


def _footer_style() -> object:
    from reportlab.lib.styles import ParagraphStyle

    return ParagraphStyle(
        "viz_footer", fontSize=7, leading=9, textColor=colors.HexColor("#475569"), alignment=1
    )


_BODY = _body_style()
_FOOTER_STYLE = _footer_style()

# ──────────────────────────────────────────────────────────────────────────
# entry point
# ──────────────────────────────────────────────────────────────────────────


def render(payload: RenderPayload, out_path: str | os.PathLike[str]) -> None:
    """Render *payload* to a 2-page A4 PDF at *out_path*.

    ``out_path`` may be a ``str`` or ``os.PathLike`` (``pathlib.Path``).
    """
    if _BODY is None:  # pragma: no cover - defensive
        _body_style()
    if _FOOTER_STYLE is None:  # pragma: no cover - defensive
        _footer_style()

    from reportlab.platypus import SimpleDocTemplate

    filename = out_path if isinstance(out_path, str) else os.fspath(out_path)
    doc = SimpleDocTemplate(
        filename,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=payload.title,
        author=f"gedwerk {__version__}",
        subject="gedwerk deep-insights report",
        creator=f"gedwerk {__version__}",
        keywords=f"source {payload.source_sha256}",
    )

    story: list[object] = [
        Spacer(1, 0.1 * cm),
        _kpi_banner(payload),
        Spacer(1, 0.2 * cm),
        _kpi_definitions(payload),
        Spacer(1, 0.2 * cm),
        Paragraph("Sex breakdown", _BODY),
        _caption("recorded ``SEX`` value on every ``INDI``; M + F + other = individuals"),
        Spacer(1, 0.05 * cm),
        _sex_bar(payload),
        Spacer(1, 0.25 * cm),
        Paragraph("Birth-year histogram", _BODY),
        _caption(
            "one bar per 10-year decade; dark = recorded ``BIRT``, "
            "light = estimator-filled (``--estimate-birth``), striped = private."
        ),
        Spacer(1, 0.05 * cm),
        _birth_histogram(payload),
        Spacer(1, 0.25 * cm),
        Paragraph("Age at death", _BODY),
        _caption("DEAT year − BIRT year, one bar per decade; private individuals excluded"),
        Spacer(1, 0.05 * cm),
        _age_at_death_histogram(payload),
        Spacer(1, 0.25 * cm),
        Paragraph("Parent-child gap", _BODY),
        _caption("BIRT(parent) − BIRT(child), one bar per 10-year bucket"),
        Spacer(1, 0.05 * cm),
        _gap_histogram(payload),
        Spacer(1, 0.3 * cm),
        PageBreak(),
    ]

    story.append(_methodik_block(payload))
    story.append(Spacer(1, 0.3 * cm))

    summary = _summary_block(payload)
    if summary:
        story.append(summary[0])
        for p in summary[1:]:
            story.append(p)
        story.append(Spacer(1, 0.5 * cm))

    story.extend(
        [
            Paragraph("Estimation-outcome matrix", _BODY),
            _caption("rows = confidence (high / medium / low); columns = outcome"),
            Spacer(1, 0.1 * cm),
            _outcome_matrix(payload),
            Spacer(1, 0.2 * cm),
            _outcome_legend(payload),
            Spacer(1, 0.4 * cm),
            Paragraph("Confidence x Prior-Column matrix", _BODY),
            _caption(
                "rows = confidence; columns = prior column each anchor was routed to "
                "(M / P / FS / Grand / Great).  M and PS are reserved and empty in v1."
            ),
            Spacer(1, 0.1 * cm),
            _confidence_column_matrix(payload),
            Spacer(1, 0.4 * cm),
            Paragraph("Prior-gate panel", _BODY),
            _prior_gate_panel(payload),
            Spacer(1, 0.4 * cm),
            Paragraph("Findings (analyze validate)", _BODY),
            _findings_table(payload),
            Spacer(1, 0.4 * cm),
            _footer(payload),
        ]
    )
    doc.build(story)
