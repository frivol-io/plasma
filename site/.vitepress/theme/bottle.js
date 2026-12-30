export function paint(g, w, h, t, p, state) {
  const small = w < 760,
    R = small ? 74 : Math.min(158, w * 0.125),
    cx = small ? w * 0.6 : Math.min(w * 0.735, w / 2 + 330),
    cy = small ? 354 : h - 64 - R,
    INK = '#2A1410',
    RED = '#A81C26',
    GOLD = '#E3A51E'
  const rnd = (s) => {
      const x = Math.sin(s * 127.1 + 3.7) * 43758.5453
      return x - Math.floor(x)
    },
    boil = state.still ? 0 : Math.floor(t * 5) % 3
  if (state.t0 === undefined) state.t0 = t
  const age = state.still ? 99 : t - state.t0
  let seed = 0
  const jit = (a) => (rnd(++seed + boil * 5000) - 0.5) * 2 * a
  const pen = (pts, wd, c, taper) => {
    const n = pts.length - 1
    if (n < 1) return
    const A = [],
      Z = []
    for (let i = 0; i <= n; i++) {
      const p0 = pts[Math.max(0, i - 1)],
        p1 = pts[Math.min(n, i + 1)],
        dx = p1[0] - p0[0],
        dy = p1[1] - p0[1],
        l = Math.hypot(dx, dy) || 1,
        u = i / n,
        k =
          (wd / 2) *
          (taper ? 1 - 0.75 * u : 0.55 + 0.75 * Math.sin(Math.min(1, u * 1.02) * 3.1416)) *
          (0.85 + 0.3 * rnd(i * 3 + n)),
        x = pts[i][0] + jit(0.7),
        y = pts[i][1] + jit(0.7)
      A.push([x - (dy / l) * k, y + (dx / l) * k])
      Z.push([x + (dy / l) * k, y - (dx / l) * k])
    }
    g.beginPath()
    for (const q of A) g.lineTo(q[0], q[1])
    for (const q of Z.reverse()) g.lineTo(q[0], q[1])
    g.closePath()
    g.fillStyle = c
    g.fill()
  }
  const arc = (x, y, a, b, s, e, n) =>
    Array.from({ length: n + 1 }, (_, i) => {
      const q = s + ((e - s) * i) / n
      return [x + Math.cos(q) * a, y + Math.sin(q) * b]
    })
  const poly = (pts) => {
    g.beginPath()
    for (const q of pts) g.lineTo(q[0], q[1])
    g.closePath()
  }
  const cell = (x, y, r, a, c) => {
    g.save()
    g.translate(x, y)
    g.rotate(a)
    poly(arc(r * 0.14, r * 0.12, r, r * 0.8, 0, 6.28, 14).map((q, i) => [q[0] + (rnd(i + 7) - 0.5) * r * 0.12, q[1]]))
    g.fillStyle = c
    g.fill()
    pen(arc(0, 0, r, r * 0.8, 0.2, 6.6, 18), Math.max(1.6, r * 0.17), INK)
    pen(arc(0, 0, r * 0.42, r * 0.3, 2.6, 7.6, 10), Math.max(1.1, r * 0.11), INK)
    if (r > 9)
      for (let i = 0; i < 4; i++) {
        const q = 0.25 + i * 0.3
        pen(
          [
            [Math.cos(q) * r * 0.92, Math.sin(q) * r * 0.74],
            [Math.cos(q) * r * 0.62, Math.sin(q) * r * 0.5],
          ],
          1.3,
          INK,
        )
      }
    g.restore()
  }
  if (!state.sp) {
    state.sp = Array.from({ length: 420 }, (_, i) => [rnd(i + 1), rnd(i + 500), rnd(i + 900)])
  }
  for (const [x, y, z] of state.sp) {
    g.fillStyle = z > 0.93 ? 'rgba(168,28,38,.4)' : 'rgba(90,55,20,' + (0.08 + z * 0.12) + ')'
    g.beginPath()
    g.arc(x * w, y * h, z > 0.93 ? 1.8 : 0.5 + z, 0, 7)
    g.fill()
  }
  const nw = R * 0.24,
    top = cy - R * 1.62,
    a0 = Math.asin(0.24 / 1),
    body = arc(cx, cy, R, R, -1.5708 + a0, 4.7124 - a0, 60),
    outline = [[cx + nw, top], ...body, [cx - nw, top]]
  const lvl = cy - R * 0.42,
    slosh = p.on && !state.still ? Math.max(-1, Math.min(1, ((p.x - cx) / w) * 2)) * 0.05 : 0,
    surf = (y, amp, k) =>
      Array.from({ length: 25 }, (_, i) => {
        const x = cx - R + (i / 24) * 2 * R
        return [x, y + (x - cx) * slosh * k + Math.sin(i * 0.7 + t * 1.6) * amp]
      })
  g.save()
  g.translate(7, 6)
  poly(outline)
  g.clip()
  g.fillStyle = 'rgba(255,251,240,.9)'
  g.fillRect(0, 0, w, h)
  const lay = (y, amp, c, k) => {
    poly([...surf(y, amp, k), [cx + R + 20, cy + R + 20], [cx - R - 20, cy + R + 20]])
    g.fillStyle = c
    g.fill()
  }
  lay(lvl, 3, GOLD, 1)
  g.globalAlpha = 0.35
  for (let i = 0; i < 4; i++) {
    poly(
      arc(
        cx + (rnd(i + 3) - 0.5) * R,
        cy + (rnd(i + 13) - 0.35) * R * 0.6,
        R * (0.25 + rnd(i) * 0.35),
        R * (0.15 + rnd(i + 5) * 0.2),
        0,
        6.28,
        16,
      ).map((q, n) => [q[0] + rnd(n + i * 20) * 14, q[1] + rnd(n + i * 31) * 14]),
    )
    g.fillStyle = i % 2 ? '#F4C95A' : '#C9860C'
    g.fill()
  }
  g.globalAlpha = 1
  lay(cy + R * 0.5, 2, '#8C1019', 0.5)
  g.restore()
  g.save()
  poly(outline)
  g.clip()
  const nc = small ? 18 : 38
  for (let i = 0; i < nc; i++) {
    const x = cx - R * 0.78 + rnd(i + 60) * R * 1.56,
      y = cy + R * (0.58 + rnd(i + 90) * 0.36)
    cell(x, y + Math.sin(t + i) * 1.2, R * 0.075 * (0.8 + rnd(i) * 0.5), rnd(i + 20) * 3, '#CF3A40')
  }
  for (let i = 0; i < 9; i++) {
    const u = (rnd(i + 5) + (state.still ? 0 : t * 0.06)) % 1,
      y = cy + R * 0.42 - u * R * 0.8
    pen(arc(cx + (rnd(i + 44) - 0.5) * R * 1.3, y, 2 + rnd(i) * R * 0.03, 2 + rnd(i) * R * 0.03, 0, 6.4, 9), 1.6, INK)
  }
  g.restore()
  if (!state.br) {
    state.br = []
    const add = (par, rel, len, wd, d) => {
      const id = state.br.length
      state.br.push({ par, rel, len, wd, d, s: id })
      if (d > 6) return
      const r1 = rnd(id * 3 + 11),
        r2 = rnd(id * 5 + 2),
        r3 = rnd(id * 7 + 1),
        sp = 0.3 + r1 * 0.3
      if (d < 1) {
        add(id, -0.55, len * 0.92, wd * 0.7, 1)
        add(id, 0.08, len * 0.96, wd * 0.76, 1)
        add(id, 0.62, len * 0.88, wd * 0.66, 1)
        return
      }
      add(id, -sp * (0.7 + r2 * 0.6), len * (0.72 + r3 * 0.18), wd * 0.7, d + 1)
      if (d < 3 || r2 > 0.2) add(id, sp * (0.8 + r1 * 0.5), len * (0.68 + r2 * 0.2), wd * 0.64, d + 1)
    }
    add(-1, 0, 1, 1, 0)
  }
  const U = small ? 37 : Math.min(77, R * 0.49),
    W0 = R * 0.15,
    pos = [],
    berries = []
  const stem = [
      [cx + R * 0.03, cy + R * 0.12],
      [cx - R * 0.05, cy - R * 0.4],
      [cx + R * 0.03, cy - R * 0.95],
      [cx, top - 4],
    ],
    sm = []
  for (let i = 0; i <= 16; i++) {
    const u = (i / 16) * 3,
      k = Math.min(2, Math.floor(u)),
      f = u - k,
      q = f * f * (3 - 2 * f)
    sm.push([stem[k][0] + (stem[k + 1][0] - stem[k][0]) * q, stem[k][1] + (stem[k + 1][1] - stem[k][1]) * f])
  }
  const rootP = [cx + R * 0.03, cy + R * 0.1]
  for (let i = 0; i < 9; i++) {
    const q = 0.25 + (i / 8) * 2.64,
      l = R * (0.3 + rnd(i + 70) * 0.28),
      pts = []
    for (let n = 0; n <= 8; n++) {
      const u = n / 8,
        aa = q + Math.sin(u * 4 + i * 2 + t * 0.7) * 0.22
      pts.push([rootP[0] + Math.cos(aa) * l * u * 1.25, rootP[1] + Math.sin(aa) * l * u * 0.75])
    }
    pen(pts, R * 0.045, INK, 1)
    pen(pts, R * 0.022, RED, 1)
  }
  g.lineJoin = g.lineCap = 'round'
  for (const [k, c] of [
    [W0 * 1.35 + 5, INK],
    [W0 * 1.35, RED],
  ]) {
    g.beginPath()
    g.moveTo(...sm[0])
    for (let i = 1; i < 16; i++)
      g.quadraticCurveTo(sm[i][0], sm[i][1], (sm[i][0] + sm[i + 1][0]) / 2, (sm[i][1] + sm[i + 1][1]) / 2)
    g.lineTo(...sm[16])
    g.lineWidth = k
    g.strokeStyle = c
    g.stroke()
  }
  for (let i = 2; i < 15; i += 2)
    pen(
      [
        [sm[i][0] + W0 * 0.55, sm[i][1] - 4],
        [sm[i][0] + W0 * 0.1, sm[i][1] + 4],
      ],
      1.4,
      INK,
    )
  const segs = state.br.map((b) => {
    const par = b.par < 0 ? { x: cx, y: top - 6, a: -1.5708, g: 1 } : pos[b.par],
      gr = Math.max(0, Math.min(1, (age - 0.3 - b.d * 0.5 - rnd(b.s) * 0.3) / 0.8))
    let a = par.a + b.rel + (state.still ? 0 : Math.sin(t * 0.8 + b.s * 0.7) * 0.012 * (b.d + 1))
    a += (-1.5708 - a) * 0.06
    const l = b.len * U * (b.d ? 1 : 0.62) * gr
    let x = par.x + Math.cos(a) * l,
      y = par.y + Math.sin(a) * l
    if (p.on && !state.still) {
      const dx = x - p.x,
        dy = y - p.y,
        dd = Math.hypot(dx, dy) || 1,
        f = Math.max(0, 1 - dd / 170) * 4.5 * b.d
      x += (dx / dd) * f
      y += (dy / dd) * f
    }
    const n = { x, y, a, px: par.x, py: par.y, b, gr }
    pos.push(n)
    if (b.d >= 5 && gr > 0.7 && rnd(b.s + 400) > 0.42) berries.push(n)
    return n
  })
  const curve = (s) => {
    const bx = (rnd(s.b.s + 33) - 0.5) * 0.34,
      dx = s.x - s.px,
      dy = s.y - s.py
    return Array.from({ length: 7 }, (_, i) => {
      const u = i / 6,
        q = Math.sin(u * 3.1416) * bx
      return [s.px + dx * u - dy * q, s.py + dy * u + dx * q]
    })
  }
  const seg = (s, extra, c) => {
    if (s.gr <= 0) return
    const pts = curve(s),
      a = s.b.wd * W0 * 1.35 + extra,
      e = a * 0.74,
      A = [],
      Z = []
    pts.forEach((q, i) => {
      const m = pts[Math.min(6, i + 1)],
        o = pts[Math.max(0, i - 1)],
        dx = m[0] - o[0],
        dy = m[1] - o[1],
        l = Math.hypot(dx, dy) || 1,
        k = (a + ((e - a) * i) / 6) / 2 + jit(extra ? 0.35 : 0.2)
      A.push([q[0] - (dy / l) * k, q[1] + (dx / l) * k])
      Z.push([q[0] + (dy / l) * k, q[1] - (dx / l) * k])
    })
    g.fillStyle = c
    poly([...A, ...Z.reverse()])
    g.fill()
    g.beginPath()
    g.arc(s.px, s.py, a / 2, 0, 7)
    g.arc(s.x, s.y, e / 2, 0, 7)
    g.fill()
  }
  for (const s of segs) seg(s, small ? 2.6 : 4, INK)
  for (const s of segs) seg(s, 0, s.b.s % 5 === 3 && s.b.d > 2 ? '#C9860C' : RED)
  for (const s of segs)
    if (s.b.d < 3 && s.gr > 0.9) {
      const c = curve(s),
        k = s.b.wd * W0 * 0.3
      for (let i = 1; i < 6; i++)
        pen(
          [
            [c[i][0] + k, c[i][1] - 3],
            [c[i][0] + k * 0.1, c[i][1] + 3],
          ],
          1.4,
          INK,
        )
    }
  for (const s of berries) {
    const e = Math.min(1, (s.gr - 0.7) / 0.3),
      r = (small ? 5.5 : 10) * (0.75 + rnd(s.b.s + 8) * 0.6) * e
    if (r > 1) cell(s.x, s.y, r, rnd(s.b.s + 2) * 3, rnd(s.b.s + 80) > 0.8 ? GOLD : '#CF3A40')
  }
  pen([[cx + nw, top], [cx + nw * 0.96, top + R * 0.3], ...body], 6, INK)
  pen(
    [
      [cx - nw, top],
      [cx - nw * 0.96, top + R * 0.3],
      [cx - nw, cy - R * 0.97],
    ],
    5,
    INK,
  )
  pen(arc(cx, top, nw * 1.35, R * 0.055, 0, 6.5, 24), 4.5, INK)
  pen(arc(cx, top + R * 0.1, nw * 1.2, R * 0.05, 0.1, 3.04, 14), 3.5, INK)
  pen(
    surf(lvl, 3, 1).filter((q) => Math.hypot(q[0] - cx, q[1] - cy) < R - 3),
    3,
    INK,
  )
  pen(
    surf(cy + R * 0.5, 2, 0.5).filter((q) => Math.hypot(q[0] - cx, q[1] - cy) < R - 3),
    2.4,
    INK,
  )
  for (let i = 0; i < 17; i++) {
    const q = -0.5 + i * 0.1
    pen(
      [
        [cx + Math.cos(q) * R * 0.95, cy + Math.sin(q) * R * 0.95],
        [cx + Math.cos(q + 0.1) * R * (0.8 - (i % 3) * 0.04), cy + Math.sin(q + 0.1) * R * (0.8 - (i % 3) * 0.04)],
      ],
      2,
      INK,
    )
  }
  pen(arc(cx, cy, R * 0.84, R * 0.84, 2.75, 3.75, 14), 8, 'rgba(255,251,240,.95)')
  pen(arc(cx, cy, R * 0.84, R * 0.84, 3.88, 4.05, 4), 7, 'rgba(255,251,240,.95)')
  for (let i = 0; i < 26; i++) {
    const x = cx - R * 0.95 + i * R * 0.095
    pen(
      [
        [x, cy + R + 9 + rnd(i) * 3],
        [x - 16, cy + R + 19 + rnd(i + 4) * 7],
      ],
      1.9,
      INK,
    )
  }
  pen(
    Array.from({ length: 22 }, (_, i) => [cx - R * 1.35 + (i / 21) * R * 2.8, cy + R + 4 + Math.sin(i * 1.3)]),
    3.4,
    INK,
  )
  if (!small) {
    g.font = "32px 'Nanum Pen Script', cursive"
    g.fillStyle = INK
    g.textAlign = 'left'
    const note = (s, x, y, tx, ty, c) => {
      g.fillStyle = c
      g.fillText(s, x, y)
      const m = []
      for (let i = 0; i <= 10; i++) {
        const u = i / 10
        m.push([x - 8 + (tx - x + 8) * u, y - 8 + (ty - y + 8) * u - Math.sin(u * 3.14) * 12])
      }
      pen(m, 2.6, c)
      pen(
        [
          [tx + 11, ty - 8],
          [tx, ty],
          [tx + 13, ty + 5],
        ],
        2.6,
        c,
      )
    }
    const X = cx + R + 46
    if (X + 100 < w) {
      note('plasma', X, cy - 8, cx + R * 0.66, cy + 8, '#80530A')
      note('red cells', X, cy + R * 0.86, cx + R * 0.52, cy + R * 0.78, RED)
    }
  }
}

export function startBottle(canvas, area) {
  const state = { still: false }
  const pointer = { x: -1, y: -1, on: false }
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  let frame = 0
  let visible = true

  function draw(time) {
    const width = canvas.offsetWidth
    const height = canvas.offsetHeight
    if (!width) return
    const density = Math.min(2, devicePixelRatio || 1)
    if (canvas.width !== Math.round(width * density) || canvas.height !== Math.round(height * density)) {
      canvas.width = Math.round(width * density)
      canvas.height = Math.round(height * density)
    }
    const context = canvas.getContext('2d')
    context.setTransform(density, 0, 0, density, 0, 0)
    context.clearRect(0, 0, width, height)
    paint(context, width, height, time / 1000, pointer, state)
  }

  function loop(time) {
    draw(time)
    frame = requestAnimationFrame(loop)
  }

  function start() {
    cancelAnimationFrame(frame)
    state.still = motion.matches
    if (state.still) draw(1200)
    else if (visible) frame = requestAnimationFrame(loop)
  }

  function move(event) {
    const box = canvas.getBoundingClientRect()
    pointer.x = event.clientX - box.left
    pointer.y = event.clientY - box.top
    pointer.on = true
  }

  function leave() {
    pointer.on = false
  }

  const resized = new ResizeObserver(() => state.still && draw(1200))
  const scrolled = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
    start()
  })
  resized.observe(canvas)
  scrolled.observe(canvas)
  motion.addEventListener('change', start)
  area.addEventListener('pointermove', move)
  area.addEventListener('pointerleave', leave)
  document.fonts.ready.then(() => state.still && draw(1200))
  start()

  return () => {
    cancelAnimationFrame(frame)
    resized.disconnect()
    scrolled.disconnect()
    motion.removeEventListener('change', start)
    area.removeEventListener('pointermove', move)
    area.removeEventListener('pointerleave', leave)
  }
}
