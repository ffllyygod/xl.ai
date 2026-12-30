import measured from '../lib/measured.json'

const REPORT = 'https://github.com/ffllyygod/xl.ai/blob/main/docs/EVALS.md'
const percent = ([right, all]) => Math.round(right / all * 100)

function Pair({ name, app, alone }) {
  return <li><h3>{name}</h3>
    {[['xl.ai', app], ['Model alone', alone]].map(([who, score], i) => <p key={who} className={i ? 'alone' : 'app'}>
      <span>{who}</span><i><b style={{ width: `${percent(score)}%` }}/></i><em>{score[0]} of {score[1]}</em></p>)}
  </li>
}

export default function Measured() {
  const { all, kinds, questions, rounds, wrong, warned } = measured
  return <div className="measured">
    <p className="score"><strong>{percent(all.app)}%</strong> of answers were right. The same model, given all files without xl.ai, got <strong>{percent(all.alone)}%</strong> in the first run.</p>
    <ul>{kinds.map(kind => <Pair key={kind.name} {...kind}/>)}</ul>
    <p className="caption">{questions} questions over two invented companies, asked {rounds} times each. {wrong} answers were wrong or cited a wrong page, and {warned === 0 ? 'none of them' : `${warned} of them`} carried a warning,
      so check the query behind an important figure. <a href={REPORT}>Read the method and every failure</a></p>
  </div>
}
