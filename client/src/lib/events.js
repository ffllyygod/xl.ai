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

// The server sends a keep-alive every 15 seconds, so a longer silence means that the connection is gone.
const SILENCE = 20000

// Marks failures of the network itself, so that a mistake in our own code is never reported as one.
const LOST = Symbol('lost')
const reach = promise => promise.catch(error => {
  if (error instanceof TypeError) error[LOST] = true
  throw error
})

export async function ask(question, thread, onEvent, signal, { path = '/api/ask', token, sources, silence = SILENCE } = {}) {
  const line = new AbortController()
  const stop = () => line.abort()
  signal?.addEventListener('abort', stop)
  let timer
  const alive = () => {
    clearTimeout(timer)
    timer = setTimeout(stop, silence)
  }
  try {
    alive()
    const login = token ? { Authorization: `Bearer ${await token()}` } : {}
    const response = await reach(fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...login },
      body: JSON.stringify({ question, thread, sources }),
      signal: line.signal,
    }))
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
    while (!finished) {
      const { done, value } = await reach(reader.read())
      if (done) break
      alive()
      parse(value)
    }
    if (!finished) throw new Error('The connection closed before the answer was complete.')
  } catch (error) {
    if (!signal?.aborted && (line.signal.aborted || error[LOST])) {
      throw new Error('The connection was lost. Check your network.', { cause: error })
    }
    throw error
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', stop)
  }
}
