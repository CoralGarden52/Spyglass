import { render, screen } from '@testing-library/react';
import { describe, expect, test } from 'vitest';
import type { CompetitorRead } from '../../services/workspace';
import { CompetitorInsights } from './CompetitorInsights';

function fixture(name: string): CompetitorRead {
  return {
    name,
    sections: [
      { skill_id: 'swot_analysis', claims: [{ statement: 'Other product global claim' }] },
    ],
    overview: {
      sources: [
        {
          id: `${name}-source`,
          title: `${name} source`,
          url: `https://example.com/${name}`,
          excerpt: 'Synthetic source',
        },
        {
          id: 'unrelated',
          title: 'Unrelated source',
          url: 'https://example.com/other',
          excerpt: 'Other',
        },
      ],
      insights_status: 'completed',
      insights_searched_at: '2026-11-29T00:00:00Z',
      insights: {
        competitor_name: name,
        strengths: [{ statement: `${name} strength`, evidence_ids: [`${name}-source`] }],
        risks: [{ statement: `${name} risk`, evidence_ids: [`${name}-source`] }],
        gaps: [],
      },
    },
  } as unknown as CompetitorRead;
}

describe('competitor-specific strengths and risks', () => {
  test('switching products changes both groups and never uses global report claims', () => {
    const { rerender } = render(<CompetitorInsights item={fixture('Alpha')} />);
    expect(screen.getByRole('region', { name: 'Alpha的优势与风险' })).toHaveTextContent(
      'Alpha risk',
    );
    expect(screen.queryByText('Other product global claim')).not.toBeInTheDocument();
    rerender(<CompetitorInsights item={fixture('Beta')} />);
    expect(screen.getByRole('region', { name: 'Beta的优势与风险' })).toHaveTextContent(
      'Beta strength',
    );
    expect(screen.queryByText('Alpha risk')).not.toBeInTheDocument();
  });

  test('shows findings without source links or a source disclosure', () => {
    render(<CompetitorInsights item={fixture('Alpha')} />);
    expect(screen.getByText('Alpha strength')).toBeInTheDocument();
    expect(screen.getByText('Alpha risk')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByText(/查看来源/)).not.toBeInTheDocument();
    expect(screen.queryByText('Alpha source')).not.toBeInTheDocument();
    expect(screen.queryByText('Unrelated source')).not.toBeInTheDocument();
  });

  test('hides missing categories and evidence gap descriptions', () => {
    const item = fixture('Alpha');
    item.overview.insights!.risks = [];
    item.overview.insights!.gaps = ['缺少该产品可核实的部署风险资料'];
    render(<CompetitorInsights item={item} />);
    const block = screen.getByRole('region', { name: 'Alpha的优势与风险' });
    expect(screen.getByText('Alpha strength')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '风险' })).not.toBeInTheDocument();
    expect(screen.queryByText('未检索到足够资料')).not.toBeInTheDocument();
    expect(block).not.toHaveTextContent('缺少该产品可核实的部署风险资料');
    expect(block).not.toHaveTextContent('Other product global claim');
  });

  test('hides an empty analysis instead of showing gap-only content', () => {
    const item = fixture('Alpha');
    item.overview.insights!.strengths = [];
    item.overview.insights!.risks = [];
    item.overview.insights!.gaps = ['未检索到可核实的资料'];
    render(<CompetitorInsights item={item} />);
    expect(screen.queryByRole('region', { name: 'Alpha的优势与风险' })).not.toBeInTheDocument();
  });

  test('legacy or mismatched analyses do not masquerade as this product', () => {
    const item = fixture('Alpha');
    item.overview.insights!.competitor_name = 'Beta';
    const { rerender } = render(<CompetitorInsights item={item} />);
    expect(screen.queryByText('Alpha strength')).not.toBeInTheDocument();
    item.overview.insights = null;
    item.overview.insights_status = 'running';
    rerender(<CompetitorInsights item={item} />);
    expect(screen.getByText('正在补全Alpha的优势与风险…')).toBeInTheDocument();
    item.overview.insights_status = 'failed';
    rerender(<CompetitorInsights item={item} />);
    expect(screen.getByText('优势与风险补全未完成。')).toBeInTheDocument();
  });
});
