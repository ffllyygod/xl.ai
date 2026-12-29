export default function Brand(props) {
  return <a className="brand" {...props}><svg width="34" height="32" viewBox="0 0 34 32" aria-hidden="true">
    {[9, 19, 28, 19, 9].map((h, i) => <rect key={i} x={2 + 6 * i} y={(32 - h) / 2} width="4" height={h} rx="2" transform="rotate(19 16 16)" fill="currentColor"/>)}
  </svg>xl.ai</a>
}
