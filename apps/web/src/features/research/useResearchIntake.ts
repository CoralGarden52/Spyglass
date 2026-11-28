import { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import {
  prepareResearchIntake,
  type IntakeResponse,
  type ResearchBrief,
} from '../../services/researchIntake';
import type { RunInput } from '../../services/runs';

interface PendingIntake {
  input: RunInput;
  response: IntakeResponse;
}

export function useResearchIntake(onReady: (input: RunInput) => void) {
  const [draft, setDraft] = useState<PendingIntake | null>(null);
  const key = useRef({ fingerprint: '', value: crypto.randomUUID() });
  const mutation = useMutation({
    mutationFn: ({ input, key }: { input: RunInput; key: string }) =>
      prepareResearchIntake(
        { user_message: input.user_message, scenario_skill_id: input.scenario_skill_id },
        key,
      ),
    onSuccess: (response, { input }) => {
      if (response.data.intent === 'greeting') onReady(input);
      else setDraft({ input, response });
    },
  });
  return {
    draft,
    isPending: mutation.isPending,
    error: mutation.error,
    start(input: RunInput) {
      const fingerprint = JSON.stringify(input);
      if (fingerprint !== key.current.fingerprint)
        key.current = { fingerprint, value: crypto.randomUUID() };
      mutation.mutate({ input, key: key.current.value });
    },
    close() {
      setDraft(null);
    },
    confirm(brief: ResearchBrief) {
      if (!draft) throw new Error('研究范围草稿不存在');
      onReady({ ...draft.input, research_brief: brief });
      setDraft(null);
    },
  };
}
