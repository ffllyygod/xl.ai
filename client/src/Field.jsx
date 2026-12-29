import { useEffect, useMemo, useRef } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { BoxGeometry, BufferAttribute, Color, Object3D, Sphere, Vector3 } from 'three'
import { arrange } from './lib/field'

const PLAIN = new Color('#8f889c')
const QUIET = new Color('#47424f')
const FOUND = new Color('#ff9a69')
const POINTED = new Color('#ffffff')
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches

// One unit block standing on the floor. Darker vertices at the foot stand in for contact shadows.
function block() {
  const geometry = new BoxGeometry(.8, 1, .8).translate(0, .5, 0)
  const y = geometry.attributes.position
  const shade = new Float32Array(y.count * 3)
  for (let i = 0; i < y.count; i++) shade.fill(y.getY(i) > .5 ? 1 : .34, i * 3, i * 3 + 3)
  geometry.setAttribute('color', new BufferAttribute(shade, 3))
  return geometry
}

function Blocks({ invoices, view, portrait, pointed, onPoint }) {
  const mesh = useRef(null)
  const invalidate = useThree(state => state.invalidate)
  const geometry = useMemo(block, [])
  const now = useRef(null)
  const since = useRef(0)
  const targets = useMemo(() => arrange(invoices, view, portrait), [invoices, view, portrait])
  now.current ??= targets.map(t => ({ x: t.x, z: t.z, height: .05, color: QUIET.clone() }))

  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => { since.current = 0; invalidate() }, [targets, invalidate])
  useEffect(() => { invalidate() }, [pointed, invalidate])

  useFrame((_, elapsed) => {
    // After an idle spell the first delta covers the whole pause.
    const delta = Math.min(elapsed, .04)
    since.current += delta
    const jump = still()
    const dummy = Blocks.dummy
    const width = portrait ? 12 : 29
    let moving = false
    targets.forEach((to, i) => {
      const at = now.current[i]
      const wait = (to.x + width / 2) / width * .45
      const color = i === pointed ? POINTED : to.found ? FOUND : view === 'over' || view === 'late' ? QUIET : PLAIN
      const step = jump ? 1 : since.current < wait ? 0 : 1 - Math.exp(-7 * delta)
      at.x += (to.x - at.x) * step
      at.z += (to.z - at.z) * step
      at.height += (to.height - at.height) * step
      at.color.lerp(color, jump || i === pointed ? 1 : Math.max(step, .12))
      moving ||= step === 0 || Math.abs(to.height - at.height) + Math.abs(to.x - at.x) + Math.abs(to.z - at.z) > .004 ||
        Math.abs(color.r - at.color.r) + Math.abs(color.b - at.color.b) > .01
      dummy.position.set(at.x + .5, 0, at.z + .5)
      dummy.scale.set(1, at.height, 1)
      dummy.updateMatrix()
      mesh.current.setMatrixAt(i, dummy.matrix)
      mesh.current.setColorAt(i, at.color)
    })
    mesh.current.instanceMatrix.needsUpdate = true
    mesh.current.instanceColor.needsUpdate = true
    if (moving) invalidate()
  })

  // Blocks travel, so the bounds used for pointing cover the whole field instead of the first layout.
  return <instancedMesh ref={mesh} args={[geometry, undefined, invoices.length]} frustumCulled={false}
    boundingSphere={Blocks.bounds}
    onPointerMove={e => { e.stopPropagation(); onPoint(e.instanceId, e.nativeEvent) }} onPointerOut={() => onPoint(null)}>
    <meshStandardMaterial vertexColors roughness={.62}/>
  </instancedMesh>
}
Blocks.dummy = new Object3D()
Blocks.bounds = new Sphere(new Vector3(), 40)

// The view leans a little towards the pointer and stops drawing once it has settled.
function Lean({ portrait, children }) {
  const group = useRef(null)
  const aim = useRef({ x: 0, y: 0 })
  const { camera, invalidate, size } = useThree()
  useEffect(() => {
    camera.position.set(0, portrait ? 21 : 11, portrait ? 21 : 19)
    camera.fov = portrait ? 34 : Math.min(54, 26 * Math.max(1, 2.05 / (size.width / size.height)))
    camera.lookAt(0, 0, portrait ? .5 : -1.5)
    camera.updateProjectionMatrix()
    invalidate()
  }, [camera, portrait, size, invalidate])
  useEffect(() => {
    if (still()) return
    const move = e => {
      if (e.pointerType === 'touch') return
      aim.current = { x: e.clientX / innerWidth - .5, y: e.clientY / innerHeight - .5 }
      invalidate()
    }
    addEventListener('pointermove', move)
    return () => removeEventListener('pointermove', move)
  }, [invalidate])
  useFrame((_, elapsed) => {
    const step = 1 - Math.exp(-5 * Math.min(elapsed, .04))
    const { rotation } = group.current
    const y = -.2 + aim.current.x * .16
    const x = aim.current.y * .05
    rotation.y += (y - rotation.y) * step
    rotation.x += (x - rotation.x) * step
    if (Math.abs(y - rotation.y) + Math.abs(x - rotation.x) > .0005) invalidate()
  })
  return <group ref={group} rotation={[0, -.2, 0]}>{children}</group>
}

export default function Field({ invoices, view, portrait, pointed, onPoint }) {
  return <Canvas frameloop="demand" dpr={[1, 1.75]} flat gl={{ antialias: true, alpha: true }} aria-hidden="true">
    <fog attach="fog" args={['#131217', portrait ? 26 : 19, portrait ? 48 : 40]}/>
    <hemisphereLight args={['#fff4ee', '#2a2433', 1.5]}/>
    <directionalLight position={[-7, 12, 9]} intensity={2.3}/>
    <Lean portrait={portrait}>
      <gridHelper args={[34, 34, '#37333f', '#37333f']}/>
      <Blocks invoices={invoices} view={view} portrait={portrait} pointed={pointed} onPoint={onPoint}/>
    </Lean>
  </Canvas>
}
