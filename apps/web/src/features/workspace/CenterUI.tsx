import { useState, type FormEvent, type ReactNode } from 'react';
import { Link } from 'react-router';
import { ArrowLeft, ArrowRight, FolderOpen, RefreshCw, Search } from 'lucide-react';
import { statusLabels } from './presentation';
import { ContentPlaceholder } from '../../components/ContentPlaceholder';

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`center-status status-${status}`}>
      <span />
      {statusLabels[status] ?? status}
    </span>
  );
}
export function CenterHeading({
  title,
  count,
  children,
}: {
  title: string;
  count?: number;
  children?: ReactNode;
}) {
  return (
    <div className="page-heading center-heading">
      <div>
        <h1>{title}</h1>
        {count !== undefined && <span className="center-count">{count} 条记录</span>}
      </div>
      <div className="center-actions">{children}</div>
    </div>
  );
}
export function RefreshButton({ refresh, pending }: { refresh: () => void; pending: boolean }) {
  return (
    <button className="outline-button" disabled={pending} onClick={refresh}>
      <RefreshCw size={16} className={pending ? 'animate-spin' : ''} />
      刷新
    </button>
  );
}
export function QueryState({
  pending,
  error,
  retry,
}: {
  pending: boolean;
  error: Error | null;
  retry: () => void;
}) {
  if (pending) return <ContentPlaceholder />;
  if (error)
    return (
      <div className="center-state" role="alert">
        <p>{error.message}</p>
        <button className="outline-button" onClick={retry}>
          重试
        </button>
      </div>
    );
  return null;
}
export function EmptyState({
  title,
  description,
  action = true,
}: {
  title: string;
  description: string;
  action?: boolean;
}) {
  return (
    <div className="center-state center-empty">
      <FolderOpen size={34} />
      <h2>{title}</h2>
      <p>{description}</p>
      {action && (
        <Link className="soft-button" to="/">
          新建调研 <ArrowRight size={16} />
        </Link>
      )}
    </div>
  );
}
export function SearchForm({
  query,
  onSearch,
  label,
}: {
  query: string;
  onSearch: (value: string) => void;
  label: string;
}) {
  const [value, setValue] = useState(query);
  function submit(event: FormEvent) {
    event.preventDefault();
    onSearch(value.trim());
  }
  return (
    <form className="center-search" onSubmit={submit}>
      <Search size={18} />
      <input
        aria-label={label}
        placeholder={label}
        maxLength={100}
        value={value}
        onChange={(event) => setValue(event.target.value)}
      />
      <button className="outline-button">搜索</button>
    </form>
  );
}
export function Pager({
  meta,
  change,
}: {
  meta?: { offset: number; limit: number; total: number };
  change: (value: number) => void;
}) {
  if (!meta || meta.total <= meta.limit) return null;
  return (
    <nav className="center-pager" aria-label="列表分页">
      <span>
        {meta.offset + 1}–{Math.min(meta.offset + meta.limit, meta.total)} / {meta.total}
      </span>
      <button
        className="outline-button"
        aria-label="上一页"
        disabled={!meta.offset}
        onClick={() => change(Math.max(0, meta.offset - meta.limit))}
      >
        <ArrowLeft size={15} />
      </button>
      <button
        className="outline-button"
        aria-label="下一页"
        disabled={meta.offset + meta.limit >= meta.total}
        onClick={() => change(meta.offset + meta.limit)}
      >
        <ArrowRight size={15} />
      </button>
    </nav>
  );
}
