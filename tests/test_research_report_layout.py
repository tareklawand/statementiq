import copy
import io
import math
from pathlib import Path

import pytest
from reportlab.platypus import SimpleDocTemplate, Paragraph, PageBreak, Table
import pdf_generator as report


@pytest.fixture
def data():
    return {
        'health_score': 72, 'health_status': 'Moderate Financial Condition Screen',
        'valuation_score': 40, 'valuation_status': 'Higher-Multiple Screen',
        'score_coverage': {'applicable_ratio_count': 18, 'model_ratio_count': 22,
                           'coverage_percent': .86, 'coverage_label': 'Moderate'},
        'raw_financials': {'revenue': 1234567890, 'net_income': 0, 'total_assets': 2100000000},
        'ev_breakdown': {'share_price': 0, 'market_currency': 'USD', 'statement_currency': 'USD'},
        'ratio_evaluations': {
            'current_ratio': {'name': 'Current ratio', 'category': 'Liquidity', 'value': 1.2,
                              'format': '{:.2f}', 'target': 'Healthy >= 1.5 | Caution >= 1.0',
                              'status': 'Caution', 'score_model': 'financial_health',
                              'weight': .05, 'pts': .6, 'w_pts': 3.0,
                              'formula': 'Current assets / current liabilities'},
            'pe_ratio': {'name': 'P/E', 'category': 'Valuation', 'value': None,
                         'status': 'N/M', 'score_model': 'valuation', 'weight': .25},
        },
        'advanced_metrics': {'roic': 0, 'accrual_ratio': -.012},
    }


def capture_document(monkeypatch):
    captured = {'paragraphs': [], 'breaks': 0, 'body_ends': {}}
    class CaptureDoc(SimpleDocTemplate):
        def build(self, flowables, *args, **kwargs):
            captured['breaks'] = sum(isinstance(f, PageBreak) for f in flowables)
            return super().build(flowables, *args, **kwargs)
        def afterFlowable(self, flow):
            if isinstance(flow, Paragraph):
                captured['paragraphs'].append(flow.getPlainText())
            elif isinstance(flow, Table):
                for row in flow._cellvalues:
                    for cell in row:
                        for p in (cell if isinstance(cell, (tuple, list)) else [cell]):
                            if isinstance(p, Paragraph):
                                captured['paragraphs'].append(p.getPlainText())
            if isinstance(flow, (Paragraph, Table)):
                page = self.canv.getPageNumber()
                captured['body_ends'][page] = min(captured['body_ends'].get(page, 10000), self.frame._y)
    monkeypatch.setattr(report, 'SimpleDocTemplate', CaptureDoc)
    return captured


def test_report_has_single_cover_break_and_does_not_mutate_inputs(monkeypatch, data):
    captured = capture_document(monkeypatch)
    narrative = {'executive_summary': 'R&D <Group> has revenue & a tax rate < 5%.',
                 'top_strengths': ['Cash > 0'], 'top_weaknesses': ['Review <debt>']}
    quality = {'warnings': ['Provider & SEC timing require review.']}
    original = copy.deepcopy((data, narrative, quality))
    result = report.generate_pdf_report('R&D <Group> Holdings', 'TEST', data, narrative, quality)
    assert result.getvalue().startswith(b'%PDF')
    assert (data, narrative, quality) == original
    assert captured['breaks'] == 1  # only the cover, never one break per section
    text = ' '.join(captured['paragraphs'])
    assert 'COMPANY RESEARCH REPORT' in text
    assert 'R&D <Group> Holdings' in text
    assert 'N/M' in text
    assert '0.0' in text
    assert 'Provider & SEC timing require review.' in text


def test_missing_inapplicable_zero_and_nonfinite_values_are_distinct(data):
    assert report._display(None) == 'N/A'
    assert report._display(float('nan')) == 'N/A'
    assert report._display(float('inf')) == 'N/A'
    assert report._display(0) == '0.00'
    assert report._display(0, 'money') == '0.0'
    assert report._ratio_value({'value': None, 'status': 'N/M'}) == 'N/M'
    assert report._ratio_value({'value': 0, 'format': '{:.1%}'}) == '0.0%'


def test_withheld_sector_score_does_not_become_zero(monkeypatch, data):
    captured = capture_document(monkeypatch)
    data['health_score'] = None
    data['health_status'] = 'Sector Model Required'
    data['score_coverage']['withheld_reason'] = 'Banking requires regulatory capital evidence.'
    report.generate_pdf_report('Bank fixture', 'BANK', data, {})
    text = ' '.join(captured['paragraphs'])
    assert 'N/A - withheld' in text
    assert 'Banking requires regulatory capital evidence.' in text
    assert '72 / 100' not in text


def test_long_company_and_narrative_can_paginate_without_layout_error(data):
    name = 'International Infrastructure and Industrial Holdings Corporation ' * 3
    narrative = {'executive_summary': ('A long source-aware assessment. ' * 180),
                 'top_strengths': ['Reported observation. ' * 80],
                 'top_weaknesses': ['Further review required. ' * 80]}
    assert len(report.generate_pdf_report(name, 'LONG', data, narrative).getvalue()) > 1000


def test_historical_and_industry_context_use_supplied_values(monkeypatch, data):
    captured = capture_document(monkeypatch)
    context = {'statement_analysis': {'annual': {'income_statement': {
        'periods': ['2025-12-31','2026-12-31'],
        'rows': [{'metric': 'Revenue', 'values': [100e6,120e6], 'common_size':[1,1]}]}}},
        'charts': {'financial_performance': {'years':['2025','2026'], 'revenue':[.1,.12],
                                            'net_income':[.02,None], 'gross_margin':[40,41], 'net_margin':[20,None]}},
        'sector_analysis': {'label':'Banking', 'metrics':[{'name':'CET1', 'value':None,
            'value_type':'percent','reason':'Not supplied'}], 'required_not_standardized':['Regulatory capital']}}
    before = copy.deepcopy(context)
    report.generate_pdf_report('Context fixture', 'CTX', data, {}, report_context=context)
    text = ' '.join(captured['paragraphs'])
    assert context == before
    assert '120.0' in text and '100.0' in text
    assert 'Common-size - revenue basis' in text
    assert 'CET1' in text and 'Regulatory capital' in text
    assert captured['paragraphs'].index('2026-12-31') < captured['paragraphs'].index('2025-12-31')


def test_uses_existing_website_logo():
    assert report.LOGO_PATH.name == 'favicon-512.png'
    assert report.LOGO_PATH.read_bytes().startswith(b'\x89PNG')


def test_sparse_final_page_compaction_is_bounded_and_preserves_type(monkeypatch, data):
    from types import SimpleNamespace
    from reportlab.platypus import LongTable

    passes = []
    before = copy.deepcopy(data)
    class SparseDocument:
        def __init__(self, buffer, **kwargs):
            self.width = report.A4[0] - kwargs['leftMargin'] - kwargs['rightMargin']
            self.topMargin = kwargs['topMargin']
        def afterFlowable(self, flowable):
            pass
        def build(self, flowables, **kwargs):
            table = next(f for f in reversed(flowables) if isinstance(f, LongTable))
            passes.append((table._cellStyles[1][0].topPadding,
                           table._cellvalues[1][0].style.fontSize))
            for page, used in [(2, 600), (3, 30)]:
                self.page = page
                self.frame = SimpleNamespace(_y=report.A4[1] - self.topMargin - used)
                self.afterFlowable(Paragraph('Closing text', report.ParagraphStyle('test')))

    monkeypatch.setattr(report, 'SimpleDocTemplate', SparseDocument)
    report.generate_pdf_report('Sparse-page fixture', 'TEST', data, {})
    assert passes == [(6, 8.5), (5, 8.5), (4, 8.5)]
    assert data == before
