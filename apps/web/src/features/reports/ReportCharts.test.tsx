import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, test } from 'vitest';
import { ReportCharts } from './ReportCharts';
import { assessmentData, emptyChart, pricingData, sentimentData } from './reportChartData';
import type { ReportData } from './documentContent';

function fixture(): ReportData {
  return {
    content: {
      sections: [],
      sentiment_summary: {},
      competitive_assessment: null,
    },
  } as unknown as ReportData;
}

function scoredReport() {
  const report = fixture();
  const dimensions = ['产品能力', '易用性', '服务'];
  report.content.competitive_assessment = {
    dimensions,
    weights: { 产品能力: 0.5, 易用性: 0.3, 服务: 0.2 },
    methodology: '相同来源口径',
    scores: Object.fromEntries(
      dimensions.map((dimension) => [
        dimension,
        {
          Alpha: { score: 4, evidence_ids: ['source-a'], explanation: '来源支持' },
          Beta: { score: 2, evidence_ids: ['source-b'], explanation: '来源支持' },
        },
      ]),
    ),
  };
  return report;
}

describe('structured report charts', () => {
  test('empty report has four clear placeholders and no fabricated marks', () => {
    const { container } = render(<ReportCharts report={fixture()} />);
    expect(screen.getAllByText(emptyChart, { exact: false })).toHaveLength(4);
    expect(container.querySelector('svg')).toBeNull();
    expect(screen.getByText(/缺少两个共同评分维度/)).toBeInTheDocument();
  });

  test('renders overlaid evidence-based radar and scatter, with keyboard-readable weights', () => {
    const { container } = render(<ReportCharts report={scoredReport()} />);
    expect(screen.getByRole('img', { name: /雷达图/ })).toBeInTheDocument();
    expect(screen.getByText(/模型分析评分 0–5，依据检索内容评定/)).toBeInTheDocument();
    expect(container.querySelectorAll('[data-chart-series]')).toHaveLength(2);
    expect(container.querySelectorAll('[data-chart-point]')).toHaveLength(2);
    fireEvent.click(screen.getByText('查看评分与权重'));
    expect(screen.getByRole('table')).toHaveTextContent('50.0%');
    expect(screen.getByRole('table')).toHaveTextContent('Alpha');
  });

  test('missing or unsupported scores never become zero or complete polygons', () => {
    const report = scoredReport();
    report.content.competitive_assessment!.scores.服务.Alpha.score = null;
    report.content.competitive_assessment!.scores.产品能力.Beta.evidence_ids = [];
    const { container } = render(<ReportCharts report={report} />);
    expect(container.querySelectorAll('[data-chart-series]')).toHaveLength(0);
    expect(assessmentData(report)!.series[0].values).toEqual([4, 4, null]);
    expect(screen.getByRole('table')).toHaveTextContent('未披露');
  });

  test('uses numeric Decimal prices, separates currency and units and never parses prose', () => {
    const report = fixture();
    report.content.sections = [
      {
        skill_id: 'pricing_analysis',
        pricing_comparison: [
          { competitor_name: 'Alpha', paid_entry: 'USD 20 / month' },
          { competitor_name: 'Beta', paid_entry: '联系销售，支持 500 用户' },
        ],
        analysis: {
          plans: [
            {
              competitor_name: 'Alpha',
              amount: '20.00',
              currency: 'USD',
              billing_unit: 'user/month',
              evidence_ids: ['a'],
            },
            {
              competitor_name: 'Alpha',
              amount: '99',
              currency: 'USD',
              billing_unit: 'user/month',
              evidence_ids: ['a'],
            },
            {
              competitor_name: 'Alpha',
              amount: 180,
              currency: 'USD',
              billing_unit: 'user/year',
              evidence_ids: ['a'],
            },
            {
              competitor_name: 'Alpha',
              amount: 150,
              currency: 'CNY',
              billing_unit: 'user/month',
              evidence_ids: ['a'],
            },
            {
              competitor_name: 'Beta',
              amount: null,
              currency: 'USD',
              billing_unit: 'user/month',
              evidence_ids: ['b'],
            },
          ],
        },
      },
    ] as unknown as ReportData['content']['sections'];
    const data = pricingData(report);
    expect(data.groups).toHaveLength(3);
    expect(data.groups[0].bars.map((bar) => bar.value)).toEqual([20, null]);
    render(<ReportCharts report={report} />);
    expect(screen.getAllByText(/Beta：未披露可比数值/)).toHaveLength(1);
    expect(screen.getAllByRole('img', { name: /定价对比/ })).toHaveLength(3);
  });

  test('falls back to four-category bars with mixed counted once, never a fictional time series', () => {
    const report = fixture();
    report.content.sentiment_summary = {
      sample_count: 5,
      overall: {
        positive: { count: 2 },
        negative: { count: 1 },
        neutral: { count: 1 },
        mixed: { count: 1 },
      },
    };
    render(<ReportCharts report={report} />);
    const chart = screen.getByRole('img', { name: '用户评价四分类分布' });
    expect(chart.querySelectorAll('[data-chart-bar]')).toHaveLength(4);
    expect(within(chart).getByText('混合')).toBeInTheDocument();
    expect(screen.getByText(/未提供可比时间序列/)).toBeInTheDocument();
    report.content.sentiment_summary.sample_count = 6;
    expect(sentimentData(report)).toEqual([]);
    report.content.sentiment_summary.unclassified_count = 1;
    expect(sentimentData(report).map((bar) => [bar.label, bar.value])).toEqual([
      ['正面', 2],
      ['负面', 1],
      ['中性', 1],
      ['混合', 1],
      ['未分类', 1],
    ]);
  });

  test('rejects non-finite and unsourced values and escapes untrusted labels', () => {
    const report = scoredReport();
    const assessment = report.content.competitive_assessment!;
    assessment.scores.产品能力.Alpha.score = Infinity;
    assessment.dimensions[1] = '<script>alert(1)</script>';
    assessment.scores[assessment.dimensions[1]] = assessment.scores.易用性;
    assessment.weights[assessment.dimensions[1]] = 0.3;
    const { container, rerender } = render(<ReportCharts report={report} />);
    expect(container.querySelector('script')).toBeNull();
    expect(container.innerHTML).not.toContain('Infinity');
    expect(container.innerHTML).not.toContain('NaN');
    rerender(<ReportCharts report={fixture()} />);
    expect(container.querySelector('svg')).toBeNull();
  });
});
