// Helpers for showing how an answer was made.
export const seconds = value => value === null || value === undefined ? '' : value < .1 ? 'under 0.1 s' : `${value < 10 ? value.toFixed(1) : Math.round(value)} s`
// Two digits that count, because one answer costs a fraction of a cent.
export const money = value => `$${value === 0 ? 0 : value >= .1 ? value.toFixed(2) : value.toPrecision(2)}`
export const whole = value => Math.round(value).toLocaleString('en-US')

// Who does each step. The model has two jobs, everything else is plain code.
export const WORKER = { database: 'Your database', plan: 'Model', search: 'Postgres', query: 'DuckDB', answer: 'Model', verify: 'Code' }

// Steps with their place on a common time axis, in percent, and the model calls made during each.
export function timeline({ seconds: total, spans, calls }) {
  const all = total || 1
  return spans.map((span, i) => {
    const during = calls.filter(call => call.step === i)
    const sum = kind => during.some(c => c[kind] != null) ? during.reduce((n, c) => n + (c[kind] ?? 0), 0) : null
    return { ...span, left: span.start / all * 100, width: Math.max(.6, span.seconds / all * 100), failed: during.filter(c => c.error).length, input: sum('input'), output: sum('output'), cached: sum('cached'), cost: sum('cost') }
  })
}

// A monthly plan can make a call cheaper than its list price. Small differences between providers are not worth a word.
export const cheaper = ({ cost, list }) => cost != null && list != null && cost < list * .9

// The models that answered, without the name of their maker.
export const called = ({ calls }) => [...new Set(calls.filter(c => !c.error).map(c => c.model.split('/').pop()))]

export function described({ calls, input, output }) {
  const tokens = input === null ? '' : `, ${whole(input)} tokens read and ${whole(output)} written`
  return `${calls.length === 0 ? 'No model call' : `${calls.length} model ${calls.length === 1 ? 'call' : 'calls'}${tokens}`}.`
}
