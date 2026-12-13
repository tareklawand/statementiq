"""Research-report presentation. All financial figures are supplied by the engine."""
import io
import math
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any, Dict, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, LongTable, TableStyle, HRFlowable, PageBreak, CondPageBreak
from reportlab.graphics.shapes import Drawing, Line, String, PolyLine, Circle

INK = colors.HexColor("#20271F")
ACCENT = colors.HexColor("#557A17")
MUTED = colors.HexColor("#596255")
RULE = colors.HexColor("#D9DED3")
PAPER = colors.HexColor("#F3F5EF")
LOGO_PATH = Path(__file__).resolve().parent / "static" / "favicon-512.png"


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value):
    value = str(value if value is not None else "Unavailable")
    value = value.translate(str.maketrans({"−": "-", "–": "-", "—": "-", "\u202f": " ", "\u00a0": " "}))
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value), quote=True)


def _display(value, kind="number", currency=""):
    n = _number(value)
    if n is None:
        return "N/A"
    if kind == "percent":
        return f"{n:.1%}"
    if kind in {"multiple", "ratio"}:
        return f"{n:,.2f}x"
    if kind == "days":
        return f"{n:,.1f} days"
    prefix = f"{currency} " if currency else ""
    if kind == "money":
        return prefix + f"{n / 1e6:,.1f}"
    return prefix + f"{n:,.2f}"


def _basis_label(value):
    return str(value).replace("_", " ").capitalize() if value else "Unavailable"


def _timestamp(value):
    if not value:
        return "Unavailable"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    except (ValueError, TypeError):
        pass
    return str(value)


def _ratio_value(item):
    value = _number(item.get("value"))
    if value is None:
        return item.get("status") if item.get("status") in {"N/A", "N/M"} else "N/A"
    try:
        return (item.get("format") or "{:.2f}").format(value)
    except (ValueError, TypeError, KeyError, IndexError):
        return f"{value:,.2f}"


class _PageCountCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._page_states = []

    def showPage(self):
        self._page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._page_states)
        for state in self._page_states:
            self.__dict__.update(state)
            width, _ = self._pagesize
            self.setStrokeColor(RULE)
            self.setLineWidth(.5)
            self.line(42, 42, width - 42, 42)
            self.setFillColor(MUTED)
            self.setFont("Helvetica", 7.5)
            self.drawString(42, 29, "StatementIQ | Research screening. Not investment advice.")
            self.drawRightString(width - 42, 29, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def _chart(labels, series, unit, width, height=160):
    """Native vector drawing of existing chart values; gaps remain gaps."""
    values = [_number(v) for _, row, _ in series for v in row if _number(v) is not None]
    if not labels or not values:
        return None
    d = Drawing(width, height)
    left, right, bottom, top = 46, 12, (52 if width < 300 else 38), 24
    low, high = min(0, min(values)), max(0, max(values))
    span = high - low or 1
    x = lambda i: left + (i + .5) * (width - left - right) / len(labels)
    y = lambda v: bottom + (v - low) / span * (height - top - bottom)
    for i in range(5):
        value = low + span * i / 4
        d.add(Line(left, y(value), width - right, y(value), strokeColor=RULE, strokeWidth=.4))
        d.add(String(left - 8, y(value) - 3, f"{value:,.0f}", fontName="Helvetica", fontSize=7.5, textAnchor="end", fillColor=MUTED))
    for i, label in enumerate(labels):
        d.add(String(x(i), bottom - 13, str(label), fontName="Helvetica", fontSize=8, textAnchor="middle", fillColor=MUTED))
    legend_x = left
    legend_y = 22 if width < 300 else 9
    for name, row, color in series:
        points = []
        for i, value in enumerate(row[:len(labels)]):
            n = _number(value)
            if n is None:
                if len(points) >= 4:
                    d.add(PolyLine(points, strokeColor=color, strokeWidth=1.7))
                points = []
                continue
            points.extend([x(i), y(n)])
            d.add(Circle(x(i), y(n), 2.1, fillColor=color, strokeColor=color))
        if len(points) >= 4:
            d.add(PolyLine(points, strokeColor=color, strokeWidth=1.7))
        d.add(Line(legend_x, legend_y, legend_x + 13, legend_y, strokeColor=color, strokeWidth=2))
        d.add(String(legend_x + 18, legend_y - 3, name, fontName="Helvetica", fontSize=8, fillColor=INK))
        if width < 300:
            legend_y -= 14
        else:
            legend_x += max(145, len(name) * 4.3 + 34)
    d.add(String(left, height - 10, unit, fontName="Helvetica", fontSize=8, fillColor=MUTED))
    return d


# Labels describe existing fields. No financial metric is computed here.
ADVANCED = [
    ("roic", "Return on invested capital", "percent", "NOPAT / average invested capital"),
    ("effective_tax_rate", "Effective tax rate", "percent", "Tax provision / pretax income"),
    ("nopat", "NOPAT", "money", "Supplied after-tax operating result"),
    ("invested_capital", "Invested capital", "money", "Supplied invested-capital basis"),
    ("dupont_net_margin", "DuPont net margin", "percent", "Net income / revenue"),
    ("dupont_asset_turnover", "DuPont asset turnover", "multiple", "Revenue / average assets"),
    ("dupont_equity_multiplier", "DuPont equity multiplier", "multiple", "Average assets / average equity"),
    ("dupont_roe", "DuPont ROE", "percent", "Existing model's DuPont result"),
    ("dso", "Days sales outstanding", "days", "365 x average receivables / revenue"),
    ("dio", "Days inventory outstanding", "days", "365 x average inventory / cost of revenue"),
    ("dpo", "Days payable outstanding", "days", "365 x average payables / cost of revenue"),
    ("cash_conversion_cycle", "Cash conversion cycle", "days", "DSO + DIO - DPO"),
    ("accrual_ratio", "Accrual ratio", "percent", "(Net income - operating cash flow) / average assets"),
    ("operating_cash_flow_margin", "Operating cash-flow margin", "percent", "Operating cash flow / revenue"),
    ("capex_to_revenue", "Capital expenditure / revenue", "percent", "Absolute capital expenditure / revenue"),
    ("stock_comp_to_revenue", "Stock compensation / revenue", "percent", "Stock-based compensation / revenue"),
    ("stock_comp_to_fcf", "Stock compensation / FCF", "percent", "Stock-based compensation / free cash flow"),
    ("research_and_development_intensity", "R&D intensity", "percent", "Research and development / revenue"),
    ("price_to_sales", "Price / sales", "multiple", "Market capitalization / revenue"),
    ("price_to_book", "Price / book", "multiple", "Market capitalization / equity"),
    ("ev_to_sales", "EV / sales", "multiple", "Enterprise value / revenue"),
    ("earnings_yield", "Earnings yield", "percent", "Net income / market capitalization"),
    ("dividend_yield_cash_flow", "Cash dividend yield", "percent", "Cash dividends / market capitalization"),
    ("net_buyback_yield", "Net buyback yield", "percent", "Net buybacks / market capitalization"),
    ("shareholder_yield", "Shareholder yield", "percent", "Dividends and net buybacks / market capitalization"),
    ("revenue_per_share", "Revenue per diluted share", "price", "Revenue / diluted average shares"),
    ("free_cash_flow_per_share", "FCF per diluted share", "price", "Free cash flow / diluted average shares"),
    ("book_value_per_share", "Book value per share", "price", "Equity / common shares"),
    ("annual_eps_growth", "Annual diluted EPS growth", "percent", "Latest annual EPS / prior annual EPS - 1"),
    ("annual_fcf_growth", "Annual FCF growth", "percent", "Latest annual FCF / prior annual FCF - 1"),
    ("revenue_per_share_growth", "Revenue per-share growth", "percent", "Latest annual revenue per share / prior year - 1"),
]


def generate_pdf_report(company_name: str, symbol: str, metrics: Dict[str, Any],
                        ai_insights: Dict[str, Any], data_quality: Optional[Dict[str, Any]] = None,
                        report_context: Optional[Dict[str, Any]] = None, _layout_level=0) -> io.BytesIO:
    """Render supplied engine results, preserving existing five-argument callers."""
    buffer = io.BytesIO()
    body_usage = {}
    class FlowingReport(SimpleDocTemplate):
        def afterFlowable(self, flowable):
            super().afterFlowable(flowable)
            if self.page > 1 and isinstance(flowable, (Paragraph, Table, Drawing)):
                used = A4[1] - self.topMargin - self.frame._y
                body_usage[self.page] = max(body_usage.get(self.page, 0), used)

    doc = FlowingReport(buffer, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=77, bottomMargin=55,
        title=f"StatementIQ research report - {company_name} ({symbol})", author="StatementIQ")
    width = doc.width
    quality, context = data_quality or {}, report_context or {}
    ev, raw = metrics.get("ev_breakdown") or {}, metrics.get("raw_financials") or {}
    basis = quality.get("analysis_basis") or metrics.get("analysis_basis") or {}
    info, coverage = context.get("info") or {}, metrics.get("score_coverage") or {}
    calculation = quality.get("calculation_coverage") or metrics.get("calculation_coverage") or {}
    profile, filing = metrics.get("applicability_profile") or {}, quality.get("sec_filing") or {}
    validation = quality.get("sec_fact_validation") or {}
    currency = ev.get("statement_currency") or info.get("currency") or ""
    market_currency = ev.get("market_currency") or info.get("market_currency") or ""
    generated = datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC")
    styles = {
        "title": ParagraphStyle("Company", fontName="Helvetica-Bold", fontSize=max(15, 27 - max(0, len(company_name) - 24) // 14), leading=max(19, 32 - max(0, len(company_name) - 24) // 14), textColor=INK, spaceAfter=9),
        "score": ParagraphStyle("ScoreValue", fontName="Helvetica-Bold", fontSize=22, leading=28, textColor=INK, spaceAfter=5),
        "subtitle": ParagraphStyle("Subtitle", fontName="Helvetica", fontSize=12, leading=17, textColor=MUTED, spaceAfter=15),
        "heading": ParagraphStyle("Section", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=INK, spaceBefore=18, spaceAfter=9, keepWithNext=False),
        "subheading": ParagraphStyle("Subsection", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=INK, spaceBefore=11, spaceAfter=6, keepWithNext=False),
        "body": ParagraphStyle("Body", fontName="Helvetica", fontSize=9.5, leading=14, textColor=INK, spaceAfter=8),
        "small": ParagraphStyle("Small", fontName="Helvetica", fontSize=8, leading=11.5, textColor=MUTED, spaceAfter=7),
        "cell": ParagraphStyle("Cell", fontName="Helvetica", fontSize=8.5, leading=12, textColor=INK),
        "number": ParagraphStyle("Number", fontName="Helvetica", fontSize=9, leading=12.5, textColor=INK, alignment=TA_RIGHT),
        "header": ParagraphStyle("TableHeader", fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=INK),
        "eyebrow": ParagraphStyle("Eyebrow", fontName="Helvetica-Bold", fontSize=8.5, leading=12, textColor=ACCENT, spaceAfter=12),
    }
    story = []
    body_started = [False]
    def p(value, style="body"):
        return Paragraph(_text(value), styles[style])
    def rich(value, style="body"):
        return Paragraph(value, styles[style])
    def add(value, style="body"):
        if body_started[0] and style in {"heading", "subheading"}:
            story.append(CondPageBreak(185 if style == "heading" else 105))
        story.append(p(value, style))
    def heading(value):
        add(value, "heading")
    def table(headers, rows, widths, numeric=(), totals=()):
        pad = 6 - _layout_level if body_started[0] else 4
        cells = [[p(h, "header") for h in headers]]
        cells += [[v if isinstance(v, Paragraph) else p(v, "number" if i in numeric else "cell") for i, v in enumerate(row)] for row in rows]
        t = LongTable(cells, colWidths=widths, repeatRows=1, hAlign="LEFT", splitByRow=1)
        commands = [("BACKGROUND", (0, 0), (-1, 0), PAPER), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, 0), .6, RULE), ("LINEBELOW", (0, 1), (-1, -1), .25, RULE),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, 0), 8), ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
            ("TOPPADDING", (0, 1), (-1, -1), pad), ("BOTTOMPADDING", (0, 1), (-1, -1), pad),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFBF8")])]
        for row in totals:
            commands += [("BACKGROUND", (0, row + 1), (-1, row + 1), PAPER), ("LINEABOVE", (0, row + 1), (-1, row + 1), .5, RULE)]
        t.setStyle(TableStyle(commands))
        story.extend([t, Spacer(1, 6)])
    def score(value):
        n = _number(value)
        return f"{n:g} / 100" if n is not None else "N/A - withheld"

    # The cover is the only forced page break; the research body flows continuously.
    add("COMPANY RESEARCH REPORT", "eyebrow")
    story.append(Spacer(1, 12))
    add(company_name, "title")
    add(" | ".join(str(v) for v in [symbol, info.get("exchange"), info.get("sector"), info.get("industry")] if v), "subtitle")
    story.append(HRFlowable(width="100%", thickness=1.5, color=ACCENT, spaceAfter=16))
    cards = []
    for label, value, status in [("FINANCIAL HEALTH", metrics.get("health_score"), metrics.get("health_status")),
                                 ("SEPARATE VALUATION SCREEN", metrics.get("valuation_score"), metrics.get("valuation_status"))]:
        cards.append([rich(f"<font color='{ACCENT.hexval()}'><b>{label}</b></font>", "small"), p(score(value), "score"), p(status or "Insufficient Data", "cell")])
    box = Table([cards], colWidths=[width / 2] * 2, hAlign="LEFT")
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PAPER), ("BOX", (0, 0), (-1, -1), .6, RULE),
        ("LINEBEFORE", (1, 0), (1, 0), .6, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 14), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 14), ("RIGHTPADDING", (0, 0), (-1, -1), 14)]))
    story.extend([box, Spacer(1, 16)])
    add("Company snapshot", "subheading")
    table(["Selected financial facts", "Value"], [
        ("Share price", _display(ev.get("share_price"), "price", market_currency)),
        ("Market capitalization", _display(ev.get("market_cap"), "money", market_currency)),
        ("Revenue", _display(raw.get("revenue"), "money", currency)),
        ("Net income", _display(raw.get("net_income"), "money", currency)),
    ], [width * .62, width * .38], numeric=(1,))
    add("Monetary totals are in millions; share price is per share. The periods and quote dates below apply to the displayed figures.", "small")
    add("Reporting context", "subheading")
    table(["Evidence", "Period / timestamp"], [
        ("Income statement", f"{_basis_label(basis.get('income'))} through {basis.get('income_period_end') or 'Unavailable'}"),
        ("Balance sheet", f"{_basis_label(basis.get('balance_sheet'))} at {basis.get('balance_sheet_period_end') or 'Unavailable'}"),
        ("Cash flow", f"{_basis_label(basis.get('cash_flow'))} through {basis.get('cash_flow_period_end') or 'Unavailable'}"),
        ("Market observation", _timestamp(ev.get("market_data_as_of") or quality.get("market_data_as_of"))),
        ("Report generated", generated),
    ], [150, width - 150])
    add("Inside this report", "subheading")
    add("Executive assessment / financial condition / statements and trends / diagnostics / valuation / industry context / sources and methodology.")
    add("Financial condition and investment attractiveness are different questions. These screens are not an audit, credit opinion or investment recommendation.", "small")
    story.append(PageBreak())
    body_started[0] = True

    heading("Executive assessment")
    add(ai_insights.get("executive_summary") or "No executive assessment was supplied for this report.")
    if ai_insights.get("score_explanation"):
        add(ai_insights["score_explanation"])
    for title, key in [("Financial strengths", "top_strengths"), ("Risks and review priorities", "top_weaknesses")]:
        if ai_insights.get(key):
            add(title, "subheading")
            for value in ai_insights[key]:
                story.append(rich(f"<font color='{ACCENT.hexval()}'>-</font> {_text(value)}"))
    heading("Financial health and model coverage")
    if profile:
        add(f"Applicable company model: {profile.get('label') or 'Unavailable'}. {profile.get('rationale') or ''}")
    hold = quality.get("integrity_hold_reason") or coverage.get("withheld_reason")
    if hold:
        story.append(rich(f"<b>Score hold:</b> {_text(hold)}"))
    if coverage:
        add(f"Available model inputs: {coverage.get('applicable_ratio_count', 0)} of {coverage.get('model_ratio_count', 0)}. Weighted evidence coverage: {_display(coverage.get('coverage_percent'), 'percent')}. Coverage classification: {coverage.get('coverage_label') or 'Unavailable'}.")
        bounds = coverage.get("score_range") or {}
        if _number(bounds.get("low")) is not None and _number(bounds.get("high")) is not None:
            add(f"Disclosed evidence range: {bounds['low']} to {bounds['high']} / 100. Supplied by the existing model, not recomputed by this report.", "small")
    components = metrics.get("financial_health_components") or {}
    if components:
        table(["Health component", "Score", "Coverage", "Inputs"], [
            (v.get("label") or k.replace("_", " ").title(), score(v.get("score")), _display(v.get("coverage"), "percent"), v.get("available_metric_count", "N/A"))
            for k, v in components.items()], [width - 218, 82, 76, 60], numeric=(1, 2, 3))
    add("A general-company headline score requires at least 80% weighted evidence and inputs in all five components. Specialist restrictions and utility thresholds remain those of the existing model. Valuation does not contribute to financial health.", "small")

    heading("Source financial facts")
    add(f"{currency or 'Reporting currency'} millions. These are the supplied calculation-basis inputs. TTM/annual flows and point-in-time balance-sheet dates may differ; refer to the cover.", "small")
    groups = [
        ("Income and operating performance", [("revenue", "Revenue"), ("cost_of_revenue", "Cost of revenue"), ("gross_profit", "Gross profit"), ("operating_income", "Operating income (EBIT)"), ("interest_expense", "Interest expense"), ("pretax_income", "Pretax income"), ("tax_provision", "Tax provision"), ("net_income", "Net income")]),
        ("Financial position", [("current_assets", "Current assets"), ("current_liabilities", "Current liabilities"), ("cash_and_short_term", "Cash and short-term investments"), ("receivables", "Receivables"), ("inventory", "Inventory"), ("accounts_payable", "Accounts payable"), ("total_assets", "Total assets"), ("total_debt", "Total debt obligations"), ("stockholder_equity", "Stockholders' equity")]),
        ("Cash flow and reinvestment", [("operating_cash_flow", "Operating cash flow"), ("capital_expenditure", "Capital expenditure (source sign)"), ("free_cash_flow", "Free cash flow"), ("depreciation_amortization", "Depreciation and amortization"), ("stock_based_compensation", "Stock-based compensation"), ("cash_dividends_paid", "Cash dividends paid"), ("stock_repurchase", "Share repurchases"), ("research_and_development", "Research and development")]),
    ]
    for title, definitions in groups:
        add(title, "subheading")
        table(["Financial fact", f"{currency or 'Currency'} millions"], [(label, _display(raw.get(key), "money")) for key, label in definitions], [width - 145, 145], numeric=(1,))

    charts = context.get("charts") or {}
    perf, cash = charts.get("financial_performance") or {}, charts.get("cash_vs_debt") or {}
    if perf.get("years") or cash.get("years"):
        heading("Historical financial performance")
        other = colors.HexColor("#315F9F")
        revenue_chart = _chart(perf.get("years") or [], [("Revenue", perf.get("revenue") or [], ACCENT), ("Net income", perf.get("net_income") or [], other)], f"{currency or 'Reporting currency'} billions", width, height=145)
        if revenue_chart:
            add("Revenue and net income", "subheading")
            story.append(revenue_chart)
        half = width / 2 - 12
        margins_chart = _chart(perf.get("years") or [], [("Gross margin", perf.get("gross_margin") or [], ACCENT), ("Net margin", perf.get("net_margin") or [], other)], "Percent", half, height=145)
        debt_chart = _chart(cash.get("years") or [], [("Cash / ST investments", cash.get("cash") or [], ACCENT), ("Debt obligations", cash.get("debt") or [], other)], f"{currency or 'Reporting currency'} billions", half, height=145)
        if margins_chart or debt_chart:
            pair = LongTable([[p("Gross and net margins", "header"), p("Cash and debt obligations", "header")], [margins_chart or p("Series unavailable", "small"), debt_chart or p("Series unavailable", "small")]], colWidths=[width / 2] * 2, repeatRows=1)
            pair.setStyle(TableStyle([("VALIGN", (0,0), (-1,-1), "TOP"), ("LEFTPADDING", (0,0), (-1,-1), 6), ("RIGHTPADDING", (0,0), (-1,-1), 6), ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 4)]))
            story.append(pair)
        add("Source: existing historical chart series. Missing observations are not plotted; financial values are not interpolated.", "small")

    annual = (context.get("statement_analysis") or {}).get("annual") or {}
    if annual:
        heading("Multi-period financial statements")
        add("Selected reported statement lines, latest periods first; monetary amounts in millions. Existing statement-analysis values are reproduced without recalculation.", "small")
        for key, title in [("income_statement", "Income statement"), ("balance_sheet", "Balance sheet"), ("cash_flow", "Cash flow statement")]:
            statement = annual.get(key) or {}
            periods, rows = statement.get("periods") or [], statement.get("rows") or []
            if not periods or not rows:
                continue
            order = sorted(range(len(periods)), key=lambda i: str(periods[i]), reverse=True)[:4]
            widths = [width * .34] + [width * .66 / len(order)] * len(order)
            def row_values(row, field, kind):
                values = row.get(field) or []
                return [row.get("metric") or row.get("source_row") or "Unavailable", *[_display(values[i] if i < len(values) else None, kind) for i in order]]
            add(title, "subheading")
            table(["Statement line", *[str(periods[i]) for i in order]], [row_values(r, "values", "money") for r in rows], widths, numeric=tuple(range(1, len(order) + 1)))
            common = [row_values(r, "common_size", "percent") for r in rows if r.get("common_size")]
            if key != "cash_flow" and common:
                add("Common-size - " + ("revenue basis" if key == "income_statement" else "total-assets basis"), "subheading")
                table(["Statement line", *[str(periods[i]) for i in order]], common, widths, numeric=tuple(range(1, len(order) + 1)))

    evaluations = metrics.get("ratio_evaluations") or {}
    for model, title, note in [
        ("financial_health", "Financial-health diagnostics", "Only these applicable inputs contribute to financial health. Weights and points are supplied by the current model."),
        ("valuation", "Separate valuation diagnostics", "These measures feed valuation only. A financially healthy company need not be undervalued."),
        ("context", "Contextual financial diagnostics", "Context-only and specialist-inapplicable measures do not contribute to a headline screen."),
    ]:
        selected = [(k, v) for k, v in evaluations.items() if v.get("score_model", "context") == model]
        if not selected:
            continue
        heading(title)
        add(note, "small")
        for category in dict.fromkeys(v.get("category") or "Other" for _, v in selected):
            add(category, "subheading")
            rows = []
            for key, item in selected:
                if (item.get("category") or "Other") != category:
                    continue
                label = "<b>" + _text(item.get("name") or key) + "</b>"
                if item.get("formula"):
                    label += f"<br/><font size='8' color='{MUTED.hexval()}'>{_text(item['formula'])}</font>"
                status = item.get("status_label") or item.get("status") or "N/A"
                color = {"Healthy": "#247947", "Favorable": "#247947", "Caution": "#926411", "Mixed": "#926411", "Warning": "#A83F38", "Stretched": "#A83F38"}.get(item.get("status"), MUTED.hexval())
                weight = "-"
                if model != "context":
                    weight = rich(f"{_text(_display(item.get('weight'), 'percent'))}<br/><font size='7.5' color='{MUTED.hexval()}'>{_text(_display(item.get('w_pts')))} pts</font>", "number")
                rows.append([rich(label, "cell"), _ratio_value(item), rich(f"<font color='{color}'>{_text(status)}</font>", "cell"), weight, item.get("target") or item.get("applicability_reason") or "No threshold supplied"])
            table(["Metric / formula", "Result", "Screen", "Weight", "Existing model range"], rows, [width * .29, width * .115, width * .14, width * .12, width * .335], numeric=(1, 3))
        add("Ranges are model thresholds, not observed industry medians. Points are Healthy 1.0 / Caution 0.6 / Warning 0.2 where applicable; The points below each weight are its supplied weighted contribution; no score is recomputed.", "small")

    heading("Market valuation and enterprise-value bridge")
    add(f"Market values: {market_currency or 'currency unavailable'} millions. Statement inputs: {currency or 'currency unavailable'} millions. Quote observation: {ev.get('market_data_as_of') or 'Unavailable'}.", "small")
    table(["Enterprise-value bridge", "Amount / result"], [
        ("Market capitalization", _display(ev.get("market_cap"), "money", market_currency)),
        ("Add: total debt obligations", _display(ev.get("total_debt"), "money", currency)),
        ("Less: cash and short-term investments", _display(ev.get("cash_and_short_term"), "money", currency)),
        ("Enterprise value - supplied standardized result", _display(ev.get("enterprise_value_std"), "money", market_currency)),
        ("Operating income (EBIT)", _display(ev.get("operating_income"), "money", currency)),
        ("Depreciation and amortization", _display(ev.get("depreciation_amortization"), "money", currency)),
        ("EBITDA - supplied result", _display(ev.get("ebitda"), "money", currency)),
        ("EV / EBITDA", _display(ev.get("ev_ebitda_std"), "multiple")),
    ], [width - 170, 170], numeric=(1,), totals=(3, 6, 7))
    add(f"EBITDA method: {ev.get('ebitda_method') or 'Unavailable'}. Market-cap method: {ev.get('market_cap_method') or 'Unavailable'}. Incompatible currencies and missing inputs can withhold results; this report never fills the gaps.", "small")
    advanced = metrics.get("advanced_metrics") or {}
    if advanced:
        heading("Advanced diagnostics and supporting context")
        add("Money amounts are in millions; per-share values are in currency units. Results come from the existing calculation engine. Score roles appear in the diagnostics above.", "small")
        table(["Supporting metric", "Result", "Basis / formula"], [(label, _display(advanced.get(key), kind), formula) for key, label, kind, formula in ADVANCED], [width * .36, width * .19, width * .45], numeric=(1,))
    supplemental = metrics.get("supplemental_metrics") or {}
    definitions = [("working_capital", "Working capital", "money"), ("free_cash_flow", "Free cash flow", "money"), ("net_debt", "Net debt", "money"), ("cash_conversion", "Cash conversion", "multiple"), ("free_cash_flow_margin", "Free cash-flow margin", "percent"), ("free_cash_flow_yield", "Free cash-flow yield", "percent"), ("annual_revenue_growth", "Annual revenue growth", "percent"), ("annual_net_income_growth", "Annual net-income growth", "percent"), ("revenue_cagr", "Revenue CAGR", "percent"), ("diluted_share_change", "Diluted-share change", "percent")]
    supporting = [(name, _display(supplemental.get(key), kind)) for key, name, kind in definitions if key in supplemental]
    if supporting:
        add("Cash generation, growth and capital allocation", "subheading")
        table(["Measure", "Supplied result"], supporting, [width - 145, 145], numeric=(1,))
    sector = context.get("sector_analysis") or {}
    if sector:
        heading("Industry-specific context")
        add(sector.get("label") or "Company model", "subheading")
        if sector.get("coverage_note"):
            add(sector["coverage_note"])
        if sector.get("metrics"):
            table(["Sector measure", "Result", "Source / limitation"], [(v.get("name") or v.get("key"), _display(v.get("value"), v.get("value_type") or "number"), v.get("formula") or v.get("reason") or v.get("source") or "Unavailable") for v in sector["metrics"]], [width * .34, width * .19, width * .47], numeric=(1,))
        for value in sector.get("required_not_standardized") or []:
            add("Review required: " + (str(value.get("name") or value.get("note") or value) if isinstance(value, dict) else str(value)), "small")

    heading("Data sources, checks and limitations")
    table(["Source / check", "Report context"], [
        ("Statement provider", quality.get("statement_provider") or ev.get("statement_data_provider") or "Unavailable"),
        ("Market provider", quality.get("market_provider") or ev.get("market_data_provider") or "Unavailable"),
        ("Source retrieval", _timestamp(quality.get("fetched_at"))),
        ("Filing recency status", filing.get("status") or "Unavailable"),
        ("Periodic filing", f"{filing.get('form') or 'Unavailable'} | filed {filing.get('filed_date') or 'Unavailable'} | period {filing.get('report_period') or 'Unavailable'}"),
        ("SEC issuer identifier", filing.get("cik") or "Unavailable"),
        ("SEC fact comparison", validation.get("status") or "Unavailable"),
        ("Core calculation coverage", f"{calculation.get('available_core_input_count', 'N/A')} / {calculation.get('core_input_count', 'N/A')} inputs"),
    ], [150, width - 150])
    if validation.get("status") == "matched":
        add(f"SEC numeric cross-check: {validation.get('matched', 0)} of {validation.get('checked', 0)} comparable latest-quarter core facts matched within tolerance. This does not validate every historical or standardized line.")
    elif validation.get("status") == "direct_import":
        add("Direct SEC import uses supported consolidated US-GAAP Company Facts, with source tags and arithmetic retained by the analysis. Borrowings exclude leases. Custom-tag-only or incomplete rows can remain unavailable. This is not an independent audit.")
    elif validation.get("status") == "mismatch":
        names = ", ".join(str(v.get("metric") or "Unknown metric") for v in validation.get("mismatches") or [])
        add(f"SEC numeric cross-check warning: comparable facts did not match for {names or 'one or more core metrics'}. Read the filing before relying on the result.")
    if quality.get("verification_scope"):
        add(quality["verification_scope"])
    for warning in quality.get("warnings") or []:
        add("Source warning: " + str(warning))
    if calculation.get("missing_core_inputs"):
        add("Missing calculation inputs: " + ", ".join(str(v).replace("_", " ") for v in calculation["missing_core_inputs"]))
    url = filing.get("filing_url")
    if isinstance(url, str) and re.match(r"^https://(?:www\.)?sec\.gov/", url):
        story.append(rich(f"<link href='{_text(url)}' color='{ACCENT.hexval()}'>Open the original SEC filing</link>"))
    method = context.get("methodology") or {}
    for label, value in [("Methodology version", method.get("version")), ("Methodology checksum", method.get("code_sha256")), ("Analysis input checksum", context.get("input_sha256"))]:
        if value:
            add(label + ": " + str(value), "small")
    add("Interpretation and use", "subheading")
    add("N/A is unavailable or inapplicable; N/M is not economically meaningful. Neither is zero. Missing values, quotes and unsupported sector evidence are not invented or estimated by this report.")
    add("Health measures financial condition. Valuation is a separate screen. Neither is a buy/sell recommendation, credit rating, financial audit or substitute for reviewing complete filings and industry context. Quotes may be delayed; observe the timestamps.")
    add("Personal DCF assumptions and private research notes have separate downloads. Forecasts never replace reported actuals in this research report.", "small")

    def page_header(c, document):
        c.saveState()
        height = A4[1]
        if LOGO_PATH.is_file():
            c.drawImage(str(LOGO_PATH), 42, height - 54, width=25, height=25, mask="auto")
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(75, height - 40, "StatementIQ")
        c.setFont("Helvetica", 7.5)
        c.setFillColor(MUTED)
        c.drawString(75, height - 52, "FUNDAMENTALS & VALUATION")
        c.setFont("Helvetica", 8)
        c.drawRightString(A4[0] - 42, height - 39, str(symbol) + " | COMPANY RESEARCH")
        c.setStrokeColor(RULE)
        c.setLineWidth(.6)
        c.line(42, height - 64, A4[0] - 42, height - 64)
        c.restoreState()

    doc.build(story, onFirstPage=page_header, onLaterPages=page_header, canvasmaker=_PageCountCanvas)
    # A company's content length can leave only a closing note on the last page.
    # Tighten table padding, never the type size, with at most two extra passes.
    # The supplied figures, cover and content are identical on every pass.
    if len(body_usage) > 1 and body_usage[max(body_usage)] < 160 and _layout_level < 2:
        return generate_pdf_report(company_name, symbol, metrics, ai_insights,
                                   data_quality, report_context, _layout_level + 1)
    buffer.seek(0)
    return buffer
