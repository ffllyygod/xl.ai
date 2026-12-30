// Helpers for showing how an answer was made.
export const seconds = value => value === null || value === undefined ? '' : value < .1 ? 'under 0.1 s' : `${value < 10 ? value.toFixed(1) : Math.round(value)} s`
export const whole = value => Math.round(value).toLocaleString('en-US')

// Who does each step. The model has two jobs, everything else is plain code.
export const WORKER = { database: 'Your database', plan: 'Model', search: 'Postgres', query: 'DuckDB', answer: 'Model', verify: 'Code' }

// Steps with their place on a common time axis, in percent, and the model calls made during each.
export function timeline({ seconds: total, spans, calls }) {
  const all = total || 1
  return spans.map((span, i) => {
    const during = calls.filter(call => call.step === i)
    const sum = kind => during.some(c => c[kind] !== null) ? during.reduce((n, c) => n + (c[kind] ?? 0), 0) : null
    return { ...span, left: span.start / all * 100, width: Math.max(.6, span.seconds / all * 100), failed: during.filter(c => c.error).length, input: sum('input'), output: sum('output') }
  })
}

export function described({ seconds: total, calls, input, output }) {
  const tokens = input === null ? '' : `, ${whole(input)} tokens read and ${whole(output)} written`
  return `${seconds(total)} in total. ${calls.length === 0 ? 'No model call' : `${calls.length} model ${calls.length === 1 ? 'call' : 'calls'}${tokens}`}.`
}
