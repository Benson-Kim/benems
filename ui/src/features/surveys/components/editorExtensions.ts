import { Extension } from '@tiptap/core'
import { ListItem } from '@tiptap/extension-list'
import { Slice, type Node, type Schema } from '@tiptap/pm/model'
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet, type EditorView } from '@tiptap/pm/view'
import StarterKit from '@tiptap/starter-kit'
import { LIMITS } from '../model/enums'
import { mentionsIn } from '../model/figures'
import { linkFrom } from '../model/richText'

// --- Figures

interface Shown {
  names: ReadonlySet<string>
  chips: DecorationSet
}

const figureChips = new PluginKey<Shown>('figureChips')

export function chipsIn(doc: Node, names: ReadonlySet<string>): DecorationSet {
  const chips: Decoration[] = []
  doc.descendants((node, at) => {
    if (!node.isTextblock) return true
    // Read across formatting, as the figures are filled in. A line break takes one place in both
    const line = node.textBetween(0, node.content.size, undefined, '\n')
    for (const { name, from, to } of mentionsIn(line)) if (names.has(name)) chips.push(Decoration.inline(at + 1 + from, at + 1 + to, { class: 'figure-chip' }))
    return false
  })
  return DecorationSet.create(doc, chips)
}

/** Tells the editor which names stand for a figure. The text itself stays as it is. */
export const showFigures = (view: EditorView, names: ReadonlySet<string>): void => view.dispatch(view.state.tr.setMeta(figureChips, names))

const FigureChips = Extension.create({
  name: 'figureChips',
  addProseMirrorPlugins: () => [
    new Plugin<Shown>({
      key: figureChips,
      state: {
        init: () => ({ names: new Set(), chips: DecorationSet.empty }),
        apply: (change, shown) => {
          const names = (change.getMeta(figureChips) as ReadonlySet<string> | undefined) ?? shown.names
          return change.docChanged || names !== shown.names ? { names, chips: chipsIn(change.doc, names) } : shown
        },
      },
      props: { decorations: (state) => figureChips.getState(state)?.chips },
    }),
  ],
})

// --- Copying and pasting

/** Formatting travels in a form of its own, because the page's security policy lets no HTML in. */
const OWN_FORMAT = 'application/x-benems-text'

function sliceFrom(schema: Schema, written: string): Slice | null {
  try {
    const slice = Slice.fromJSON(schema, JSON.parse(written))
    slice.content.forEach((node) => node.check())
    return slice
  } catch {
    return null
  }
}

function copy(view: EditorView, event: ClipboardEvent): boolean {
  const { selection, tr } = view.state
  if (selection.empty || !event.clipboardData) return false
  event.preventDefault()
  const slice = selection.content()
  const { dom, text } = view.serializeForClipboard(slice)
  event.clipboardData.clearData()
  event.clipboardData.setData('text/html', dom.innerHTML)
  event.clipboardData.setData('text/plain', text)
  event.clipboardData.setData(OWN_FORMAT, JSON.stringify(slice.toJSON()))
  if (event.type === 'cut' && view.editable) view.dispatch(tr.deleteSelection().scrollIntoView())
  return true
}

function insert(view: EditorView, data: DataTransfer | null): void {
  if (!data || !view.editable) return
  const own = data.getData(OWN_FORMAT)
  const slice = own ? sliceFrom(view.state.schema, own) : null
  if (slice) view.dispatch(view.state.tr.replaceSelection(slice).scrollIntoView())
  else if (data.getData('text/plain')) view.pasteText(data.getData('text/plain'))
}

const Clipboard = Extension.create({
  name: 'clipboard',
  addProseMirrorPlugins: () => [
    new Plugin({
      props: {
        // Before the library's own handlers, which would read HTML and be stopped by the policy
        handleDOMEvents: {
          copy,
          cut: copy,
          paste: (view, event) => {
            event.preventDefault()
            insert(view, event.clipboardData)
            return true
          },
          drop: (view, event) => {
            // Text moved within the editor never leaves it as HTML
            if (view.dragging) return false
            event.preventDefault()
            const place = view.posAtCoords({ left: event.clientX, top: event.clientY })
            if (place) view.dispatch(view.state.tr.setSelection(TextSelection.near(view.state.doc.resolve(place.pos))))
            insert(view, event.dataTransfer)
            view.focus()
            return true
          },
        },
      },
    }),
  ],
})

// --- Lists

const depthOf = (node: Node): number => {
  let inner = 0
  node.forEach((child) => {
    inner = Math.max(inner, depthOf(child))
  })
  return inner + (node.type.name === 'bulletList' || node.type.name === 'orderedList' ? 1 : 0)
}

const ListDepth = Extension.create({
  name: 'listDepth',
  addProseMirrorPlugins: () => [new Plugin({ filterTransaction: (change) => !change.docChanged || depthOf(change.doc) <= LIMITS.listDepth })],
})

const Item = ListItem.extend({
  content: 'paragraph (bulletList | orderedList)*',
  addKeyboardShortcuts() {
    return {
      ...this.parent?.(),
      // Tab leaves the text when an item can go no deeper, so that the keyboard is never stuck in a list
      Tab: () => {
        const { doc } = this.editor.state
        this.editor.commands.sinkListItem(this.name)
        return this.editor.state.doc !== doc
      },
    }
  },
})

/** Only what a saved introduction can hold, so that nothing disappears on saving. */
export const editorExtensions = [
  StarterKit.configure({
    blockquote: false,
    code: false,
    codeBlock: false,
    dropcursor: false,
    gapcursor: false,
    horizontalRule: false,
    listItem: false,
    strike: false,
    trailingNode: false,
    underline: false,
    heading: { levels: [2, 3] },
    link: { openOnClick: false, defaultProtocol: 'https', isAllowedUri: (address) => linkFrom(address) !== null },
  }),
  Item,
  ListDepth,
  FigureChips,
  Clipboard,
]
