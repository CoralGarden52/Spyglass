import type { components } from '../types/api.generated';
import { request } from './client';

export const listProjectReports = (projectId: string) =>
  request<components['schemas']['ReportList']>(
    `/research/${encodeURIComponent(projectId)}/reports`,
  );
export const getReport = (reportId: string, version?: number) =>
  request<components['schemas']['ReportResponse']>(
    `/reports/${encodeURIComponent(reportId)}${version ? `?version=${version}` : ''}`,
  );
export type ReportEdit = components['schemas']['ReportEdit'];
export const saveReport = (reportId: string, input: ReportEdit, key: string) =>
  request<components['schemas']['ReportResponse']>(`/reports/${encodeURIComponent(reportId)}`, {
    method: 'PATCH',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
  });
export const saveReportDocument = (
  reportId: string,
  input: components['schemas']['ReportDocumentEdit'],
  key: string,
) =>
  request<components['schemas']['ReportResponse']>(
    `/reports/${encodeURIComponent(reportId)}/document`,
    {
      method: 'PATCH',
      headers: { 'Idempotency-Key': key },
      body: JSON.stringify(input),
    },
  );
export const getEvidence = (evidenceId: string) =>
  request<components['schemas']['EvidenceResponse']>(`/evidence/${encodeURIComponent(evidenceId)}`);

export const exportReport = (id: string, version: number, key: string) =>
  request<Blob>(
    `/reports/${encodeURIComponent(id)}/export`,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': key },
      body: JSON.stringify({ format: 'pdf', version }),
    },
    'blob',
  );
