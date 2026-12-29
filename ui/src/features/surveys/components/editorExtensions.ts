import { Extension, wrappingInputRule } from '@tiptap/core'
import { ListItem, OrderedList } from '@tiptap/extension-list'
import { Fragment, Slice, type Node, type ResolvedPos } from '@tiptap/pm/model'
import { Plugin, PluginKey, TextSelection, type EditorState, type Transaction } from '@tiptap/pm/state'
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

const isList = (node: Node): boolean => node.type.name === 'bulletList' || node.type.name === 'orderedList'
const isInItem = ($place: ResolvedPos): boolean => $place.depth > 1 && $place.node(-1).type.name === 'listItem'

const childrenOf = (node: Node | Fragment): Node[] => {
  const children: Node[] = []
  node.forEach((child) => children.push(child))
  return children
}

/**
 * What was selected, without the lists and items around it that have no selected words of their own. The items that
 * follow join the list of the first one, and words from a single item are words, not a list.
 */
export function copied(slice: Slice): Slice {
  const { content, openStart, openEnd } = slice
  const list = content.firstChild
  const item = list && isList(list) ? list.firstChild : null
  if (!list || !item?.firstChild) return slice
  const isWhole = content.childCount === 1 && list.childCount === 1
  const outside = isWhole ? openEnd - 2 : openEnd
  if (isList(item.firstChild)) {
    const items = [...childrenOf(item).flatMap(childrenOf), ...childrenOf(list).slice(1)]
    return copied(new Slice(content.replaceChild(0, item.firstChild.copy(Fragment.from(items))), openStart - 2, outside))
  }
  return isWhole && item.childCount === 1 && openStart > 2 && openEnd > 2 ? new Slice(item.content, openStart - 2, outside) : slice
}

/** Each line with words as an item of one list. Lists inside the items are kept, or put on the same level when `isFlat`. */
function asItems(content: Fragment, isFlat: boolean): Node[] {
  return childrenOf(content).flatMap((node) => {
    const { paragraph, listItem } = node.type.schema.nodes
    if (node.isTextblock) return node.content.size ? [listItem.create(null, paragraph.create(null, node.content))] : []
    return isList(node) && !isFlat ? childrenOf(node) : asItems(node.content, isFlat)
  })
}

/** The ways in which `slice` can go in at a place, the best first. In a list it arrives as items of that list. */
function waysIn({ content, openStart, openEnd }: Slice, $place: ResolvedPos): Slice[] {
  if (isInItem($place)) return [false, true].map((isFlat) => Slice.maxOpen(Fragment.from(asItems(content, isFlat))))
  // Closed at its start, a list keeps its first bullet instead of running on from the words before it
  return [new Slice(content, content.child(0).isTextblock ? openStart : 0, openEnd)]
}

/** The change that puts in what was copied, or null when an introduction cannot hold the result. */
export function pasted(state: EditorState, written: string): Transaction | null {
  try {
    const slice = Slice.fromJSON(state.schema, JSON.parse(written))
    if (!slice.size) return null
    for (const way of waysIn(slice, state.selection.$from)) {
      const change = state.tr.replaceSelection(way)
      change.doc.check()
      if (depthOf(change.doc) <= LIMITS.listDepth) return change
    }
  } catch {
    // Not something this editor copied
  }
  return null
}

/** Plain text as it arrives at a place: in a list each line is an item of that list, elsewhere a paragraph. */
export function linesPasted(text: string, $place: ResolvedPos): Slice {
  const { paragraph } = $place.doc.type.schema.nodes
  const lines = text.replace(/^[\r\n]+|[\r\n]+$/g, '').split(/[\r\n]+/)
  const words = Fragment.from(lines.map((line) => paragraph.create(null, line ? paragraph.schema.text(line, $place.marks()) : null)))
  return Slice.maxOpen(isInItem($place) ? Fragment.from(asItems(words, true)) : words)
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
  event.clipboardData.setData(OWN_FORMAT, JSON.stringify(copied(slice).toJSON()))
  if (event.type === 'cut' && view.editable) view.dispatch(tr.deleteSelection().scrollIntoView())
  return true
}

function insert(view: EditorView, data: DataTransfer | null): void {
  if (!data || !view.editable) return
  const own = data.getData(OWN_FORMAT)
  const change = own ? pasted(view.state, own) : null
  if (change) view.dispatch(change.scrollIntoView())
  else if (data.getData('text/plain')) view.pasteText(data.getData('text/plain'))
}

const Clipboard = Extension.create({
  name: 'clipboard',
  addProseMirrorPlugins: () => [
    new Plugin({
      props: {
        clipboardTextParser: linesPasted,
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
  return inner + (isList(node) ? 1 : 0)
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

const NumberedList = OrderedList.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      start: {
        default: 1,
        validate: (start: unknown) => {
          if (!Number.isInteger(start) || Number(start) < 1 || Number(start) > LIMITS.listStart) throw new RangeError('A list cannot start there.')
        },
      },
    }
  },
  // A year at the start of a line is no list, and its number could not be saved
  addInputRules() {
    return [
      wrappingInputRule({
        find: /^([1-9]\d{0,2})\.\s$/,
        type: this.type,
        getAttributes: ([, start]) => ({ start: Number(start) }),
        joinPredicate: ([, next], { childCount, attrs }) => childCount + Number(attrs.start) === Number(next),
      }),
    ]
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
    orderedList: false,
    strike: false,
    trailingNode: false,
    underline: false,
    heading: { levels: [2, 3] },
    link: { openOnClick: false, defaultProtocol: 'https', isAllowedUri: (address: unknown) => typeof address === 'string' && linkFrom(address) !== null },
  }),
  Item,
  NumberedList,
  ListDepth,
  FigureChips,
  Clipboard,
]
