import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from 'react';
import { EditorContent, useEditor, useEditorState, type Editor } from '@tiptap/react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useBeforeUnload, useBlocker, useLocation } from 'react-router';
import { BookOpen, CalendarDays, Check, FileText, Globe, List, Save, X } from 'lucide-react';
import type { components } from '../../types/api.generated';
import { saveReportDocument } from '../../services/reports';
import { documentForReport, type ReportData } from './documentContent';
import { documentExtensions } from './documentExtensions';
import { DocumentToolbar } from './DocumentToolbar';
import { PricingDetails } from './ReportSupplements';
import { ReportCharts } from './ReportCharts';
import { EvidenceDialog } from './ProjectReports';
import { ReportQuestionSelection } from './ReportQuestionSelection';
import { ReportSourcePanel } from './ReportSourcePanel';
import { ReviewSamples } from './ReviewSamples';
import { referenceDomains } from './reportSources';
import '../../styles/report-document.css';

function DocumentOutline({ editor }: { editor: Editor }) {
  const [position, setPosition] = useState({ active: 0, progress: 0 });
  const headings = useEditorState({
    editor,
    selector: ({ editor: current }) => {
      const result: { text: string; level: number }[] = [];
      current.state.doc.descendants((node) => {
        if (node.type.name === 'heading')
          result.push({ text: node.textContent, level: Number(node.attrs.level) });
      });
      return result;
    },
  });
  useEffect(() => {
    let frame = 0;
    const update = () => {
      const bounds = editor.view.dom.getBoundingClientRect();
      const sections = [...editor.view.dom.querySelectorAll('h1,h2,h3')];
      let active = 0;
      sections.forEach((section, index) => {
        if (section.getBoundingClientRect().top <= 180) active = index;
      });
      const distance = Math.max(1, bounds.height - window.innerHeight);
      const progress = Math.round(Math.max(0, Math.min(1, -bounds.top / distance)) * 100);
      setPosition((current) =>
        current.active === active && current.progress === progress ? current : { active, progress },
      );
      frame = 0;
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true, capture: true });
    window.addEventListener('resize', onScroll);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onScroll);
    };
  }, [editor, headings]);
  return (
    <aside className="document-outline" aria-label="文档目录">
      <h2>
        <List size={17} />
        目录
      </h2>
      <div className="document-reading-progress">
        <span>阅读进度</span>
        <strong>{position.progress}%</strong>
        <div
          role="progressbar"
          aria-label="阅读进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={position.progress}
        >
          <span style={{ transform: `scaleX(${position.progress / 100})` }} />
        </div>
      </div>
      <nav>
        {headings.length ? (
          headings.map((heading, index) => (
            <button
              key={index}
              type="button"
              className={`level-${heading.level}`}
              aria-current={position.active === index ? 'location' : undefined}
              onClick={() => {
                const target = editor.view.dom.querySelectorAll('h1,h2,h3').item(index);
                target?.scrollIntoView({
                  behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
                    ? 'auto'
                    : 'smooth',
                  block: 'start',
                });
              }}
            >
              {heading.text || '未命名标题'}
            </button>
          ))
        ) : (
          <p>添加标题后显示目录</p>
        )}
      </nav>
    </aside>
  );
}

function DocumentCount({ editor }: { editor: Editor }) {
  const count = useEditorState({
    editor,
    selector: ({ editor: current }) => current.state.doc.textContent.replace(/\s/g, '').length,
  });
  return <span>{count.toLocaleString('zh-CN')} 字</span>;
}

function DocumentTitle({
  value,
  disabled,
  onChange,
}: {
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const element = input.current;
    if (element) {
      element.style.height = 'auto';
      element.style.height = `${element.scrollHeight + 2}px`;
    }
  }, [value]);
  useEffect(() => {
    const element = input.current;
    if (!element) return;
    let width = 0;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width === width) return;
      width = entry.contentRect.width;
      element.style.height = 'auto';
      element.style.height = `${element.scrollHeight + 2}px`;
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return (
    <textarea
      ref={input}
      rows={1}
      className="document-title-input"
      aria-label="报告标题"
      value={value}
      maxLength={200}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value.replace(/\n/g, ' '))}
    />
  );
}

export function ReportDocumentView({
  report,
  threadId,
}: {
  report: ReportData;
  threadId?: string;
}) {
  const editor = useEditor({
    extensions: documentExtensions,
    content: documentForReport(report, true),
    editable: false,
    shouldRerenderOnTransaction: false,
    editorProps: { attributes: { class: 'report-document-canvas', 'aria-label': '报告正文' } },
  });
  const [evidence, setEvidence] = useState<string | null>(null);
  const { hash } = useLocation();
  useEffect(() => {
    if (editor && hash.startsWith('#report-section-')) {
      editor.view.dom
        .querySelector(`[id="${CSS.escape(hash.slice(1))}"]`)
        ?.scrollIntoView({ block: 'start' });
    }
  }, [editor, hash]);
  function openLink(event: MouseEvent) {
    const link = (event.target as Element).closest('a');
    if (!link) return;
    const href = link.getAttribute('href') ?? '';
    if (href.startsWith('#evidence-')) {
      event.preventDefault();
      setEvidence(href.slice('#evidence-'.length));
    } else if (href.startsWith('#report-section-')) {
      event.preventDefault();
      editor?.view.dom
        .querySelector(`[id="${CSS.escape(href.slice(1))}"]`)
        ?.scrollIntoView({ behavior: 'smooth' });
    }
  }
  return (
    <div className={`report-document-layout ${threadId ? '' : 'with-source-rail'}`}>
      <article
        className="document-paper report-reading-paper report-print-content"
        onClick={openLink}
      >
        <header className="document-report-cover">
          <div className="document-paper-meta">
            <span>
              <FileText size={15} />
              研究报告
            </span>
            <span>v{report.viewed_version}</span>
            <span>{new Date(report.created_at).toLocaleDateString('zh-CN')}</span>
          </div>
          <h1 className="document-title">{report.content.title}</h1>
          {!!report.content.research_scope?.competitor_names?.length && (
            <div className="document-report-products">
              {report.content.research_scope.competitor_names.map((name) => (
                <span key={name}>{name}</span>
              ))}
            </div>
          )}
        </header>
        <div className="document-report-metrics">
          <div>
            <FileText size={15} />
            <strong>{report.content.sections.length}</strong>
            <span>章节</span>
          </div>
          <div>
            <BookOpen size={15} />
            <strong>{report.references?.length ?? 0}</strong>
            <span>引用来源</span>
          </div>
          <div>
            <Globe size={15} />
            <strong>{new Set(referenceDomains(report).values()).size}</strong>
            <span>独立域名</span>
          </div>
          <div>
            <CalendarDays size={15} />
            <span>
              {{ complete: '已完成', partial: '部分结果', needs_review: '需复核' }[
                report.content.status
              ] ?? report.content.status}
            </span>
          </div>
        </div>
        {report.document && (
          <p className="document-review-note">人工编辑版本 · 研究依据与证据保留在原始研究中</p>
        )}
        <EditorContent editor={editor} />
        <PricingDetails report={report} onEvidence={setEvidence} />
        <ReviewSamples report={report} onEvidence={setEvidence} />
        <ReportCharts report={report} />
        {editor && (
          <footer className="document-paper-footer">
            <Check size={14} />
            已保存至版本 v{report.viewed_version}
            <DocumentCount editor={editor} />
          </footer>
        )}
      </article>
      {editor && <DocumentOutline editor={editor} />}
      {!threadId && <ReportSourcePanel report={report} onEvidence={setEvidence} />}
      {editor && threadId && (
        <ReportQuestionSelection key={threadId} editor={editor} threadId={threadId} />
      )}
      {evidence && <EvidenceDialog id={evidence} onClose={() => setEvidence(null)} />}
    </div>
  );
}

interface EditorProps {
  report: ReportData;
  close: () => void;
  saved: () => void;
}
export function ReportDocumentEditor({ report, close, saved }: EditorProps) {
  const [title, setTitle] = useState(report.content.title);
  const [dirty, setDirty] = useState(false);
  const [discardOpen, setDiscardOpen] = useState(false);
  const dirtyRef = useRef(false);
  const key = useRef(crypto.randomUUID());
  const client = useQueryClient();
  function changed() {
    dirtyRef.current = true;
    setDirty(true);
    key.current = crypto.randomUUID();
  }
  const editor = useEditor({
    extensions: documentExtensions,
    content: documentForReport(report),
    shouldRerenderOnTransaction: false,
    onUpdate: changed,
    editorProps: {
      attributes: {
        class: 'report-document-canvas',
        role: 'textbox',
        'aria-label': '报告正文',
        'aria-multiline': 'true',
        spellcheck: 'false',
      },
    },
  });
  const mutation = useMutation({
    mutationFn: () =>
      saveReportDocument(
        report.id,
        {
          expected_version: report.current_version,
          title,
          document: editor!.getJSON() as components['schemas']['ReportDocument-Input'],
        },
        key.current,
      ),
    onSuccess: async () => {
      dirtyRef.current = false;
      setDirty(false);
      await Promise.all([
        client.invalidateQueries({ queryKey: ['report', report.id] }),
        client.invalidateQueries({ queryKey: ['reports'] }),
        client.invalidateQueries({ queryKey: ['workspace-summary'] }),
        client.invalidateQueries({ queryKey: ['project-reports', report.project_id] }),
      ]);
      saved();
    },
  });
  const blocker = useBlocker(() => dirtyRef.current || mutation.isPending);
  useBeforeUnload((event) => {
    if (dirtyRef.current || mutation.isPending) {
      event.preventDefault();
      event.returnValue = '';
    }
  });
  useEffect(() => {
    editor?.setEditable(!mutation.isPending, false);
  }, [editor, mutation.isPending]);
  const { mutate, isPending } = mutation;
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        if (dirtyRef.current && title.trim() && !isPending && editor) mutate();
      }
    };
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, [editor, isPending, mutate, title]);
  const showDiscard = discardOpen || blocker.state === 'blocked';
  return (
    <div className="report-document-editor">
      <div className="document-edit-bar">
        <div>
          <strong>编辑报告</strong>
          <span role="status">
            {isPending ? '正在保存…' : dirty ? '有未保存的修改' : '已载入保存的版本'}
          </span>
        </div>
        <div className="center-actions">
          <button
            type="button"
            className="outline-button"
            disabled={isPending}
            onClick={() => {
              if (dirty) setDiscardOpen(true);
              else close();
            }}
          >
            <X size={16} />
            取消
          </button>
          <button
            type="button"
            className="primary-button"
            disabled={!editor || !dirty || !title.trim() || isPending}
            onClick={() => mutation.mutate()}
          >
            <Save size={16} />
            {isPending ? '正在保存…' : '保存新版本'}
          </button>
        </div>
      </div>
      {editor && <DocumentToolbar editor={editor} disabled={isPending} />}
      {mutation.error && (
        <p role="alert" className="form-error document-save-error">
          {mutation.error.message}。当前修改仍保留在编辑器中。
        </p>
      )}
      <div className="report-document-layout">
        <article className="document-paper">
          <div className="document-paper-meta">
            <span>
              <FileText size={15} />
              研究报告
            </span>
            <span>基于 v{report.current_version} 编辑</span>
            <span>Ctrl / ⌘ + S 保存</span>
          </div>
          <DocumentTitle
            value={title}
            disabled={isPending}
            onChange={(value) => {
              setTitle(value);
              changed();
            }}
          />
          <EditorContent editor={editor} />
          {editor && (
            <footer className="document-paper-footer">
              <span>保存后生成新版本，历史版本可随时查看</span>
              <DocumentCount editor={editor} />
            </footer>
          )}
        </article>
        {editor && <DocumentOutline editor={editor} />}
      </div>
      {showDiscard && (
        <div className="document-dialog-overlay">
          <section
            role="dialog"
            aria-modal="true"
            aria-label="未保存的修改"
            className="document-dialog"
          >
            <h2>{isPending ? '报告正在保存' : '放弃未保存的修改？'}</h2>
            <p>
              {isPending
                ? '请等待保存结束后再离开。'
                : '离开后将丢失本次修改，已保存的版本不受影响。'}
            </p>
            <div className="center-actions">
              <button
                autoFocus
                type="button"
                className="outline-button"
                onClick={() => {
                  setDiscardOpen(false);
                  if (blocker.state === 'blocked') blocker.reset();
                }}
              >
                继续编辑
              </button>
              <button
                type="button"
                className="primary-button"
                disabled={isPending}
                onClick={() => {
                  dirtyRef.current = false;
                  setDirty(false);
                  if (blocker.state === 'blocked') blocker.proceed();
                  else close();
                }}
              >
                放弃修改
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
