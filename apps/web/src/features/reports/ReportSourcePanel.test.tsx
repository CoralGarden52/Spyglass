import { fireEvent, render, screen, within } from '@testing-library/react';
import { vi } from 'vitest';
import { ReportSourcePanel } from './ReportSourcePanel';
import type { ReportData } from './documentContent';

const report = {
  references: [
    {
      evidence_id: 'a',
      number: 1,
      title: 'Alpha official prices',
      url: 'https://alpha.com/pricing',
    },
    {
      evidence_id: 'b',
      number: 2,
      title: 'Alpha billing conditions',
      url: 'https://docs.alpha.com/billing',
    },
    {
      evidence_id: 'c',
      number: 3,
      title: 'Independent comparison',
      url: 'https://review.org/alpha',
    },
  ],
  search_sources: [
    {
      evidence_id: 'a',
      domain: 'alpha.com',
      result: { authority: 4, rerank_score: 2.5, url: 'https://alpha.com/pricing' },
    },
    {
      evidence_id: 'b',
      domain: 'alpha.com',
      result: { authority: 3, rerank_score: 2.1, url: 'https://docs.alpha.com/billing' },
    },
  ],
} as unknown as ReportData;

test('a domain selects its cited evidence and opens the persisted evidence record', () => {
  const open = vi.fn();
  render(<ReportSourcePanel report={report} onEvidence={open} />);
  const domain = screen.getByRole('button', { name: '筛选域名 alpha.com，2 条引用' });
  fireEvent.click(domain);
  expect(domain).toHaveAttribute('aria-pressed', 'true');
  const citations = screen.getByRole('region', { name: '报告引用' });
  expect(within(citations).getAllByRole('article')).toHaveLength(2);
  expect(within(citations).queryByText(/Independent comparison/)).not.toBeInTheDocument();
  fireEvent.click(within(citations).getByRole('button', { name: '[1] Alpha official prices' }));
  expect(open).toHaveBeenCalledWith('a');
  expect(within(citations).getAllByRole('link')[0]).toHaveAttribute('rel', 'noopener noreferrer');
  fireEvent.click(domain);
  expect(within(citations).getAllByRole('article')).toHaveLength(3);
});

test('search narrows report citations without inventing a confidence value', () => {
  render(<ReportSourcePanel report={report} onEvidence={vi.fn()} />);
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索报告引用' }), {
    target: { value: 'review.org' },
  });
  const citations = screen.getByRole('region', { name: '报告引用' });
  expect(within(citations).getAllByRole('article')).toHaveLength(1);
  expect(
    within(citations).getByRole('button', { name: '[3] Independent comparison' }),
  ).toBeVisible();
  expect(within(citations).queryByText(/相关性/)).not.toBeInTheDocument();
});
