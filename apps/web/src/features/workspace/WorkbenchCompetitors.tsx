import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { PlusCircle, X } from 'lucide-react';
import { listCompetitors, type Competitor } from '../../services/workspace';
import { WorkspaceDialog } from './WorkspaceDialog';
import { Pager, QueryState, SearchForm } from './CenterUI';

export function WorkbenchCompetitors({
  disabled,
  add,
}: {
  disabled: boolean;
  add: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="outline-button" disabled={disabled} onClick={() => setOpen(true)}>
        <PlusCircle size={16} />
        添加竞品
      </button>
      {open && (
        <CompetitorPicker
          close={() => setOpen(false)}
          add={(names) => {
            add(names);
            setOpen(false);
          }}
        />
      )}
    </>
  );
}

function CompetitorPicker({ close, add }: { close: () => void; add: (value: string) => void }) {
  const [q, setQ] = useState('');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Competitor[]>([]);
  const query = useQuery({
    queryKey: ['competitors', q, offset],
    queryFn: () => listCompetitors(q, offset),
    retry: false,
  });
  return (
    <WorkspaceDialog title="选择调研竞品" close={close}>
      <div className="section-heading">
        <h2>选择调研竞品</h2>
        <button className="icon-button" aria-label="关闭竞品选择" onClick={close}>
          <X size={18} />
        </button>
      </div>
      <SearchForm
        key={q}
        query={q}
        label="搜索已有竞品"
        onSearch={(value) => {
          setQ(value);
          setOffset(0);
        }}
      />
      <QueryState
        pending={query.isPending}
        error={query.error}
        retry={() => void query.refetch()}
      />
      <div className="update-competitor-list">
        {query.data?.data.map((item) => (
          <label key={item.id}>
            <input
              type="checkbox"
              checked={selected.some((value) => value.id === item.id)}
              disabled={selected.length >= 10 && !selected.some((value) => value.id === item.id)}
              onChange={(event) =>
                setSelected((value) =>
                  event.target.checked
                    ? [...value, item]
                    : value.filter((row) => row.id !== item.id),
                )
              }
            />
            <strong>{item.name}</strong>
            <span>{item.category}</span>
          </label>
        ))}
      </div>
      {query.data?.data.length === 0 && (
        <p className="dialog-description">
          暂无匹配竞品。
          <Link className="text-button" to="/competitors">
            前往新建档案
          </Link>
        </p>
      )}
      <Pager meta={query.data?.meta} change={setOffset} />
      <div className="center-actions">
        <span className="center-muted">已选 {selected.length} / 10</span>
        <button className="outline-button" onClick={close}>
          取消
        </button>
        <button
          className="primary-button"
          disabled={!selected.length}
          onClick={() =>
            add(
              '研究竞品：' +
                selected
                  .map((item) => item.name + (item.website ? `（${item.website}）` : ''))
                  .join('、'),
            )
          }
        >
          添加到研究目标
        </button>
      </div>
    </WorkspaceDialog>
  );
}
