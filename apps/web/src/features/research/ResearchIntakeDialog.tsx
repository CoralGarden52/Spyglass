import { useState, type FormEvent } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { ArrowRight, Check, Plus, X } from 'lucide-react';
import { WorkspaceDialog } from '../workspace/WorkspaceDialog';
import type { IntakeResponse, ResearchBrief } from '../../services/researchIntake';

interface Props {
  response: IntakeResponse;
  onConfirm: (brief: ResearchBrief) => void;
  onClose: () => void;
}

export function ResearchIntakeDialog({ response, onConfirm, onClose }: Props) {
  const { data, options } = response;
  const reducedMotion = useReducedMotion();
  const [brief, setBrief] = useState<ResearchBrief>(() => ({
    scope_type: data.scope_type === 'domain' ? 'domain' : 'product',
    subject: data.subject,
    domain: data.domain,
    scope_accuracy: '准确，继续',
    competitor_names: data.competitor_names,
    dimensions: options.dimensions,
    perspective: data.perspective,
    market: data.market,
    target_user: data.target_user,
    freshness: data.freshness,
    extra: '',
  }));
  const [custom, setCustom] = useState('');
  const [added, setAdded] = useState<string[]>([]);
  const [error, setError] = useState('');
  const names = brief.competitor_names;
  const productScope = brief.scope_type === 'product';
  const candidates = Array.from(
    new Set([
      ...(productScope ? [brief.subject.trim()] : []),
      ...data.competitor_names.filter((name) => !productScope || name !== data.subject),
      ...names,
      ...added,
    ]),
  ).filter(Boolean);
  function update(patch: Partial<ResearchBrief>) {
    setBrief((current) => ({ ...current, ...patch }));
    setError('');
  }
  function changeSubject(subject: string) {
    if (!productScope) {
      update({ subject });
      return;
    }
    update({
      subject,
      competitor_names: [
        ...(subject.trim() ? [subject.trim()] : []),
        ...names.filter(
          (name) =>
            name.toLocaleLowerCase() !== brief.subject.trim().toLocaleLowerCase() &&
            name.toLocaleLowerCase() !== subject.trim().toLocaleLowerCase(),
        ),
      ],
    });
  }
  function changeScopeType(scope_type: ResearchBrief['scope_type']) {
    update({ scope_type, ...(scope_type === 'product' ? { subject: '' } : {}) });
  }
  function addCompetitor() {
    const name = custom.trim();
    if (!name) return;
    if (names.some((item) => item.toLocaleLowerCase() === name.toLocaleLowerCase())) {
      setError('该产品已在比较名单中');
      return;
    }
    if (names.length >= 6) {
      setError('最多选择 6 个产品，请先取消一个产品');
      return;
    }
    setAdded((items) => [...items, name]);
    update({ competitor_names: [...names, name] });
    setCustom('');
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (
      !brief.subject.trim() ||
      !brief.domain.trim() ||
      !brief.dimensions.length ||
      !names.length ||
      names.length > 6
    ) {
      setError('请填写研究主题或对象、所属领域，选择 1–6 个产品及至少一个分析维度');
      return;
    }
    onConfirm({
      ...brief,
      subject: brief.subject.trim(),
      domain: brief.domain.trim(),
      competitor_names: names.map((name) => name.trim()),
    });
  }
  return (
    <WorkspaceDialog title="确认研究范围" close={onClose}>
      <form className="research-intake" onSubmit={submit}>
        <header className="section-heading">
          <div>
            <span className="intake-eyebrow">开始采集前</span>
            <h2>确认研究范围</h2>
          </div>
          <button type="button" className="icon-button" aria-label="返回修改需求" onClick={onClose}>
            <X size={19} />
          </button>
        </header>
        <p className="intake-description">
          {productScope
            ? '请确认目标产品与同领域竞品，再选择本次分析重点。'
            : '请确认研究主题，选择本次重点研究的产品与分析维度。'}
        </p>
        <section className="intake-section" aria-label="研究对象与领域">
          <div className="intake-field-grid">
            <label className="intake-scope-type">
              研究方式
              <select
                value={brief.scope_type}
                onChange={(e) => changeScopeType(e.target.value as ResearchBrief['scope_type'])}
              >
                <option value="product">指定产品分析</option>
                <option value="domain">领域／赛道调研</option>
              </select>
            </label>
            <label>
              {productScope ? '研究对象' : '研究主题'}
              <input
                required
                maxLength={200}
                value={brief.subject}
                onChange={(e) => changeSubject(e.target.value)}
              />
            </label>
            <label>
              所属领域
              <input
                required
                maxLength={200}
                value={brief.domain}
                onChange={(e) => update({ domain: e.target.value })}
              />
            </label>
          </div>
        </section>
        <fieldset className="intake-section">
          <legend>
            {productScope ? '重点对比的竞品' : '重点研究的产品'}{' '}
            <span>
              {productScope ? '含研究对象' : '已选'} {names.length}/6
            </span>
          </legend>
          <p className="intake-help">
            {productScope
              ? '目标产品保留在名单中，可勾选或补充同领域竞品。'
              : '没有固定目标产品，可自由勾选、取消或补充同领域产品。'}
          </p>
          <div className="intake-choices">
            <AnimatePresence initial={false}>
              {candidates.map((name) => {
                const selected = names.includes(name);
                const subject = productScope && name === brief.subject.trim();
                return (
                  <motion.label
                    key={`competitor:${name}`}
                    className={`intake-choice ${selected ? 'selected' : ''}`}
                    initial={reducedMotion ? false : { opacity: 0, scale: 0.96 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={{ opacity: 0, scale: 0.96 }}
                    transition={{ duration: reducedMotion ? 0 : 0.16 }}
                  >
                    <input
                      type="checkbox"
                      checked={selected}
                      disabled={subject || (!selected && names.length >= 6)}
                      onChange={() =>
                        update({
                          competitor_names: selected
                            ? names.filter((item) => item !== name)
                            : [...names, name],
                        })
                      }
                    />
                    {name}
                    {subject && <span className="intake-subject">研究对象</span>}
                  </motion.label>
                );
              })}
            </AnimatePresence>
          </div>
          <div className="intake-add">
            <input
              aria-label="补充竞品"
              placeholder="输入完整产品名，如含空格的名称也会保留"
              maxLength={200}
              value={custom}
              onChange={(e) => setCustom(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addCompetitor();
                }
              }}
            />
            <button
              type="button"
              className="outline-button"
              onClick={addCompetitor}
              disabled={!custom.trim()}
            >
              <Plus size={16} />
              添加
            </button>
          </div>
        </fieldset>
        <fieldset className="intake-section">
          <legend>
            分析维度 <span>可多选</span>
          </legend>
          <div className="intake-choices">
            {options.dimensions.map((dimension) => (
              <label
                key={dimension}
                className={`intake-choice ${brief.dimensions.includes(dimension) ? 'selected' : ''}`}
              >
                <input
                  type="checkbox"
                  checked={brief.dimensions.includes(dimension)}
                  onChange={(e) =>
                    update({
                      dimensions: e.target.checked
                        ? [...brief.dimensions, dimension]
                        : brief.dimensions.filter((item) => item !== dimension),
                    })
                  }
                />
                {dimension}
              </label>
            ))}
          </div>
          <p className="intake-help">
            所选维度决定分析重点，产品能力、定价、用户评价、SWOT 四项核心分析始终包含。
          </p>
        </fieldset>
        <section className="intake-section intake-field-grid" aria-label="报告与目标范围">
          <label>
            报告视角
            <select
              value={brief.perspective}
              onChange={(e) =>
                update({ perspective: e.target.value as ResearchBrief['perspective'] })
              }
            >
              {options.perspectives.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label>
            目标市场
            <select
              value={brief.market}
              onChange={(e) => update({ market: e.target.value as ResearchBrief['market'] })}
            >
              {options.markets.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label>
            目标用户
            <select
              value={brief.target_user}
              onChange={(e) =>
                update({ target_user: e.target.value as ResearchBrief['target_user'] })
              }
            >
              {options.target_users.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label>
            信息时效
            <select
              value={brief.freshness}
              onChange={(e) => update({ freshness: e.target.value as ResearchBrief['freshness'] })}
            >
              {options.freshness.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
        </section>
        <label className="intake-extra">
          额外补充
          <textarea
            rows={3}
            maxLength={4000}
            placeholder="还有需要补充的信息吗？"
            value={brief.extra}
            onChange={(e) => update({ extra: e.target.value })}
          />
        </label>
        <footer className="intake-footer">
          {error && (
            <p role="alert" className="form-error">
              {error}
            </p>
          )}
          <span>
            <Check size={15} />
            确认后按此范围开始采集与分析
          </span>
          <div className="intake-actions">
            <button type="button" className="outline-button" onClick={onClose}>
              返回修改需求
            </button>
            <button
              className="primary-button"
              disabled={
                !brief.subject.trim() ||
                !brief.domain.trim() ||
                !brief.dimensions.length ||
                !names.length ||
                names.length > 6
              }
            >
              确认并开始分析 <ArrowRight size={17} />
            </button>
          </div>
        </footer>
      </form>
    </WorkspaceDialog>
  );
}
