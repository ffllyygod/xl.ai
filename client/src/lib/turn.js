// One question and everything that arrived for it so far.
export const begin = (id, question, extra) => ({ id, question, text: '', sent: [], steps: [], running: true, step: 'Sending the question', ...extra })

export function apply(turn, event) {
  switch (event.type) {
    case 'step': return { ...turn, step: event.label, steps: [...turn.steps, event.label] }
    case 'sql': return { ...turn, sql: event.sql }
    case 'rows': return { ...turn, result: event }
    case 'token': return { ...turn, text: turn.text + event.text }
    case 'passages': return { ...turn, pages: event.passages }
    case 'restart': return { ...turn, text: '' }
    case 'checked': return { ...turn, problems: event.problems }
    case 'note': return { ...turn, note: event.text }
    case 'sent': return { ...turn, sent: [...turn.sent, event] }
    case 'definitions': return { ...turn, definitions: event.used }
    case 'saved': return { ...turn, savedAt: event.at }
    case 'trace': return { ...turn, trace: event }
    case 'recipe': return { ...turn, recipe: event }
    case 'done': return { ...turn, running: false, outcome: event.status, mode: event.mode }
    case 'error': return { ...turn, running: false, error: event.message }
    default: return turn
  }
}
