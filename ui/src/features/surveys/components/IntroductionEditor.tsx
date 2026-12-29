import { useEffect, useId, useState } from 'react'
import { EditorContent, useEditor } from '@tiptap/react'
import { labelClass } from '@/lib/formStyles'
import type { Definition } from '../api/types'
import { useFigures } from '../hooks/queries'
import { fromEditor, toEditor } from '../model/editorDocument'
import { LIMITS } from '../model/enums'
import { lengthOf } from '../model/richText'
import { editorExtensions, showFigures } from './editorExtensions'
import { EditorToolbar } from './EditorToolbar'
import { FigureSelect } from './FigureSelect'
import { LinkModal } from './LinkModal'

type Introduction = Definition['introduction']

interface Props {
  /** Read once, when the editor opens. */
  value: Introduction
  onChange: (value: Introduction) => void
}

export default function IntroductionEditor({ value, onChange }: Readonly<Props>) {
  const labelId = useId()
  const countId = useId()
  const { data: figures } = useFigures()
  const [content] = useState(() => toEditor(value))
  const [linked, setLinked] = useState<string | null>(null)
  const askForLink = () => setLinked(String(editor.getAttributes('link').href ?? ''))
  const editor = useEditor({
    extensions: editorExtensions,
    content,
    // The page's security policy refuses added style tags. The styles are in index.css
    injectCSS: false,
    editorProps: {
      attributes: {
        role: 'textbox',
        'aria-multiline': 'true',
        'aria-labelledby': labelId,
        'aria-describedby': countId,
        class: 'formatted-text min-h-24 px-3 py-2 text-sm text-ink outline-none',
      },
      handleKeyDown: (_, event) => {
        if (event.key.toLowerCase() !== 'k' || !(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey) return false
        event.preventDefault()
        askForLink()
        return true
      },
    },
    onUpdate: ({ editor: changed }) => onChange(fromEditor(changed.getJSON())),
  })

  useEffect(() => {
    showFigures(editor.view, new Set(figures?.map(({ key }) => key)))
  }, [editor, figures])

  const setLink = (href: string) => {
    setLinked(null)
    const chain = editor.chain().focus()
    if (linked || !editor.state.selection.empty) chain.extendMarkRange('link').setLink({ href }).run()
    else chain.insertContent({ type: 'text', text: href.replace(/^mailto:/i, ''), marks: [{ type: 'link', attrs: { href } }] }).run()
  }

  const used = lengthOf(value)
  return (
    <div className="space-y-2">
      <div className="space-y-1.5">
        <span id={labelId} className={labelClass}>
          Introduction
        </span>
        <div className="rounded-lg border border-line bg-surface transition-[border-color,box-shadow] has-[.ProseMirror:focus]:border-action has-[.ProseMirror:focus]:ring-2 has-[.ProseMirror:focus]:ring-action/15">
          <EditorToolbar editor={editor} onLink={askForLink} />
          <EditorContent editor={editor} />
        </div>
        <p id={countId} className={`text-xs ${used > LIMITS.statement ? 'text-danger' : 'text-ink-soft'}`}>
          {used.toLocaleString('en')} of {LIMITS.statement.toLocaleString('en')} characters{used > LIMITS.statement && '. Shorten the introduction before saving.'}
        </p>
      </div>
      <FigureSelect to="the introduction" onAdd={(text) => editor.chain().focus().insertContent({ type: 'text', text }).run()} />
      {linked !== null && (
        <LinkModal
          address={linked}
          onClose={() => setLinked(null)}
          onSet={setLink}
          onRemove={() => {
            setLinked(null)
            editor.chain().focus().extendMarkRange('link').unsetLink().run()
          }}
        />
      )}
    </div>
  )
}
