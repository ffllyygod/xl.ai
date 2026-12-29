// Parse server-sent events from text chunks that may split anywhere.
export function createEventParser(onEvent) {
  let buffer = ''
  return chunk => {
    buffer += chunk
    const blocks = buffer.split(/\r?\n\r?\n/)
    buffer = blocks.pop()
    for (const block of blocks) {
      const data = block.split(/\r?\n/).filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart())
      if (data.length) onEvent(JSON.parse(data.join('\n')))
    }
  }
}

export async function ask(question, thread, onEvent, signal) {
  const response = await fetch('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, thread }),
    signal,
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : 'The question could not be sent. Check it and try again.')
  }
  let finished = false
  const parse = createEventParser(event => {
    finished = finished || event.type === 'done' || event.type === 'error'
    onEvent(event)
  })
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    parse(value)
  }
  if (!finished) throw new Error('The connection closed before the answer was complete. Ask again.')
}
