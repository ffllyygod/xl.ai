import { useEffect, useRef } from 'react'

// A projected grid of points. Cache the field and move depth layers independently.
export default function Terrain() {
  const ref = useRef(null)
  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas.getContext('2d')
    const motion = matchMedia('(prefers-reduced-motion: no-preference)')
    let frame, width, height, layers, x = 0, y = 0, dx = 0, dy = 0
    function draw() {
      ctx.clearRect(0, 0, width, height)
      dx += (x - dx) * .08
      dy += (y - dy) * .08
      layers.forEach((layer, i) => {
        ctx.drawImage(layer, -24 + dx * (i+1), dy * (i+1), width+48, height)
      })
      frame = Math.abs(x-dx)+Math.abs(y-dy) > .06 ? requestAnimationFrame(draw) : 0
    }
    function resize() {
      const ratio = Math.min(devicePixelRatio, 1.6)
      width = canvas.clientWidth
      height = canvas.clientHeight
      if(!width || !height) return
      canvas.width = width * ratio
      canvas.height = height * ratio
      ctx.scale(ratio, ratio)
      layers = Array.from({length:3}, (_, k) => {
        const layer = document.createElement('canvas')
        layer.width = (width + 48) * ratio
        layer.height = height * ratio
        const g = layer.getContext('2d')
        g.scale(ratio,ratio)
        const w = width+48
        const gradient = g.createLinearGradient(0,0,w,0)
        ;['#957aff','#c4a4ff','#ffae96','#ffc692','#ff956b'].forEach((c,i)=>gradient.addColorStop(i/4,c))
        g.fillStyle = gradient
        const cols = Math.max(160, w/3)
        for(let row=0; row<54; row++) {
          const z = row/54
          g.globalAlpha = (.26 + .65*(1-z)) * [.62,1,.87][k]
          g.beginPath()
          for(let j=0; j<cols; j++) {
            const u = j/cols
            const t = (u-.5)*(1+z*.16)
            const wave = .5 + .5*Math.cos(10*t+z*2+k*2)
            const ridge = .68 + k*.096 + .24*z - t*t*.76
              + .095*Math.sin(8*t+2.5*k-z*3) + .055*Math.sin(17*t+k+z*4)
              + .04*wave*Math.cos(27*t+z*2)
            const r = .52 + .28*k + .38*wave
            g.rect(u*w, ridge*height, r*1.45, r*1.45)
          }
          g.fill()
        }
        return layer
      })
      cancelAnimationFrame(frame)
      draw()
    }
    function move(e) {
      if(!motion.matches || e.pointerType === 'touch') return
      x = (e.clientX/width-.5)*13
      y = (e.clientY/height-.5)*8
      if(!frame) frame = requestAnimationFrame(draw)
    }
    const observer = new ResizeObserver(resize)
    observer.observe(canvas)
    window.addEventListener('pointermove', move)
    return () => {
      observer.disconnect()
      window.removeEventListener('pointermove',move)
      cancelAnimationFrame(frame)
    }
  }, [])
  return <canvas ref={ref} aria-hidden="true"/>
}
