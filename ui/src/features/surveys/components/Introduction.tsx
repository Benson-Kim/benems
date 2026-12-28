import type { Definition, TextBlock, TextList, TextRun } from '../api/types'
import { isAllowedLink } from '../model/richText'

function Words({ text, bold, italic, link }: Readonly<TextRun>) {
  let words = <>{text}</>
  if (italic) words = <em>{words}</em>
  if (bold) words = <strong>{words}</strong>
  if (!link || !isAllowedLink(link)) return words
  // A new tab, so that nobody leaves a survey they are answering
  return (
    <a href={link} target="_blank" rel="noopener noreferrer">
      {words}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  )
}

// Nothing here ever moves, so the place of each part is its key
const Line = ({ runs }: Readonly<{ runs: TextRun[] }>) => runs.map((run, index) => <Words key={index} {...run} />)

function ItemList({ ordered, start, items }: Readonly<TextList>) {
  const shown = items.map(({ runs, lists }, index) => (
    <li key={index}>
      <p>
        <Line runs={runs} />
      </p>
      {lists.map((inner, place) => (
        <ItemList key={place} {...inner} />
      ))}
    </li>
  ))
  return ordered ? <ol start={start}>{shown}</ol> : <ul>{shown}</ul>
}

function Block({ block }: Readonly<{ block: TextBlock }>) {
  if (block.kind === 'list') return <ItemList {...block} />
  const Tag = block.kind === 'paragraph' ? 'p' : block.level === 2 ? 'h2' : 'h3'
  return (
    <Tag>
      <Line runs={block.runs} />
    </Tag>
  )
}

/** The introduction as the people answering read it. */
export function Introduction({ text }: Readonly<{ text: Definition['introduction'] }>) {
  if (!text) return null
  if (typeof text === 'string') return <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{text}</p>
  return (
    <div className="formatted-text text-sm text-ink">
      {text.blocks.map((block, index) => (
        <Block key={index} block={block} />
      ))}
    </div>
  )
}
