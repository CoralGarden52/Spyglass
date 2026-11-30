import { render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import type { ReportData } from './documentContent';
import { PricingDetails } from './ReportSupplements';

describe('pricing details', () => {
  const gap = {
    competitor_name: 'Beta',
    statement: '未检索到 Beta 的套餐权益与计费周期。',
    evidence_status: 'insufficient_evidence',
    evidence_ids: [],
  };
  const plan = {
    competitor_name: 'Alpha',
    plan_name: 'Pro',
    statement: '按合同报价，至少采购十席位。',
    amount: null,
    evidence_status: 'partial',
    evidence_ids: [],
  };
  const report = (plans: Record<string, unknown>[]) =>
    ({
      references: [],
      content: {
        sections: [{ skill_id: 'pricing_analysis', pricing_comparison: [{}], analysis: { plans } }],
      },
    }) as unknown as ReportData;

  test('shows sourced plan conditions without adding internal retrieval gaps', () => {
    render(<PricingDetails report={report([gap, plan])} onEvidence={vi.fn()} />);
    expect(screen.getByText(plan.statement)).toBeInTheDocument();
    expect(screen.getByText('Alpha · Pro')).toBeInTheDocument();
    expect(screen.queryByText(gap.statement)).not.toBeInTheDocument();
  });

  test('does not create a plan-details section containing only retrieval gaps', () => {
    render(<PricingDetails report={report([gap])} onEvidence={vi.fn()} />);
    expect(screen.queryByText('完整套餐明细')).not.toBeInTheDocument();
  });
});
