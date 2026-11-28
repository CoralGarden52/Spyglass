import type { components } from '../types/api.generated';
import { request } from './client';

export type Project = components['schemas']['ProjectView'];
export type ProjectInput = components['schemas']['ProjectInput'];
export const listProjects = (
  query = '',
  offset = 0,
  status = '',
  sort = 'updated',
  scenario = '',
) =>
  request<components['schemas']['ProjectList']>(
    `/research?q=${encodeURIComponent(query)}&offset=${offset}&limit=20&status=${encodeURIComponent(status)}&sort=${encodeURIComponent(sort)}&scenario=${encodeURIComponent(scenario)}`,
  );
export const getProject = (id: string) =>
  request<components['schemas']['ProjectResult']>(`/research/${encodeURIComponent(id)}`);
export const createProject = (input: ProjectInput, key: string) =>
  request<components['schemas']['ProjectResult']>('/research', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
  });

export const archiveProject = (id: string, key: string) =>
  request<components['schemas']['ProjectResult']>(`/research/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: { 'Idempotency-Key': key },
  });

export type QuestionInput = components['schemas']['QuestionRequest'];
export type QuestionResult = components['schemas']['QuestionResponse'];

export const askQuestion = (threadId: string, input: QuestionInput, key: string) =>
  request<QuestionResult>(`/threads/${encodeURIComponent(threadId)}/questions`, {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(input),
    signal: AbortSignal.timeout(75_000),
  });
