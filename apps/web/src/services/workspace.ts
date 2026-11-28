import type { components } from '../types/api.generated';
import { request } from './client';

export type Competitor = components['schemas']['CompetitorView'];
export type Trace = components['schemas']['TraceRead'];

export function centerQuery(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== '') params.set(key, String(value));
  }
  return params.toString();
}

export const listCompetitors = (q: string, offset: number, followed = '', category = '') =>
  request<components['schemas']['CompetitorList']>(
    `/competitors?${centerQuery({ q, offset, followed, category })}`,
  );
export const getCompetitor = (id: string) =>
  request<components['schemas']['CompetitorResponse']>(`/competitors/${encodeURIComponent(id)}`);
export const listIntelligence = (filters: Record<string, string | number | undefined>) =>
  request<components['schemas']['IntelligenceList']>(`/intelligence?${centerQuery(filters)}`);
export const listReports = (q: string, offset: number, status = '', days = 0, sort = 'newest') =>
  request<components['schemas']['WorkspaceReportList']>(
    `/reports?${centerQuery({ q, offset, status, days, sort })}`,
  );
export const listTraces = (q: string, status: string, offset: number, days = 0, mode = '') =>
  request<components['schemas']['TraceList']>(
    `/runs?${centerQuery({ q, status, offset, days, mode })}`,
  );
export const getTrace = (id: string) =>
  request<components['schemas']['TraceResponse']>(`/runs/${encodeURIComponent(id)}/trace`);

export const getWorkspaceSummary = (days = 30) =>
  request<components['schemas']['WorkspaceSummary']>(`/workspace/summary?days=${days}`);
export type CompetitorInput = components['schemas']['CompetitorInput'];
export type CompetitorRead = components['schemas']['CompetitorRead'];
export const createCompetitor = (input: CompetitorInput, key: string) =>
  request<components['schemas']['CompetitorResponse']>('/competitors', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
  });
export const updateCompetitor = (
  id: string,
  input: components['schemas']['CompetitorUpdate'],
  key: string,
) =>
  request<components['schemas']['CompetitorResponse']>(`/competitors/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
  });
export const refreshIntelligence = (ids: string[], key: string) =>
  request<components['schemas']['RunCreated']>('/intelligence/refresh', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify({ competitor_ids: ids }),
  });
