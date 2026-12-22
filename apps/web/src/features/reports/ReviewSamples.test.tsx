import { fireEvent, render, screen, within } from '@testing-library/react';
import { vi } from 'vitest';
import { ReviewSamples } from './ReviewSamples';
import type { ReportData } from './documentContent';

const report = {
  content: {
    sentiment_summary: {
      samples: [
        {
          fingerprint: 'a',
          evidence_id: 'a',
          competitor_name: 'Alpha',
          quote: 'Alpha is fast but expensive.',
          source_platform: 'Reddit',
          source_url: 'https://reddit.com/r/tools/comments/alpha',
          published_at: null,
          overall_sentiment: 'mixed',
        },
        {
          fingerprint: 'b',
          evidence_id: 'b',
          competitor_name: 'Beta',
          quote: 'Beta 很好用',
          source_platform: '知乎',
          source_url: 'https://zhihu.com/question/beta',
          published_at: '2026-12-01T12:00:00Z',
          overall_sentiment: null,
        },
      ],
    },
  },
  references: [{ evidence_id: 'a', number: 2, url: 'https://reddit.com/r/tools/comments/alpha' }],
} as unknown as ReportData;

test('review cards keep literal voices, real platform and unknown dates', () => {
  const open = vi.fn();
  render(<ReviewSamples report={report} onEvidence={open} />);
  expect(screen.getByText('2 条去重样本')).toBeVisible();
  const first = screen.getAllByRole('article')[0];
  expect(within(first).getByText('Alpha is fast but expensive.')).toBeVisible();
  expect(within(first).getByText('混合')).toBeVisible();
  expect(within(first).getByText('评论日期未知')).toBeVisible();
  expect(within(first).getByRole('link')).toHaveAttribute(
    'href',
    'https://reddit.com/r/tools/comments/alpha',
  );
  fireEvent.click(within(first).getByRole('button', { name: '查看证据' }));
  expect(open).toHaveBeenCalledWith('a');
  fireEvent.change(screen.getByRole('combobox', { name: '筛选评价产品' }), {
    target: { value: 'Beta' },
  });
  expect(screen.getAllByRole('article')).toHaveLength(1);
  expect(screen.queryByText('Alpha is fast but expensive.')).not.toBeInTheDocument();
  expect(screen.getByText('未分类')).toBeVisible();
});

test('historical reports without stored quotes do not invent sample cards', () => {
  const { container } = render(
    <ReviewSamples
      report={{ content: { sentiment_summary: {} } } as ReportData}
      onEvidence={vi.fn()}
    />,
  );
  expect(container).toBeEmptyDOMElement();
});
