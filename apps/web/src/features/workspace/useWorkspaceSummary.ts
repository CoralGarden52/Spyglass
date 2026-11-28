import { useQuery } from '@tanstack/react-query';
import { getWorkspaceSummary } from '../../services/workspace';

export function useWorkspaceSummary(days = 30) {
  return useQuery({
    queryKey: ['workspace-summary', days],
    queryFn: () => getWorkspaceSummary(days),
    staleTime: 15_000,
    retry: false,
  });
}
