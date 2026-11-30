import type { PropsWithChildren } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { beforeEach, expect, test, vi } from 'vitest';
import { listRunEvents, streamRunEvents, type RunEvent } from '../../services/runs';
import { useRunEvents } from './useRunEvents';

vi.mock('../../services/runs', () => ({
  listRunEvents: vi.fn(),
  streamRunEvents: vi.fn(),
}));

beforeEach(() => vi.clearAllMocks());

test('history containing run.started refreshes a cached pending run without reconnecting', async () => {
  const readRun = vi.fn().mockResolvedValue({ status: 'running' });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(['run', 'run-controlled'], { status: 'pending' });
  const started: RunEvent = {
    event_id: 'started-controlled',
    schema_version: 1,
    seq: 1,
    run_id: 'run-controlled',
    thread_id: 'thread-controlled',
    type: 'run.started',
    timestamp: '2026-11-29T00:00:00Z',
    payload: { status: 'running' },
  };
  vi.mocked(listRunEvents).mockResolvedValue([started]);
  vi.mocked(streamRunEvents).mockImplementation(async (_id, _seq, signal) => {
    await new Promise<void>((resolve) =>
      signal.addEventListener('abort', () => resolve(), { once: true }),
    );
  });
  function Wrapper({ children }: PropsWithChildren) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  const { result, unmount } = renderHook(
    () => ({
      events: useRunEvents('run-controlled', true, 0),
      run: useQuery({ queryKey: ['run', 'run-controlled'], queryFn: readRun }),
    }),
    { wrapper: Wrapper },
  );

  await waitFor(() => expect(result.current.run.data?.status).toBe('running'));
  expect(readRun).toHaveBeenCalledTimes(1);
  expect(streamRunEvents).toHaveBeenCalledTimes(1);
  expect(vi.mocked(streamRunEvents).mock.calls[0][1]).toBe(1);
  expect(result.current.events.data).toEqual([started]);
  unmount();
  client.clear();
});

test('a persisted report update refreshes report content once without reconnecting the stream', async () => {
  // Controlled report versions model a missing fact recovered by the research backend.
  const readReport = vi
    .fn()
    .mockResolvedValueOnce({ version: 1, implementationFee: null })
    .mockResolvedValue({ version: 2, implementationFee: 'CONTROLLED USD 250 one-time' });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  let receive: ((value: unknown) => void) | undefined;
  vi.mocked(listRunEvents).mockResolvedValue([]);
  vi.mocked(streamRunEvents).mockImplementation(async (_id, _seq, signal, onEvent) => {
    receive = onEvent;
    await new Promise<void>((resolve) =>
      signal.addEventListener('abort', () => resolve(), { once: true }),
    );
  });
  function Wrapper({ children }: PropsWithChildren) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  const { result, unmount } = renderHook(
    () => ({
      events: useRunEvents('run-controlled', true, 0),
      report: useQuery({ queryKey: ['report', 'report-controlled'], queryFn: readReport }),
    }),
    { wrapper: Wrapper },
  );
  await waitFor(() => {
    expect(result.current.report.data?.version).toBe(1);
    expect(receive).toBeDefined();
  });
  const update: RunEvent = {
    event_id: 'event-controlled',
    schema_version: 1,
    seq: 1,
    run_id: 'run-controlled',
    thread_id: 'thread-controlled',
    type: 'report.updated',
    timestamp: '2026-11-29T00:00:00Z',
    payload: { report_id: 'report-controlled', version: 2 },
  };
  act(() => receive!(update));
  await waitFor(() => {
    expect(result.current.report.data).toEqual({
      version: 2,
      implementationFee: 'CONTROLLED USD 250 one-time',
    });
  });
  act(() => receive!(update));
  expect(readReport).toHaveBeenCalledTimes(2);
  expect(streamRunEvents).toHaveBeenCalledTimes(1);
  expect(result.current.events.data).toEqual([update]);
  unmount();
  client.clear();
});
