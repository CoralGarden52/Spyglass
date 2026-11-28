import { useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Play } from 'lucide-react';
import { getResumeStatus, resumeRun } from '../../services/runs';

interface ResumeRunActionProps {
  runId: string;
  status: string;
}

export function ResumeRunAction({ runId, status }: ResumeRunActionProps) {
  const client = useQueryClient();
  const key = useRef(crypto.randomUUID());
  const eligible = ['failed', 'cancelled', 'needs_review'].includes(status);
  const capability = useQuery({
    queryKey: ['run-resume', runId, status],
    queryFn: () => getResumeStatus(runId),
    enabled: eligible,
    retry: false,
  });
  const resume = useMutation({
    mutationFn: () => resumeRun(runId, key.current),
    onSuccess: ({ data }) => {
      key.current = crypto.randomUUID();
      client.setQueryData(['run', data.id], { schema_version: 1, data });
      for (const queryKey of [
        ['thread-runs', data.thread_id],
        ['thread-messages', data.thread_id],
        ['run-events', data.id],
        ['run-resume', data.id],
        ['trace', data.id],
        ['traces'],
        ['report'],
        ['reports'],
        ['project-reports'],
        ['project', data.project_id],
        ['projects'],
        ['workspace-summary'],
      ])
        void client.invalidateQueries({ queryKey });
    },
  });
  if (!eligible) return null;
  if (capability.error)
    return (
      <button className="text-button" onClick={() => void capability.refetch()}>
        重试读取断点
      </button>
    );
  if (!capability.data?.available) return null;
  return (
    <>
      <button
        className="outline-button"
        disabled={resume.isPending}
        onClick={() => resume.mutate()}
      >
        <Play size={15} />
        {resume.isPending ? '正在续跑…' : '断点续跑'}
      </button>
      {resume.error && (
        <span className="form-error" role="alert">
          {resume.error.message}
        </span>
      )}
    </>
  );
}
