import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { useKeyedIdempotency } from './idempotency'

type Keyed = ReturnType<typeof useKeyedIdempotency>

function Probe({ onRender }: Readonly<{ onRender: (keyed: Keyed) => void }>) {
  onRender(useKeyedIdempotency())
  return null
}

function keyedSender(): Keyed {
  const rendered: Keyed[] = []
  renderToStaticMarkup(<Probe onRender={(keyed) => rendered.push(keyed)} />)
  return rendered[0]
}

describe('sendOnce', () => {
  it('repeats the key while the same submission is retried and takes a new one after it succeeds', async () => {
    const { sendOnce } = keyedSender()
    const keys: string[] = []
    const send = (fails: boolean) => (key: string) => {
      keys.push(key)
      return fails ? Promise.reject(new Error('offline')) : Promise.resolve('saved')
    }
    await expect(sendOnce(['save', 'a'], send(true))).rejects.toThrow('offline')
    await expect(sendOnce(['save', 'a'], send(false))).resolves.toBe('saved')
    await sendOnce(['save', 'a'], send(false))
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).not.toBe(keys[0])
  })

  it('takes another key when what is sent changes', async () => {
    const { sendOnce } = keyedSender()
    const keys = new Set<string>()
    const refuse = (key: string) => {
      keys.add(key)
      return Promise.reject(new Error('refused'))
    }
    await expect(sendOnce(['save', { name: 'Amina' }], refuse)).rejects.toThrow()
    await expect(sendOnce(['save', { name: 'Aminah' }], refuse)).rejects.toThrow()
    expect(keys.size).toBe(2)
  })
})
