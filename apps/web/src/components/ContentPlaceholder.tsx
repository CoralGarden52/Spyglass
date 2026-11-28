export function ContentPlaceholder({ page = false }: { page?: boolean }) {
  return (
    <div
      className={`content-placeholder ${page ? 'content-placeholder-page' : ''}`}
      role="status"
      aria-label="内容加载中"
    >
      <div className="placeholder-title" aria-hidden="true" />
      <div className="placeholder-line" aria-hidden="true" />
      <div className="placeholder-line" aria-hidden="true" />
      <div className="placeholder-line" aria-hidden="true" />
    </div>
  );
}
