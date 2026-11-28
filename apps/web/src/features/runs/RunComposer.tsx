import { useRef, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Send } from 'lucide-react';
import { createRun, type RunInput } from '../../services/runs';
import type { SkillSelection } from '../../services/skills';
import { fetchReadiness } from '../../services/health';
import { useResearchIntake } from '../research/useResearchIntake';
import { ResearchIntakeDialog } from '../research/ResearchIntakeDialog';

export function RunComposer({
  threadId,
  selection,
  running,
  onCreated,
}: {
  threadId: string;
  selection: SkillSelection;
  running: boolean;
  onCreated: (id: string) => void;
}) {
  const [text, setText] = useState('');
  const key = useRef({ fingerprint: '', value: crypto.randomUUID() });
  const client = useQueryClient();
  const readiness = useQuery({
    queryKey: ['system', 'readiness'],
    queryFn: fetchReadiness,
    retry: false,
  });
  const available =
    readiness.data?.status === 'ready' &&
    readiness.data.providers.deepseek === 'configured' &&
    readiness.data.providers.deepseek_search === 'configured';
  const mutation = useMutation({
    mutationFn: (input: RunInput) => {
      const fingerprint = JSON.stringify(input);
      if (key.current.fingerprint !== fingerprint)
        key.current = { fingerprint, value: crypto.randomUUID() };
      return createRun(threadId, input, key.current.value);
    },
    onSuccess: ({ data }) => {
      client.setQueryData(['run', data.id], { schema_version: 1, data });
      void client.invalidateQueries({ queryKey: ['thread-runs', threadId] });
      void client.invalidateQueries({ queryKey: ['thread-messages', threadId] });
      setText('');
      key.current = { fingerprint: '', value: crypto.randomUUID() };
      onCreated(data.id);
    },
  });
  const intake = useResearchIntake((input) => mutation.mutate(input));
  const disabled = running || mutation.isPending || intake.isPending;
  const canSubmit = !disabled && available && Boolean(text.trim());
  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSubmit) intake.start({ ...selection, user_message: text.trim() });
  }
  return (
    <>
      <form className="session-composer" onSubmit={submit}>
        <label className="sr-only" htmlFor="thread-input">
          追加研究需求
        </label>
        <textarea
          id="thread-input"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
          enterKeyHint="send"
          maxLength={8000}
          disabled={disabled}
        />
        <div className="session-composer-actions">
          <button className="primary-button" disabled={!canSubmit} aria-label="提交研究需求">
            <Send size={16} />
            {intake.isPending ? '正在识别研究范围…' : mutation.isPending ? '提交中…' : '开始研究'}
          </button>
        </div>
        {!available && (
          <p className="muted">
            研究服务未就绪或模型/搜索未配置。
            <button type="button" className="text-button" onClick={() => void readiness.refetch()}>
              重新检查
            </button>
          </p>
        )}
        {mutation.error && (
          <p role="alert" className="form-error">
            {mutation.error.message}。输入与重试幂等键已保留。
          </p>
        )}
        {intake.error && (
          <p role="alert" className="form-error">
            {intake.error.message}
          </p>
        )}
      </form>
      {intake.draft && (
        <ResearchIntakeDialog
          response={intake.draft.response}
          onConfirm={intake.confirm}
          onClose={intake.close}
        />
      )}
    </>
  );
}
