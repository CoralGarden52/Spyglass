import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { Editor } from '@tiptap/react';
import { TextSelection } from '@tiptap/pm/state';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { MessageSquareQuote } from 'lucide-react';
import { QuestionDialog } from './QuestionDialog';

export function ReportQuestionSelection({
  editor,
  threadId,
}: {
  editor: Editor;
  threadId: string;
}) {
  const [selection, setSelection] = useState<{
    text: string;
    to: number;
    position: { left: number; top: number };
  } | null>(null);
  const [quote, setQuote] = useState<{ text: string; truncated: boolean } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const reducedMotion = useReducedMotion();
  useEffect(() => {
    function locate() {
      const rect = editor.view.coordsAtPos(editor.state.selection.head);
      return {
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 244)),
        top: Math.max(
          8,
          Math.min(rect.top >= 60 ? rect.top - 52 : rect.bottom + 8, window.innerHeight - 52),
        ),
      };
    }
    const update = () => {
      const { selection: selected, doc } = editor.state;
      const text =
        selected instanceof TextSelection && !selected.empty
          ? doc.textBetween(selected.from, selected.to, '\n').trim()
          : '';
      setSelection(text ? { text, to: selected.to, position: locate() } : null);
    };
    const reposition = () =>
      setSelection((current) => current && { ...current, position: locate() });
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !button.current?.contains(event.target))
        setSelection(null);
    };
    const dismissOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelection(null);
    };
    editor.on('selectionUpdate', update);
    window.addEventListener('scroll', reposition, true);
    window.addEventListener('resize', reposition);
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', dismissOnEscape);
    return () => {
      editor.off('selectionUpdate', update);
      window.removeEventListener('scroll', reposition, true);
      window.removeEventListener('resize', reposition);
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', dismissOnEscape);
    };
  }, [editor]);
  return (
    <>
      {createPortal(
        <AnimatePresence>
          {selection && !quote && (
            <motion.button
              key="quote-selection"
              ref={button}
              type="button"
              className="primary-button report-quote-button"
              style={selection.position}
              initial={{ opacity: 0, y: reducedMotion ? 0 : 4 }}
              animate={{ opacity: 1, y: 0 }}
              whileTap={{ scale: reducedMotion ? 1 : 0.98 }}
              exit={{ opacity: 0, y: reducedMotion ? 0 : 4 }}
              transition={{ duration: reducedMotion ? 0 : 0.12 }}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                const characters = Array.from(selection.text);
                setQuote({
                  text: characters.slice(0, 4000).join(''),
                  truncated: characters.length > 4000,
                });
                setSelection(null);
                editor.commands.setTextSelection(selection.to);
              }}
            >
              <MessageSquareQuote size={16} />
              引用到消息对话框
            </motion.button>
          )}
        </AnimatePresence>,
        document.body,
      )}
      <AnimatePresence>
        {quote && (
          <QuestionDialog
            threadId={threadId}
            quotedText={quote.text}
            truncated={quote.truncated}
            onClose={() => setQuote(null)}
          />
        )}
      </AnimatePresence>
    </>
  );
}
