import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Radar, X } from 'lucide-react';
import { listCompetitors, refreshIntelligence } from '../../services/workspace';
import { WorkspaceDialog } from './WorkspaceDialog';
import { Pager, QueryState, SearchForm } from './CenterUI';

export function IntelligenceUpdateDialog({ close }: { close: () => void }) {
  const [q, setQ] = useState('');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const key = useRef(crypto.randomUUID());
  const navigate = useNavigate();
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ['competitors', q, offset],
    queryFn: () => listCompetitors(q, offset),
    retry: false,
  });
  const mutation = useMutation({
    mutationFn: () => refreshIntelligence(selected, key.current),
    onSuccess: ({ data }) => {
      void client.invalidateQueries({ queryKey: ['projects'] });
      void client.invalidateQueries({ queryKey: ['workspace-summary'] });
      navigate(`/threads/${data.thread_id}`);
    },
  });
  return (
    <WorkspaceDialog title="更新竞争情报" close={close} pending={mutation.isPending}>
      <div className="section-heading">
        <h2>更新竞争情报</h2>
        <button
          className="icon-button"
          aria-label="关闭情报更新"
          disabled={mutation.isPending}
          onClick={close}
        >
          <X size={18} />
        </button>
      </div>
      <p className="dialog-description">选择最多 10 个竞品，开始一次真实调研，采集最新公开信息。</p>
      <SearchForm
        key={q}
        query={q}
        label="搜索待更新竞品"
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
      <fieldset disabled={mutation.isPending} className="update-competitor-list">
        {query.data?.data.map((item) => (
          <label key={item.id}>
            <input
              type="checkbox"
              checked={selected.includes(item.id)}
              disabled={selected.length >= 10 && !selected.includes(item.id)}
              onChange={(event) => {
                setSelected((value) =>
                  event.target.checked ? [...value, item.id] : value.filter((id) => id !== item.id),
                );
                key.current = crypto.randomUUID();
                mutation.reset();
              }}
            />
            <strong>{item.name}</strong>
            <span>{item.followed ? '已关注' : item.category || '未分类'}</span>
          </label>
        ))}
      </fieldset>
      {query.data?.data.length === 0 && (
        <p className="center-muted">暂无可选竞品，请先在竞品档案中添加。</p>
      )}
      <Pager meta={query.data?.meta} change={setOffset} />
      {mutation.error && (
        <p role="alert" className="form-error">
          {mutation.error.message}
        </p>
      )}
      <div className="center-actions">
        <span className="center-muted">已选 {selected.length} 个</span>
        <button className="outline-button" disabled={mutation.isPending} onClick={close}>
          取消
        </button>
        <button
          className="primary-button"
          disabled={!selected.length || mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          <Radar size={16} />
          {mutation.isPending ? '正在创建研究…' : '开始更新'}
        </button>
      </div>
    </WorkspaceDialog>
  );
}
