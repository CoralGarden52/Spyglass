import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { motion, useReducedMotion } from 'framer-motion';
import { ExternalLink, Send, X } from 'lucide-react';
import { askQuestion, type QuestionInput } from '../../services/research';
import { WorkspaceDialog } from '../workspace/WorkspaceDialog';
import '../../styles/report-question.css';

export function QuestionDialog({
  threadId,
  quotedText,
  truncated,
  onClose,
}: {
  threadId: string;
  quotedText: string;
  truncated: boolean;
  onClose: () => void;
}) {
  const [question, setQuestion] = useState('');
  const attempt = useRef<{ input: QuestionInput; key: string } | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const answerRef = useRef<HTMLElement>(null);
  const client = useQueryClient();
  const reducedMotion = useReducedMotion();
  const mutation = useMutation({
    mutationFn: ({ input, key }: { input: QuestionInput; key: string }) =>
      askQuestion(threadId, input, key),
    retry: false,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['thread-messages', threadId] });
    },
  });
  useEffect(() => {
    if (mutation.data) answerRef.current?.focus();
    else inputRef.current?.focus();
  }, [mutation.data]);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!question.trim() || Array.from(question).length > 1000 || mutation.isPending) return;
    const input = { quoted_text: quotedText, question: question.trim() };
    if (!attempt.current || attempt.current.input.question !== input.question)
      attempt.current = { input, key: crypto.randomUUID() };
    mutation.mutate(attempt.current);
  }
  return (
    <WorkspaceDialog title="质疑报告" pending={mutation.isPending} close={onClose}>
      <motion.div
        className="report-question"
        initial={{ opacity: 0, y: reducedMotion ? 0 : 8 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: reducedMotion ? 0 : 8 }}
        transition={{ duration: reducedMotion ? 0 : 0.16 }}
      >
        <header className="section-heading">
          <h2>质疑报告</h2>
          <button
            type="button"
            className="icon-button"
            aria-label="关闭质疑对话框"
            disabled={mutation.isPending}
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </header>
        <details className="question-quote" open>
          <summary>引用的报告文字</summary>
          <blockquote>{quotedText}</blockquote>
        </details>
        {truncated && <p role="status">选中文字超过 4000 字，已截取前 4000 字。</p>}
        {mutation.data ? (
          <section
            ref={answerRef}
            tabIndex={-1}
            className="question-answer"
            aria-label="重新检索回答"
            aria-live="polite"
          >
            <h3>重新检索回答</h3>
            <p>{mutation.data.answer.text}</p>
            {mutation.data.answer.citations.length > 0 && (
              <div className="question-citations" aria-label="回答引用">
                <h3>引用来源</h3>
                {mutation.data.answer.citations.map((citation, index) => (
                  <details key={citation.evidence_id}>
                    <summary>
                      [{index + 1}] {citation.title}
                    </summary>
                    <blockquote>{citation.excerpt}</blockquote>
                    <p className="muted">
                      {
                        { search: '本次搜索', knowledge: '知识库', run: '研究证据' }[
                          citation.source_kind
                        ]
                      }
                      {' · 采集于 '}
                      {new Date(citation.collected_at).toLocaleString('zh-CN')}
                      {citation.published_at && ` · 发布于 ${citation.published_at}`}
                    </p>
                    {/^https?:\/\//i.test(citation.url) && (
                      <a
                        className="text-button"
                        href={citation.url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        打开原始来源 <ExternalLink size={15} />
                      </a>
                    )}
                  </details>
                ))}
              </div>
            )}
          </section>
        ) : (
          <form onSubmit={submit} aria-busy={mutation.isPending}>
            <label htmlFor="report-question-input">你的问题</label>
            <textarea
              id="report-question-input"
              ref={inputRef}
              rows={4}
              required
              value={question}
              disabled={mutation.isPending}
              placeholder="这段结论有哪些依据？是否有更新的信息？"
              onChange={(event) => {
                setQuestion(event.target.value);
                if (mutation.isError) mutation.reset();
              }}
            />
            <p className="muted">{Array.from(question).length} / 1000 字</p>
            {mutation.error && (
              <p className="form-error" role="alert">
                {mutation.error.message}
              </p>
            )}
            <div className="center-actions">
              {mutation.isPending && <span role="status">正在重新检索并生成回答…</span>}
              <button
                type="submit"
                className="primary-button"
                disabled={
                  !question.trim() || Array.from(question).length > 1000 || mutation.isPending
                }
              >
                <Send size={16} />
                {mutation.isPending ? '发送中…' : mutation.isError ? '重试' : '发送'}
              </button>
            </div>
          </form>
        )}
      </motion.div>
    </WorkspaceDialog>
  );
}
