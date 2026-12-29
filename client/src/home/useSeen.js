import { useEffect, useRef, useState } from 'react'

export const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches

// True once enough of the element has been on screen. Stays true.
export function useSeen(share = .35, margin = '0px') {
  const ref = useRef(null)
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    if (seen) return
    const observer = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) setSeen(true) }, { threshold: share, rootMargin: margin })
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [seen, share, margin])
  return [ref, seen]
}
