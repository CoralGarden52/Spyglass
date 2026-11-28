import { useSearchParams } from 'react-router';

export function useCenterFilters() {
  const [params, setParams] = useSearchParams();
  const q = (params.get('q') ?? '').slice(0, 100);
  const raw = Number(params.get('offset'));
  const offset = Number.isInteger(raw) && raw >= 0 && raw <= 10000 ? raw : 0;
  function change(values: Record<string, string | number>) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      for (const [key, value] of Object.entries(values)) {
        if (value === '' || (key === 'offset' && value === 0)) next.delete(key);
        else next.set(key, String(value));
      }
      return next;
    });
  }
  return { q, offset, params, change };
}
