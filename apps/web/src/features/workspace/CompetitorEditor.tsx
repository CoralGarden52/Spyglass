import { useRef, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { X, Save } from 'lucide-react';
import { competitorInput } from './competitorInput';
import { WorkspaceDialog } from './WorkspaceDialog';
import {
  createCompetitor,
  updateCompetitor,
  type CompetitorInput,
  type CompetitorRead,
} from '../../services/workspace';

export function CompetitorEditor({
  item,
  close,
  saved,
}: {
  item?: CompetitorRead;
  close: () => void;
  saved: (id: string) => void;
}) {
  const [input, setInput] = useState<CompetitorInput>(() =>
    item
      ? competitorInput(item)
      : {
          name: '',
          website: null,
          description: '',
          company: '',
          category: '',
          country: '',
          founded_year: null,
          followed: true,
        },
  );
  const key = useRef(crypto.randomUUID());
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      item
        ? updateCompetitor(item.id, { ...input, expected_updated_at: item.updated_at }, key.current)
        : createCompetitor(input, key.current),
    onSuccess: async ({ data }) => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['competitors'] }),
        client.invalidateQueries({ queryKey: ['competitor', data.id] }),
        client.invalidateQueries({ queryKey: ['workspace-summary'] }),
      ]);
      saved(data.id);
    },
  });
  function update(patch: Partial<CompetitorInput>) {
    setInput((value) => ({ ...value, ...patch }));
    key.current = crypto.randomUUID();
    mutation.reset();
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    mutation.mutate();
  }
  return (
    <WorkspaceDialog
      title={item ? '编辑竞品档案' : '新建竞品'}
      pending={mutation.isPending}
      close={close}
    >
      <div className="section-heading">
        <h2 id="competitor-editor-title">{item ? '编辑竞品档案' : '新建竞品'}</h2>
        <button
          className="icon-button"
          aria-label="关闭竞品编辑"
          disabled={mutation.isPending}
          onClick={close}
        >
          <X size={18} />
        </button>
      </div>
      <form onSubmit={submit}>
        <fieldset disabled={mutation.isPending} className="workspace-form-grid">
          <label>
            产品名称
            <input
              required
              autoFocus
              readOnly={!!item}
              maxLength={200}
              value={input.name}
              onChange={(event) => update({ name: event.target.value })}
            />
          </label>
          <label>
            官网
            <input
              type="url"
              maxLength={2048}
              placeholder="https://"
              value={input.website ?? ''}
              onChange={(event) => update({ website: event.target.value || null })}
            />
          </label>
          <label>
            公司名称
            <input
              maxLength={200}
              value={input.company}
              onChange={(event) => update({ company: event.target.value })}
            />
          </label>
          <label>
            所属赛道
            <input
              maxLength={80}
              value={input.category}
              onChange={(event) => update({ category: event.target.value })}
            />
          </label>
          <label>
            总部地区
            <input
              maxLength={100}
              value={input.country}
              onChange={(event) => update({ country: event.target.value })}
            />
          </label>
          <label>
            成立年份
            <input
              type="number"
              min={1000}
              max={2100}
              value={input.founded_year ?? ''}
              onChange={(event) =>
                update({ founded_year: event.target.value ? Number(event.target.value) : null })
              }
            />
          </label>
          <label className="form-full">
            产品简介
            <textarea
              maxLength={2000}
              rows={3}
              value={input.description}
              onChange={(event) => update({ description: event.target.value })}
            />
          </label>
          <label className="form-full checkbox-label">
            <input
              type="checkbox"
              checked={input.followed}
              onChange={(event) => update({ followed: event.target.checked })}
            />
            关注此竞品
          </label>
        </fieldset>
        {mutation.error && (
          <p role="alert" className="form-error">
            {mutation.error.message}
          </p>
        )}
        <div className="center-actions">
          <button
            type="button"
            className="outline-button"
            disabled={mutation.isPending}
            onClick={close}
          >
            取消
          </button>
          <button className="primary-button" disabled={mutation.isPending || !input.name.trim()}>
            <Save size={16} />
            {mutation.isPending ? '正在保存…' : '保存档案'}
          </button>
        </div>
      </form>
    </WorkspaceDialog>
  );
}
