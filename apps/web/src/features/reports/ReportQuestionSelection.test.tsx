import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { askQuestion, type QuestionResult } from '../../services/research';
import { ReportQuestionSelection } from './ReportQuestionSelection';
import { ReportDocumentView } from './ReportDocument';
import type { ReportData } from './documentContent';

vi.mock('../../services/research', () => ({ askQuestion: vi.fn() }));

const excerpt = '产品支持团队权限管理。';
const answer: QuestionResult = {
  schema_version: 1,
  answer: {
    text: '新版文档列出了团队权限的具体范围。',
    evidence_ids: ['search-snapshot'],
    citations: [
      {
        evidence_id: 'search-snapshot',
        title: '本次检索快照',
        excerpt: '权限功能说明',
        url: 'https://example.org/permissions',
        source_kind: 'search',
        collected_at: '2026-11-29T00:00:00Z',
        published_at: null,
      },
    ],
  },
  message_id: 'message',
  answer_message_id: 'answer',
};
let editor: Editor;
let client: QueryClient;

beforeEach(() => {
  vi.resetAllMocks();
  // jsdom has no native modal focus handling; browser QA exercises showModal itself.
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = true;
      },
    },
    close: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = false;
      },
    },
  });
  editor = new Editor({ extensions: [StarterKit], content: `<p>${excerpt}</p>`, editable: false });
  vi.spyOn(editor.view, 'coordsAtPos').mockReturnValue({
    left: 320,
    right: 320,
    top: 180,
    bottom: 202,
  });
  client = new QueryClient({
    defaultOptions: { mutations: { retry: false }, queries: { retry: false } },
  });
});
afterEach(() => {
  editor.destroy();
  client.clear();
  vi.restoreAllMocks();
});

function renderSelection() {
  return render(
    <QueryClientProvider client={client}>
      <ReportQuestionSelection editor={editor} threadId="thread-one" />
    </QueryClientProvider>,
  );
}
function selectText(text = excerpt) {
  act(() => {
    editor.commands.setTextSelection({ from: 1, to: 1 + text.length });
  });
}
async function openQuestion() {
  renderSelection();
  selectText();
  fireEvent.click(screen.getByRole('button', { name: '引用到消息对话框' }));
  return screen.findByRole('dialog', { name: '质疑报告' });
}

test('a nonempty text selection shows the floating action and clearing it hides the action', async () => {
  renderSelection();
  expect(screen.queryByRole('button', { name: '引用到消息对话框' })).not.toBeInTheDocument();
  selectText();
  expect(screen.getByRole('button', { name: '引用到消息对话框' })).toHaveStyle({
    left: '320px',
    top: '128px',
  });
  act(() => {
    editor.commands.setTextSelection(1);
  });
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: '引用到消息对话框' })).not.toBeInTheDocument(),
  );
});

test('the action follows scrolling and dismisses on an outside click', async () => {
  renderSelection();
  selectText();
  vi.mocked(editor.view.coordsAtPos).mockReturnValue({ left: 40, right: 40, top: 70, bottom: 92 });
  fireEvent.scroll(window);
  expect(screen.getByRole('button', { name: '引用到消息对话框' })).toHaveStyle({
    left: '40px',
    top: '18px',
  });
  fireEvent.pointerDown(document.body);
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: '引用到消息对话框' })).not.toBeInTheDocument(),
  );
});

test('whitespace selections offer no quote action', () => {
  editor.commands.setContent('<p>   </p>');
  renderSelection();
  selectText('   ');
  expect(screen.queryByRole('button', { name: '引用到消息对话框' })).not.toBeInTheDocument();
});

test('the action opens a dialog with the quote, submits through askQuestion and refreshes messages', async () => {
  vi.mocked(askQuestion).mockResolvedValue(answer);
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  const dialog = await openQuestion();
  expect(within(dialog).getByText(excerpt)).toBeInTheDocument();
  expect(within(dialog).getByRole('textbox', { name: '你的问题' })).toHaveFocus();
  expect(within(dialog).getByRole('button', { name: '发送' })).toBeDisabled();
  fireEvent.change(within(dialog).getByRole('textbox', { name: '你的问题' }), {
    target: { value: '依据是什么？' },
  });
  fireEvent.click(within(dialog).getByRole('button', { name: '发送' }));
  await waitFor(() =>
    expect(askQuestion).toHaveBeenCalledWith(
      'thread-one',
      { quoted_text: excerpt, question: '依据是什么？' },
      expect.any(String),
    ),
  );
  expect(await screen.findByText(answer.answer.text)).toBeInTheDocument();
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['thread-messages', 'thread-one'] });
  fireEvent.click(screen.getByText('[1] 本次检索快照'));
  expect(screen.getByText('权限功能说明')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '打开原始来源' })).toHaveAttribute(
    'href',
    'https://example.org/permissions',
  );
});

test('pending requests disable sending and closing; failures preserve quote and retry key', async () => {
  let fail!: (error: Error) => void;
  vi.mocked(askQuestion)
    .mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          fail = reject;
        }),
    )
    .mockResolvedValue(answer);
  await openQuestion();
  fireEvent.change(screen.getByRole('textbox', { name: '你的问题' }), {
    target: { value: '有更新吗？' },
  });
  fireEvent.click(screen.getByRole('button', { name: '发送' }));
  expect(await screen.findByRole('button', { name: '发送中…' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '关闭质疑对话框' })).toBeDisabled();
  await act(async () => fail(new Error('搜索暂不可用')));
  expect(await screen.findByRole('alert')).toHaveTextContent('搜索暂不可用');
  expect(screen.getByText(excerpt)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '重试' }));
  await screen.findByText(answer.answer.text);
  expect(vi.mocked(askQuestion).mock.calls[0]).toEqual(vi.mocked(askQuestion).mock.calls[1]);
});

test('editing a failed question generates a new idempotency key', async () => {
  vi.mocked(askQuestion).mockRejectedValueOnce(new Error('请求失败')).mockResolvedValue(answer);
  await openQuestion();
  const input = screen.getByRole('textbox', { name: '你的问题' });
  fireEvent.change(input, { target: { value: '问题一' } });
  fireEvent.click(screen.getByRole('button', { name: '发送' }));
  await screen.findByRole('alert');
  fireEvent.change(input, { target: { value: '问题二' } });
  fireEvent.click(screen.getByRole('button', { name: '发送' }));
  await screen.findByText(answer.answer.text);
  expect(vi.mocked(askQuestion).mock.calls[0][2]).not.toBe(vi.mocked(askQuestion).mock.calls[1][2]);
});

test('quotes over the server limit are truncated by Unicode character with a notice', async () => {
  vi.mocked(askQuestion).mockResolvedValue(answer);
  const longText = '𠮷'.repeat(4001);
  editor.commands.setContent(`<p>${longText}</p>`);
  renderSelection();
  selectText(longText);
  fireEvent.click(screen.getByRole('button', { name: '引用到消息对话框' }));
  await screen.findByRole('dialog');
  expect(screen.getByRole('status')).toHaveTextContent('已截取前 4000 字');
  expect(
    Array.from(screen.getByRole('dialog').querySelector('blockquote')!.textContent!).length,
  ).toBe(4000);
  fireEvent.change(screen.getByRole('textbox', { name: '你的问题' }), {
    target: { value: '依据？' },
  });
  fireEvent.click(screen.getByRole('button', { name: '发送' }));
  await screen.findByText(answer.answer.text);
  expect(vi.mocked(askQuestion).mock.calls[0][1].quoted_text).toBe('𠮷'.repeat(4000));
});

test('questions beyond the backend limit cannot be sent', async () => {
  await openQuestion();
  fireEvent.change(screen.getByRole('textbox', { name: '你的问题' }), {
    target: { value: '问'.repeat(1001) },
  });
  expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();
  fireEvent.submit(screen.getByRole('textbox', { name: '你的问题' }).closest('form')!);
  expect(askQuestion).not.toHaveBeenCalled();
});

test('an independent readonly report without threadId offers no quote action', () => {
  const report = {
    id: 'report',
    viewed_version: 1,
    created_at: '2026-11-29T00:00:00Z',
    document: {
      type: 'doc',
      content: [{ type: 'paragraph', content: [{ type: 'text', text: excerpt }] }],
    },
    references: [],
    content: { title: '测试报告', sections: [], sentiment_summary: {} },
  } as unknown as ReportData;
  render(
    <MemoryRouter>
      <ReportDocumentView report={report} />
    </MemoryRouter>,
  );
  const canvas = screen.getByLabelText('报告正文');
  expect(canvas).toHaveAttribute('contenteditable', 'false');
  const range = document.createRange();
  range.selectNodeContents(canvas);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent(document, new Event('selectionchange'));
  expect(screen.queryByRole('button', { name: '引用到消息对话框' })).not.toBeInTheDocument();
});
