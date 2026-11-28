import { safeUrl } from '../workspace/presentation';

interface Props {
  id: string;
  label: string;
  url?: string;
  onEvidence: (id: string) => void;
}

export function CitationLink({ id, label, url, onEvidence }: Props) {
  const href = safeUrl(url);
  return href ? (
    <a
      className="text-button citation-reference"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
    >
      {label}
    </a>
  ) : (
    <button className="text-button citation-reference" onClick={() => onEvidence(id)}>
      {label}
    </button>
  );
}
