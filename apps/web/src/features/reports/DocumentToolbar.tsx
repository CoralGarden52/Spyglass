import { useState, type ReactNode } from 'react';
import { useEditorState, type Editor } from '@tiptap/react';
import {
  Bold,
  Italic,
  Underline,
  Strikethrough,
  Undo2,
  Redo2,
  List,
  ListOrdered,
  ListTodo,
  AlignLeft,
  AlignCenter,
  AlignRight,
  Quote,
  Code2,
  Link2,
  Unlink,
  Table2,
  Highlighter,
  Palette,
  RemoveFormatting,
  Minus,
} from 'lucide-react';

const textColors = [
  ['#24362e', '默认'],
  ['#6b7280', '灰色'],
  ['#dc2626', '红色'],
  ['#d97706', '橙色'],
  ['#187f5a', '绿色'],
  ['#2563eb', '蓝色'],
  ['#9333ea', '紫色'],
] as const;
const highlightColors = [
  ['#fff1a8', '浅黄'],
  ['#dcfce7', '浅绿'],
  ['#dbeafe', '浅蓝'],
  ['#fce7f3', '浅粉'],
  ['#f3e8ff', '浅紫'],
] as const;

interface ToolProps {
  label: string;
  children: ReactNode;
  onClick: () => void;
  active?: boolean;
  disabled?: boolean;
}
function Tool({ label, children, onClick, active = false, disabled = false }: ToolProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={active}
      disabled={disabled}
      className={`document-tool ${active ? 'active' : ''}`}
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

export function DocumentToolbar({ editor, disabled }: { editor: Editor; disabled: boolean }) {
  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive('bold'),
      italic: e.isActive('italic'),
      underline: e.isActive('underline'),
      strike: e.isActive('strike'),
      bullet: e.isActive('bulletList'),
      ordered: e.isActive('orderedList'),
      task: e.isActive('taskList'),
      quote: e.isActive('blockquote'),
      code: e.isActive('codeBlock'),
      highlight: e.isActive('highlight'),
      link: e.isActive('link'),
      table: e.isActive('table'),
      left: e.isActive({ textAlign: 'left' }),
      center: e.isActive({ textAlign: 'center' }),
      right: e.isActive({ textAlign: 'right' }),
      undo: e.can().undo(),
      redo: e.can().redo(),
      heading: [1, 2, 3].find((level) => e.isActive('heading', { level })) ?? 0,
      font: String(e.getAttributes('textStyle').fontFamily ?? ''),
      size: String(e.getAttributes('textStyle').fontSize ?? ''),
      color: String(e.getAttributes('textStyle').color ?? '#24362e'),
      highlightColor: String(e.getAttributes('highlight').color ?? '#fff1a8'),
    }),
  });
  const [linkOpen, setLinkOpen] = useState(false);
  const [link, setLink] = useState('');
  const [linkError, setLinkError] = useState('');
  function applyLink() {
    const address = link.trim();
    if (!/^(https?:\/\/[^\s]+|mailto:[^\s]+|#(?:evidence|report-section)-[\w-]+)$/i.test(address)) {
      setLinkError('请输入 https://、http:// 或 mailto: 链接');
      return;
    }
    editor.chain().focus().extendMarkRange('link').setLink({ href: address }).run();
    setLinkOpen(false);
  }
  return (
    <>
      <fieldset className="document-toolbar" disabled={disabled} aria-label="文档编辑工具">
        <div className="document-tool-group">
          <Tool
            label="撤销"
            disabled={!state.undo}
            onClick={() => editor.chain().focus().undo().run()}
          >
            <Undo2 size={17} />
          </Tool>
          <Tool
            label="重做"
            disabled={!state.redo}
            onClick={() => editor.chain().focus().redo().run()}
          >
            <Redo2 size={17} />
          </Tool>
        </div>
        <div className="document-tool-group">
          <select
            aria-label="段落样式"
            value={state.heading}
            onChange={(event) => {
              const level = Number(event.target.value);
              if (level)
                editor
                  .chain()
                  .focus()
                  .setHeading({ level: level as 1 | 2 | 3 })
                  .run();
              else editor.chain().focus().setParagraph().run();
            }}
          >
            <option value="0">正文</option>
            <option value="1">标题 1</option>
            <option value="2">标题 2</option>
            <option value="3">标题 3</option>
          </select>
          <select
            aria-label="字体"
            value={state.font}
            onChange={(event) => {
              if (event.target.value)
                editor.chain().focus().setFontFamily(event.target.value).run();
              else editor.chain().focus().unsetFontFamily().run();
            }}
          >
            <option value="">默认字体</option>
            <option value="Microsoft YaHei">微软雅黑</option>
            <option value="SimSun">宋体</option>
            <option value="Arial">Arial</option>
            <option value="Georgia">Georgia</option>
            <option value="monospace">等宽字体</option>
          </select>
          <select
            aria-label="字号"
            value={state.size}
            onChange={(event) => {
              if (event.target.value) editor.chain().focus().setFontSize(event.target.value).run();
              else editor.chain().focus().unsetFontSize().run();
            }}
          >
            <option value="">默认字号</option>
            {[12, 14, 16, 18, 20, 24, 28, 32].map((size) => (
              <option key={size} value={`${size}px`}>
                {size}
              </option>
            ))}
          </select>
        </div>
        <div className="document-tool-group">
          <Tool
            label="加粗"
            active={state.bold}
            onClick={() => editor.chain().focus().toggleBold().run()}
          >
            <Bold size={17} />
          </Tool>
          <Tool
            label="斜体"
            active={state.italic}
            onClick={() => editor.chain().focus().toggleItalic().run()}
          >
            <Italic size={17} />
          </Tool>
          <Tool
            label="下划线"
            active={state.underline}
            onClick={() => editor.chain().focus().toggleUnderline().run()}
          >
            <Underline size={17} />
          </Tool>
          <Tool
            label="删除线"
            active={state.strike}
            onClick={() => editor.chain().focus().toggleStrike().run()}
          >
            <Strikethrough size={17} />
          </Tool>
          <label className="document-color-select" title="文字颜色">
            <Palette size={17} />
            <select
              aria-label="文字颜色"
              value={state.color}
              onChange={(event) => editor.chain().focus().setColor(event.target.value).run()}
            >
              {!textColors.some(([color]) => color === state.color) && (
                <option value={state.color}>当前颜色</option>
              )}
              {textColors.map(([color, name]) => (
                <option key={color} value={color}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <Tool
            label="高亮"
            active={state.highlight}
            onClick={() =>
              editor.chain().focus().toggleHighlight({ color: state.highlightColor }).run()
            }
          >
            <Highlighter size={17} />
          </Tool>
          <label className="document-color-select" title="高亮颜色">
            <span className="highlight-color-swatch" style={{ background: state.highlightColor }} />
            <select
              aria-label="高亮颜色"
              value={state.highlight ? state.highlightColor : ''}
              onChange={(event) => {
                if (event.target.value)
                  editor.chain().focus().setHighlight({ color: event.target.value }).run();
                else editor.chain().focus().unsetHighlight().run();
              }}
            >
              <option value="">无高亮</option>
              {state.highlight &&
                !highlightColors.some(([color]) => color === state.highlightColor) && (
                  <option value={state.highlightColor}>当前颜色</option>
                )}
              {highlightColors.map(([color, name]) => (
                <option key={color} value={color}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="document-tool-group">
          <Tool
            label="无序列表"
            active={state.bullet}
            onClick={() => editor.chain().focus().toggleBulletList().run()}
          >
            <List size={17} />
          </Tool>
          <Tool
            label="有序列表"
            active={state.ordered}
            onClick={() => editor.chain().focus().toggleOrderedList().run()}
          >
            <ListOrdered size={17} />
          </Tool>
          <Tool
            label="待办列表"
            active={state.task}
            onClick={() => editor.chain().focus().toggleTaskList().run()}
          >
            <ListTodo size={17} />
          </Tool>
          <Tool
            label="左对齐"
            active={state.left}
            onClick={() => editor.chain().focus().setTextAlign('left').run()}
          >
            <AlignLeft size={17} />
          </Tool>
          <Tool
            label="居中对齐"
            active={state.center}
            onClick={() => editor.chain().focus().setTextAlign('center').run()}
          >
            <AlignCenter size={17} />
          </Tool>
          <Tool
            label="右对齐"
            active={state.right}
            onClick={() => editor.chain().focus().setTextAlign('right').run()}
          >
            <AlignRight size={17} />
          </Tool>
        </div>
        <div className="document-tool-group">
          <Tool
            label="引用"
            active={state.quote}
            onClick={() => editor.chain().focus().toggleBlockquote().run()}
          >
            <Quote size={17} />
          </Tool>
          <Tool
            label="代码块"
            active={state.code}
            onClick={() => editor.chain().focus().toggleCodeBlock().run()}
          >
            <Code2 size={17} />
          </Tool>
          <Tool
            label="添加链接"
            active={state.link}
            onClick={() => {
              setLink(String(editor.getAttributes('link').href ?? ''));
              setLinkError('');
              setLinkOpen(true);
            }}
          >
            <Link2 size={17} />
          </Tool>
          <Tool
            label="移除链接"
            disabled={!state.link}
            onClick={() => editor.chain().focus().unsetLink().run()}
          >
            <Unlink size={17} />
          </Tool>
          <Tool
            label="插入表格"
            onClick={() =>
              editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
            }
          >
            <Table2 size={17} />
          </Tool>
          <Tool label="分割线" onClick={() => editor.chain().focus().setHorizontalRule().run()}>
            <Minus size={17} />
          </Tool>
          <Tool
            label="清除格式"
            onClick={() => editor.chain().focus().unsetAllMarks().clearNodes().run()}
          >
            <RemoveFormatting size={17} />
          </Tool>
        </div>
        {state.table && (
          <div className="document-tool-group table-actions" aria-label="表格操作">
            <button type="button" onClick={() => editor.chain().focus().addRowAfter().run()}>
              添加行
            </button>
            <button type="button" onClick={() => editor.chain().focus().addColumnAfter().run()}>
              添加列
            </button>
            <button type="button" onClick={() => editor.chain().focus().deleteRow().run()}>
              删除行
            </button>
            <button type="button" onClick={() => editor.chain().focus().deleteColumn().run()}>
              删除列
            </button>
            <button
              type="button"
              onClick={() => editor.chain().focus().mergeCells().run()}
              disabled={!editor.can().mergeCells()}
            >
              合并单元格
            </button>
            <button
              type="button"
              onClick={() => editor.chain().focus().splitCell().run()}
              disabled={!editor.can().splitCell()}
            >
              拆分单元格
            </button>
            <button type="button" onClick={() => editor.chain().focus().deleteTable().run()}>
              删除表格
            </button>
          </div>
        )}
      </fieldset>
      {linkOpen && (
        <div className="document-dialog-overlay">
          <section
            role="dialog"
            aria-modal="true"
            aria-label="添加链接"
            className="document-dialog"
            onKeyDown={(event) => {
              if (event.key === 'Escape') setLinkOpen(false);
            }}
          >
            <h2>添加链接</h2>
            <label>
              链接地址
              <input
                autoFocus
                type="url"
                value={link}
                onChange={(event) => setLink(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault();
                    applyLink();
                  }
                }}
                placeholder="https://"
              />
            </label>
            {linkError && (
              <p role="alert" className="form-error">
                {linkError}
              </p>
            )}
            <div className="center-actions">
              <button type="button" className="outline-button" onClick={() => setLinkOpen(false)}>
                取消
              </button>
              <button type="button" className="primary-button" onClick={applyLink}>
                确认链接
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
