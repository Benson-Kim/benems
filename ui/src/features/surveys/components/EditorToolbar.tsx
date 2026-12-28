import { useState, type ReactNode } from 'react'
import type { Editor } from '@tiptap/core'
import { useEditorState } from '@tiptap/react'
import { Bold, Heading2, Heading3, Italic, Link, List, ListOrdered } from 'lucide-react'
import { IconButton } from '@/components/ui/Button'
import { arrowNav } from '@/lib/arrowNav'

interface Tool {
  name: string
  keys: string
  icon: ReactNode
  isOn: (editor: Editor) => boolean
  run: (editor: Editor) => void
}

const TOOLS: readonly Tool[] = [
  { name: 'Heading', keys: 'Control+Alt+2', icon: <Heading2 />, isOn: (editor) => editor.isActive('heading', { level: 2 }), run: (editor) => editor.chain().toggleHeading({ level: 2 }).run() },
  { name: 'Smaller heading', keys: 'Control+Alt+3', icon: <Heading3 />, isOn: (editor) => editor.isActive('heading', { level: 3 }), run: (editor) => editor.chain().toggleHeading({ level: 3 }).run() },
  { name: 'Bold', keys: 'Control+B', icon: <Bold />, isOn: (editor) => editor.isActive('bold'), run: (editor) => editor.chain().toggleBold().run() },
  { name: 'Italic', keys: 'Control+I', icon: <Italic />, isOn: (editor) => editor.isActive('italic'), run: (editor) => editor.chain().toggleItalic().run() },
  { name: 'Bulleted list', keys: 'Control+Shift+8', icon: <List />, isOn: (editor) => editor.isActive('bulletList'), run: (editor) => editor.chain().toggleBulletList().run() },
  { name: 'Numbered list', keys: 'Control+Shift+7', icon: <ListOrdered />, isOn: (editor) => editor.isActive('orderedList'), run: (editor) => editor.chain().toggleOrderedList().run() },
]
const LINK = 'Link'

/** One stop for the Tab key. The arrow keys, Home and End move between the tools. */
export function EditorToolbar({ editor, onLink }: Readonly<{ editor: Editor; onLink: () => void }>) {
  const [stop, setStop] = useState(TOOLS[0].name)
  const active = useEditorState({ editor, selector: () => [...TOOLS.filter(({ isOn }) => isOn(editor)).map(({ name }) => name), ...(editor.isActive('link') ? [LINK] : [])] })

  const button = (name: string, keys: string, icon: ReactNode, run: () => void) => (
    <IconButton
      key={name}
      aria-label={name}
      aria-keyshortcuts={keys}
      aria-pressed={active.includes(name)}
      tabIndex={stop === name ? 0 : -1}
      className="aria-pressed:bg-action/10 aria-pressed:text-action"
      onFocus={() => setStop(name)}
      onMouseDown={(e) => e.preventDefault()}
      onClick={(e) => {
        run()
        // The mouse goes back to the text. A key press, which counts no clicks, stays among the tools
        if (e.detail && name !== LINK) editor.commands.focus()
      }}
    >
      {icon}
    </IconButton>
  )

  return (
    <div role="toolbar" aria-label="Formatting" onKeyDown={arrowNav} className="flex flex-wrap gap-0.5 border-b border-line p-1">
      {TOOLS.map(({ name, keys, icon, run }) => button(name, keys, icon, () => run(editor)))}
      {button(LINK, 'Control+K', <Link />, onLink)}
    </div>
  )
}
