import { Extension } from '@tiptap/core';
import StarterKit from '@tiptap/starter-kit';
import { Color, FontFamily, FontSize, TextStyle } from '@tiptap/extension-text-style';
import Highlight from '@tiptap/extension-highlight';
import TextAlign from '@tiptap/extension-text-align';
import { TableKit } from '@tiptap/extension-table';
import TaskList from '@tiptap/extension-task-list';
import TaskItem from '@tiptap/extension-task-item';

const SectionAnchor = Extension.create({
  name: 'sectionAnchor',
  addGlobalAttributes() {
    return [
      {
        types: ['heading'],
        attributes: {
          anchor: {
            default: null,
            parseHTML: (element) => (element.id.startsWith('report-section-') ? element.id : null),
            renderHTML: (attrs) =>
              typeof attrs.anchor === 'string' && /^report-section-[\w-]+$/.test(attrs.anchor)
                ? { id: attrs.anchor }
                : {},
          },
        },
      },
    ];
  },
});

export const documentExtensions = [
  StarterKit.configure({
    heading: { levels: [1, 2, 3] },
    link: {
      openOnClick: false,
      autolink: true,
      HTMLAttributes: {
        target: '_blank',
        rel: 'noopener noreferrer nofollow',
        class: null,
      },
    },
  }),
  TextStyle,
  Color,
  FontFamily,
  FontSize,
  Highlight.configure({ multicolor: true }),
  TextAlign.configure({ types: ['heading', 'paragraph'] }),
  TableKit.configure({ table: { resizable: true, renderWrapper: true } }),
  TaskList,
  TaskItem.configure({ nested: true, HTMLAttributes: { 'data-type': 'taskItem' } }),
  SectionAnchor,
];
