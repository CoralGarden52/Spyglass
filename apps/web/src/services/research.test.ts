import { afterEach, expect, test, vi } from 'vitest';
import { askQuestion } from './research';

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = 'sg_csrf=; max-age=0; path=/';
});

test('question requests reuse the client security boundary, encoded thread and supplied retry key', async () => {
  document.cookie = 'sg_csrf=question-csrf; path=/';
  const response = {
    schema_version: 1,
    answer: { text: '回答', evidence_ids: [], citations: [] },
    message_id: 'user',
    answer_message_id: 'assistant',
  };
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response)));
  const timeout = vi.spyOn(AbortSignal, 'timeout');
  vi.stubGlobal('fetch', fetchMock);
  const input = { quoted_text: '原始结论', question: '依据是什么？' };
  expect(await askQuestion('thread/one', input, 'stable-key')).toEqual(response);
  const [url, options] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe('/api/v1/threads/thread%2Fone/questions');
  expect(options.method).toBe('POST');
  expect(options.credentials).toBe('include');
  expect(new Headers(options.headers).get('Idempotency-Key')).toBe('stable-key');
  expect(new Headers(options.headers).get('X-CSRF-Token')).toBe('question-csrf');
  expect(JSON.parse(options.body as string)).toEqual(input);
  expect(timeout).toHaveBeenCalledWith(75_000);
  timeout.mockRestore();
});
