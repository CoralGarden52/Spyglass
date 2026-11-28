import type { components } from '../types/api.generated';
import { request } from './client';

export type ResearchBrief = components['schemas']['ResearchBrief'];
export type IntakeResponse = components['schemas']['IntakeResponse'];
export type IntakeRequest = components['schemas']['IntakeRequest'];

export const prepareResearchIntake = (input: IntakeRequest, key: string) =>
  request<IntakeResponse>('/research/intake', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
    signal: AbortSignal.timeout(75_000),
  });
