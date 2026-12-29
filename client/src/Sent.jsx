import { readable, summary } from './lib/sent'

export default function Sent({ calls }) {
  return <div className="files sent" tabIndex={0} role="region" aria-label="Sent to the model">
    <p className="lead">Everything the language model received for this answer, word for word. The query itself ran here, over every row.</p>
    {calls.map((call, i) => {
      const { title, lines } = summary(call)
      return <section key={i}>
        <h3>{title}</h3>
        <ul>{lines.map(line => <li key={line}>{line}</li>)}</ul>
        <details><summary>Exact text</summary>{call.messages.map((text, k) => <pre key={k} tabIndex={0}>{readable(text)}</pre>)}</details>
      </section>
    })}
  </div>
}
