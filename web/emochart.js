/* OffBeat — light 2D charts for the Emotion pages (map, timeline, arc), drawn with D3 into SVG.
   No WebGL and no animation loop: charts are drawn once per data/size change; only the playhead moves, from the
   app's own playback tick (which runs only while audio plays). d3 is a local file, loaded the first time a chart
   is needed. Long series are thinned to at most 1000 points before drawing. */
"use strict";
let D3P = null;
function needD3() {
  if (window.d3) return Promise.resolve(window.d3);
  if (!D3P) D3P = new Promise((res, rej) => {
    const s = document.createElement("script"); s.src = "vendor/d3.v7.min.js"; s.async = true;
    s.onload = () => res(window.d3); s.onerror = () => { D3P = null; rej(new Error("chart library did not load")); };
    document.head.appendChild(s);
  });
  return D3P;
}
// keep at most `max` points: bucket means (first and last points kept), so peaks soften but the shape stays
function thin(arr, max = 1000) {
  const n = arr.length; if (n <= max) return arr;
  const out = [arr[0]], per = (n - 2) / (max - 2);
  for (let b = 0; b < max - 2; b++) {
    const i0 = 1 + Math.floor(b * per), i1 = Math.min(n - 1, 1 + Math.floor((b + 1) * per)), m = { t: 0, v: 0, a: 0 };
    let c = 0; for (let i = i0; i < Math.max(i1, i0 + 1); i++) { m.t += arr[i].t; m.v += arr[i].v; m.a += arr[i].a; c++; }
    out.push(Object.assign({}, arr[i0], { t: m.t / c, v: m.v / c, a: m.a / c }));
  }
  out.push(arr[n - 1]);
  return out;
}

// ------------------------------------------------------------------ valence/arousal over time (Emotion timeline, Arc fit)
// opts: { dur, h, sections:[{t0,t1,name}], lines:[{pts:[[t,v]], color, width, dash, opacity}], band:{lo:[[t,v]], hi:[[t,v]], color},
//         events:[{t, up, title}], onHover(t|null, ev), onClick(t) } → { x, head(t) }
function timeChart(svgEl, opts) {
  const d3 = window.d3, M = { l: 36, r: 10, t: 22, b: 22 };
  const W = Math.max(320, svgEl.clientWidth || svgEl.parentElement.clientWidth || 600), H = opts.h || 190, dur = Math.max(1, opts.dur || 1);
  const x = d3.scaleLinear().domain([0, dur]).range([M.l, W - M.r]), y = d3.scaleLinear().domain([-1, 1]).range([H - M.b, M.t]).clamp(true);
  const svg = d3.select(svgEl).attr("viewBox", `0 0 ${W} ${H}`).attr("height", H);
  svg.selectAll("*").remove();
  const secs = (opts.sections || []).filter(s => isFinite(s.t0) && isFinite(s.t1));
  svg.append("g").selectAll("rect").data(secs.filter((_, i) => i % 2 === 0)).join("rect")
    .attr("x", s => x(s.t0)).attr("y", M.t).attr("width", s => Math.max(0, x(Math.min(dur, s.t1)) - x(s.t0))).attr("height", H - M.t - M.b).attr("fill", "var(--s3)").attr("opacity", 0.7);
  svg.append("g").selectAll("text").data(secs.filter(s => x(Math.min(dur, s.t1)) - x(s.t0) > 34)).join("text")
    .attr("class", "secl").attr("x", s => x(s.t0) + 4).attr("y", 14).text(s => s.name);
  const grid = svg.append("g");
  [-1, -0.5, 0, 0.5, 1].forEach(v => {
    grid.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(v)).attr("y2", y(v)).attr("stroke", v === 0 ? "var(--line-strong)" : "var(--line)");
    grid.append("text").attr("x", M.l - 6).attr("y", y(v)).attr("text-anchor", "end").attr("dominant-baseline", "middle").text((v > 0 ? "+" : "") + v);
  });
  const step = dur > 240 ? 60 : dur > 90 ? 30 : 15;
  svg.append("g").selectAll("text").data(d3.range(0, dur + 0.1, step)).join("text").attr("x", t => x(t)).attr("y", H - 6).attr("text-anchor", "middle").text(t => fmt(t));
  const pts = a => thin(a.map(p => ({ t: p[0], v: p[1], a: 0 })).filter(p => isFinite(p.t) && isFinite(p.v))).map(p => [p.t, p.v]);
  if (opts.band && opts.band.lo && opts.band.hi) {
    const lo = pts(opts.band.lo), hi = pts(opts.band.hi);
    if (lo.length > 1 && hi.length > 1) svg.append("path").attr("d", "M" + lo.map(p => x(p[0]) + "," + y(p[1])).join("L") + "L" + hi.reverse().map(p => x(p[0]) + "," + y(p[1])).join("L") + "Z").attr("fill", opts.band.color).attr("opacity", 0.12);
  }
  const line = d3.line().x(p => x(p[0])).y(p => y(p[1])).curve(d3.curveMonotoneX);
  (opts.lines || []).forEach(l => {
    const p = pts(l.pts || []); if (p.length < 2) return;
    svg.append("path").attr("class", "tl-line").attr("d", line(p)).attr("fill", "none").attr("stroke", l.color).attr("stroke-width", l.width || 2.2)
      .attr("stroke-linejoin", "round").attr("stroke-dasharray", l.dash || null).attr("opacity", l.opacity ?? 1);
  });
  svg.append("g").selectAll("path").data(opts.events || []).join("path").attr("d", e => `M${x(e.t)} ${M.t + 2} l-4 7 h8 z`).attr("fill", e => (e.up ? "#ffb347" : "#a0806a")).attr("opacity", 0.85)
    .append("title").text(e => e.title);
  const hover = svg.append("line").attr("y1", M.t).attr("y2", H - M.b).attr("stroke", "var(--muted)").attr("stroke-dasharray", "2 3").attr("visibility", "hidden");
  const head = svg.append("line").attr("class", "tl-head").attr("y1", M.t - 4).attr("y2", H - M.b).attr("stroke", "var(--accent)").attr("stroke-width", 2);
  const tAt = ev => Math.max(0, Math.min(dur, x.invert(d3.pointer(ev, svgEl)[0])));
  svg.on("mousemove", ev => { const t = tAt(ev); hover.attr("x1", x(t)).attr("x2", x(t)).attr("visibility", "visible"); opts.onHover && opts.onHover(t, ev); })
    .on("mouseleave", () => { hover.attr("visibility", "hidden"); opts.onHover && opts.onHover(null); })
    .on("click", ev => opts.onClick && opts.onClick(tAt(ev)));
  let lastX = null;
  return { x, W, dur, head: t => { const hx = x(Math.max(0, Math.min(dur, t))); if (hx !== lastX) { lastX = hx; head.attr("x1", hx).attr("x2", hx); } } };
}

// ------------------------------------------------------------------ the emotion map: the song's path through valence × arousal
// P: emoPrep(); cmp: emoPrep() | null → { project(t) → [x, y], tick(t, playing), destroy() }
function emoMapChart(svgEl, P, cmp, h) {
  const d3 = window.d3;
  const W = Math.max(300, svgEl.clientWidth || 600), H = Math.max(260, svgEl.clientHeight || 420);
  // the circle sits clear of the HUD box in the top-left corner (h.avoid = its right edge in px), centred when there is room
  const R = Math.max(80, Math.min(W * 0.5 - 90, H * 0.5 - 52)), cy = H / 2 + 4, need = (h.avoid || 0) + 46 + 0.71 * (R + 36);
  const cx = Math.max(W / 2, Math.min(need, W - R - 80));
  const px = v => cx + v * R, py = a => cy - a * R;
  const svg = d3.select(svgEl).attr("viewBox", `0 0 ${W} ${H}`);
  svg.selectAll("*").remove();
  const bg = svg.append("g").attr("class", "map-bg");
  bg.append("circle").attr("cx", cx).attr("cy", cy).attr("r", R).attr("fill", "rgba(255,255,255,.015)").attr("stroke", "rgba(255,255,255,.14)");
  bg.append("circle").attr("cx", cx).attr("cy", cy).attr("r", R / 2).attr("fill", "none").attr("stroke", "rgba(255,255,255,.08)").attr("stroke-dasharray", "3 4");
  bg.append("line").attr("x1", cx - R - 12).attr("x2", cx + R + 12).attr("y1", cy).attr("y2", cy).attr("stroke", "rgba(255,255,255,.14)");
  bg.append("line").attr("x1", cx).attr("x2", cx).attr("y1", cy - R - 12).attr("y2", cy + R + 12).attr("stroke", "rgba(255,255,255,.14)");
  const words = bg.append("g").selectAll("text").data(EMO_WORDS).join("text").attr("class", "cw")
    .attr("x", (w, i) => cx + Math.cos(i * Math.PI / 8) * (R + 36)).attr("y", (w, i) => cy - Math.sin(i * Math.PI / 8) * (R + 20))
    .attr("text-anchor", "middle").attr("dominant-baseline", "middle").text(w => w);
  bg.append("text").attr("class", "ax").attr("x", cx + R - 4).attr("y", cy - 8).attr("text-anchor", "end").attr("fill", V_COL).text("valence (mood) →");
  bg.append("text").attr("class", "ax").attr("x", cx - 8).attr("y", cy - R * 0.62).attr("text-anchor", "end").attr("fill", A_COL).text("arousal (energy) ↑");
  if (cmp) {
    const c = thin(cmp.tr);
    svg.append("path").attr("class", "emo-cmp").attr("d", d3.line().x(p => px(p.v)).y(p => py(p.a)).curve(d3.curveCatmullRom.alpha(0.5))(c))
      .attr("fill", "none").attr("stroke", CMP_COL).attr("stroke-width", 1.6).attr("stroke-dasharray", "4 3").attr("opacity", 0.6);
  }
  // the path, coloured by time (dark → light), in short chunks so the DOM stays small
  const tr = thin(P.tr), n = tr.length, CH = Math.max(2, Math.ceil(n / 90)), chunks = [];
  for (let i = 0; i < n - 1; i += CH) chunks.push({ pts: tr.slice(i, Math.min(n, i + CH + 1)), f: (i + CH / 2) / (n - 1) });
  const ln = d3.line().x(p => px(p.v)).y(p => py(p.a)).curve(d3.curveCatmullRom.alpha(0.5));
  const pathG = svg.append("g").attr("class", "emo-paths");
  pathG.selectAll("path").data(chunks).join("path").attr("class", "emo-path").attr("d", c => ln(c.pts)).attr("fill", "none")
    .attr("stroke", c => rgb(emoRamp(c.f))).attr("stroke-width", 2.6).attr("stroke-linecap", "round").attr("opacity", 0.55);
  const trail = svg.append("path").attr("class", "emo-trail").attr("fill", "none").attr("stroke", "#ffe3bd").attr("stroke-width", 3.4).attr("stroke-linecap", "round").attr("opacity", 0.95);
  const secG = svg.append("g").attr("class", "emo-secs");
  P.sections.forEach(sec => {
    const p = emoAt(P, sec.t0 + 0.5), g = secG.append("g").attr("class", "emo-sec").attr("data-t", sec.t0).style("cursor", "pointer");
    g.append("circle").attr("cx", px(p.v)).attr("cy", py(p.a)).attr("r", 4).attr("fill", "#141518").attr("stroke", "var(--accent)").attr("stroke-width", 1.6);
    g.append("text").attr("class", "secl").attr("x", px(p.v) + 8).attr("y", py(p.a) - 7).text(sec.section);
    g.append("title").text(`${sec.section} · ${fmt(sec.t0)} — click to jump`);
  });
  const hoverRing = svg.append("circle").attr("r", 7).attr("fill", "none").attr("stroke", "#fff").attr("stroke-width", 1.4).attr("visibility", "hidden");
  const cdot = cmp ? svg.append("circle").attr("r", 4.5).attr("fill", CMP_COL).attr("opacity", 0.9) : null;
  const halo = svg.append("circle").attr("class", "emo-halo").attr("r", 15).attr("fill", "var(--accent)").attr("opacity", 0.22);
  const dot = svg.append("circle").attr("class", "emo-dot").attr("r", 7).attr("fill", "#fff3e6").attr("stroke", "var(--accent)").attr("stroke-width", 2.5);
  // hover + click: nearest point of the (thinned) path, found with a Delaunay index
  const del = d3.Delaunay.from(tr, p => px(p.v), p => py(p.a));
  const near = ev => { const [mx, my] = d3.pointer(ev, svgEl), i = del.find(mx, my), p = tr[i]; return Math.hypot(px(p.v) - mx, py(p.a) - my) < 26 ? p : null; };
  svg.on("mousemove", ev => { const p = near(ev); if (p) hoverRing.attr("cx", px(p.v)).attr("cy", py(p.a)).attr("visibility", "visible"); else hoverRing.attr("visibility", "hidden"); h.hover(p, ev); })
    .on("mouseleave", () => { hoverRing.attr("visibility", "hidden"); h.hover(null); })
    .on("click", ev => { const s = ev.target.closest && ev.target.closest(".emo-sec"); if (s) return h.seek(Number(s.dataset.t)); const p = near(ev); if (p) h.seek(p.t); });
  let lastT = -1, hot = -2;
  const tick = t => {
    if (Math.abs(t - lastT) < 0.02) return; lastT = t;
    const p = emoAt(P, t), x = px(p.v), y = py(p.a);
    dot.attr("cx", x).attr("cy", y); halo.attr("cx", x).attr("cy", y);
    const tail = []; for (const q of tr) { if (q.t > t) break; if (q.t >= t - 8) tail.push(q); } tail.push(p);
    trail.attr("d", tail.length > 1 ? ln(tail) : null);
    if (cdot) { const c = emoAt(cmp, t); cdot.attr("cx", px(c.v)).attr("cy", py(c.a)); }
    let ang = Math.atan2(p.a, p.v); if (ang < 0) ang += Math.PI * 2;
    const i = Math.hypot(p.v, p.a) > 0.12 ? Math.round(ang / (Math.PI / 8)) % 16 : -1;
    if (i !== hot) { hot = i; words.classed("hot", (w, k) => k === i); }
  };
  return { tick, W, H, project: t => { const p = emoAt(P, t); const r = svgEl.getBoundingClientRect(); return { x: r.left + px(p.v) * r.width / W, y: r.top + py(p.a) * r.height / H }; } };
}
// an event's position in an SVG's own coordinates (used by the arc planner and the stereo chart)
function svgPt(svg, e) { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); }
