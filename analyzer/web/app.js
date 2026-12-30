// The dashboard draws one "snapshot": the last 30 minutes from the API when live,
// or a saved response when recorded. Everything on the page follows the playhead.
const recorded = document.documentElement.dataset.mode === "recorded";
const $ = (id) => document.getElementById(id);
const state = { data: null, at: 0, playing: false, following: !recorded };

// ---- helpers ----------------------------------------------------------------
function add(node, attrs, children) {
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}
const h = (tag, attrs = {}, ...children) => add(document.createElement(tag), attrs, children);
const s = (tag, attrs = {}, ...children) => add(document.createElementNS("http://www.w3.org/2000/svg", tag), attrs, children);
const pad = (n) => String(n).padStart(2, "0");
const span = (sec) => (sec < 60 ? `${Math.round(sec)}s` : `${Math.floor(Math.round(sec) / 60)}m ${pad(Math.round(sec) % 60)}s`);
const words = (text) => text.replaceAll("_", " ");
const pct = (v) => `${Math.round(v * 100)}%`;
function clock(ts) {
  if (!recorded) return new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
  const t = Math.max(0, Math.round(ts - state.data.start));
  return `${pad(Math.floor(t / 60))}:${pad(t % 60)}`;
}
function tip(event, text) {
  const box = $("tip");
  box.hidden = !text;
  if (!text) return;
  box.textContent = text;
  box.style.left = `${Math.min(event.clientX + 12, innerWidth - box.offsetWidth - 8)}px`;
  box.style.top = `${event.clientY + 16}px`;
}
const hover = (text) => ({ onpointermove: (e) => tip(e, text), onpointerleave: (e) => tip(e, "") });

// ---- what is true at the playhead ---------------------------------------------
function tickAt(ts) {
  const times = state.data.times;
  let low = 0, high = times.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (times[mid] <= ts) low = mid; else high = mid - 1;
  }
  return low;
}
const known = () => state.data.incidents.filter((i) => i.detected_at <= state.at + 0.5);
const current = () => known().at(-1);
const isOver = (i) => i.resolved_at && i.resolved_at <= state.at;

// ---- timeline -----------------------------------------------------------------
let scale = null;
function drawLanes() {
  const { data } = state;
  const width = $("lanes").clientWidth, left = width < 600 ? 72 : 92, right = 6;
  const x = (ts) => left + ((ts - data.start) / (data.end - data.start)) * (width - left - right);
  scale = { x, ts: (px) => data.start + ((px - left) / (width - left - right)) * (data.end - data.start) };
  const faults = data.evaluation?.faults ?? [];
  const top = 18, names = Object.keys(data.topology), rowH = 24;
  let y = top;
  const parts = [];
  if (faults.length) {
    parts.push(s("text", { x: 0, y: y + 13, class: "name" }, "Injected"));
    for (const f of faults) {
      const a = x(f.start), b = x(f.end);
      parts.push(s("path", { class: `fault ${f.expect ? "" : "harmless"}`, d: `M${a} ${y + 15}V${y + 6}H${b}V${y + 15}` }),
        s("rect", { x: a, y, width: b - a, height: 18, fill: "transparent",
          ...hover(`${f.title}, ${span(f.end - f.start)}${f.expect ? "" : ". Harmless, should not raise an incident."}`) }));
    }
    y += rowH;
  }
  parts.push(s("text", { x: 0, y: y + 13, class: "name" }, "Detected"));
  parts.push(s("g", { id: "bars" }));
  const barsY = y;
  y += rowH + 6;
  const step = data.times.length > 1 ? (x(data.end) - x(data.start)) / ((data.end - data.start) / 5) : 4;
  for (const name of names) {
    parts.push(s("text", { x: 0, y: y + 13, class: "name" }, name));
    const states = data.nodes[name].state;
    for (let i = 0, from = 0; i <= states.length; i++) {
      if (i < states.length && states[i] === states[from] && (i === 0 || data.times[i] - data.times[i - 1] < 15)) continue;
      if (i === from) continue;
      const height = { healthy: 4, degraded: 10, down: 18 }[states[from]];
      const a = x(data.times[from]), b = Math.min(x(data.times[i - 1]) + step, width - right);
      parts.push(s("rect", { class: `state-${states[from]}`, x: a, y: y + 18 - height, width: Math.max(1, b - a), height,
        ...(states[from] === "healthy" ? {} : hover(`${name} ${states[from] === "down" ? "down" : "failing or slow"} for ${span(data.times[i - 1] - data.times[from] + 5)}`)) }));
      from = i;
    }
    y += rowH;
  }
  const height = y + 6;
  const minutes = (data.end - data.start) / 60;
  const every = [1, 2, 5, 10, 15].find((m) => minutes / m <= width / 90) ?? 30;
  const origin = recorded ? data.start : Math.ceil(data.start / (every * 60)) * every * 60;
  for (let t = origin; t <= data.end; t += every * 60) {
    parts.unshift(s("line", { class: "grid", x1: x(t), x2: x(t), y1: top - 4, y2: height }));
    if (x(t) < width - 50) parts.push(s("text", { x: x(t) + 4, y: 9 }, recorded ? clock(t) : clock(t).slice(0, 5)));
  }
  const head = s("g", { class: "playhead", id: "head", tabindex: 0, role: "slider", "aria-label": "Time",
    "aria-valuemin": 0, "aria-valuemax": Math.round(data.end - data.start) },
    s("line", { y1: 6, y2: height }), s("path", { d: "M-7 -4H7V5L0 13L-7 5Z" }));
  const svg = s("svg", { height, viewBox: `0 0 ${width} ${height}` }, parts, head);
  const drag = (e) => seek(scale.ts(e.clientX - svg.getBoundingClientRect().left));
  svg.addEventListener("pointerdown", (e) => { svg.setPointerCapture(e.pointerId); pause(); drag(e); });
  svg.addEventListener("pointermove", (e) => { if (svg.hasPointerCapture(e.pointerId)) drag(e); });
  head.addEventListener("keydown", (e) => {
    const move = { ArrowLeft: -5, ArrowRight: 5, PageDown: -60, PageUp: 60 }[e.key];
    if (move) { e.preventDefault(); pause(); seek(state.at + move); }
  });
  const focused = document.activeElement?.id === "head";
  $("lanes").replaceChildren(svg);
  if (focused) head.focus();
  scale.drawBars = () => {
    const chosen = current();
    $("bars").replaceChildren(...known().flatMap((i) => {
      const a = x(Math.max(i.detected_at, data.start)), b = x(Math.min(i.resolved_at ?? data.end, Math.max(state.at, i.detected_at)));
      const wide = Math.max(4, b - a);
      return [s("rect", { class: `bar ${i === chosen ? "selected" : ""}`, x: a, y: barsY, width: wide, height: 18, rx: 3, ...hover(`SEV${i.severity} ${i.title}`) }),
        wide > 38 && s("text", { class: "on-bar", x: a + 5, y: barsY + 13 }, `SEV${i.severity}`)].filter(Boolean);
    }));
  };
}

// ---- service map --------------------------------------------------------------
function drawMap() {
  const { topology, nodes } = state.data, tick = tickAt(state.at), incident = current();
  const names = Object.keys(topology), depth = {};
  const visit = (name, d) => { depth[name] = Math.max(depth[name] ?? 0, d); topology[name].depends_on.forEach((n) => visit(n, d + 1)); };
  visit(names[0], 0);
  const columns = [];
  names.forEach((n) => (columns[depth[n]] ??= []).push(n));
  const rows = Math.max(...columns.map((c) => c.length)), W = 560, boxW = 116, boxH = 52, H = rows * 78 - 20;
  const place = {};
  columns.forEach((column, c) => column.forEach((name, r) => {
    const only = topology[name].depends_on.length === 0 && c === columns.length - 1; // last column sits beside its caller
    const callerRow = only ? columns[c - 1].findIndex((p) => topology[p].depends_on.includes(name)) : -1;
    place[name] = { x: (c * (W - boxW)) / (columns.length - 1), y: column.length === 1 && callerRow < 0 ? (H - boxH) / 2 : (callerRow >= 0 ? callerRow : r) * 78 };
  }));
  const root = incident && !isOver(incident) ? incident.root_cause : null;
  const edges = names.flatMap((from) => topology[from].depends_on.map((to) => {
    const a = place[from], b = place[to], x1 = a.x + boxW, x2 = b.x, y1 = a.y + boxH / 2, y2 = b.y + boxH / 2, m = (x1 + x2) / 2;
    const sick = nodes[to].state[tick] !== "healthy" && nodes[from].state[tick] !== "healthy";
    return s("path", { class: `edge ${sick ? "sick" : ""}`, d: `M${x1} ${y1}C${m} ${y1} ${m} ${y2} ${x2} ${y2}` });
  }));
  const boxes = names.map((name) => {
    const n = nodes[name], now = n.state[tick], p = place[name];
    let text = { healthy: "Healthy", degraded: "Degraded", down: "Down" }[now];
    if (now !== "down" && n.error_rate[tick] >= 0.01) text = `${pct(n.error_rate[tick])} failing`;
    else if (now === "degraded" && n.p95[tick] > state.data.limits.p95) text = `p95 ${n.p95[tick].toFixed(1)}s`;
    return s("g", { class: `node ${now} ${name === root ? "root" : ""}`, transform: `translate(${p.x} ${p.y})` },
      s("rect", { width: boxW, height: boxH, rx: 7 }),
      s("text", { class: "name", x: 11, y: 21 }, name), s("text", { x: 11, y: 39 }, text),
      name === root && s("text", { x: 0, y: -6, class: "value" }, "Root cause"));
  });
  $("map").replaceChildren(s("svg", { viewBox: `-2 -18 ${W + 4} ${H + 22}`, role: "img",
    "aria-label": names.map((n) => `${n}: ${nodes[n].state[tick]}`).join(", ") }, edges, boxes));
}

// ---- metric charts --------------------------------------------------------------
const METRICS = [
  { key: "error_rate", title: "Failed requests", max: 1, show: pct, limit: "error_rate" },
  { key: "p95", title: "p95 latency", max: 4, show: (v) => `${v.toFixed(2)}s`, limit: "p95" },
];
function drawCharts() {
  const { data } = state, last = tickAt(state.at), from = tickAt(state.at - 300);
  const services = Object.keys(data.topology).filter((n) => data.topology[n].kind === "service");
  const W = Math.max(140, ($("charts").clientWidth - 24) / 2), H = 62, x = (i) => ((data.times[i] - (state.at - 300)) / 300) * W;
  const cells = METRICS.map((m) => h("h3", {}, m.title));
  for (const name of services) for (const m of METRICS) {
    const values = data.nodes[name][m.key], y = (v) => H - 4 - (Math.min(v, m.max) / m.max) * (H - 24);
    let d = "", pen = "M";
    for (let i = from; i <= last; i++) {
      if (data.times[i] < state.at - 300) continue;
      if (values[i] === null) { pen = "M"; continue; }
      d += `${pen}${x(i).toFixed(1)} ${y(values[i]).toFixed(1)}`; pen = "L";
    }
    const hair = s("line", { class: "hair", y1: 18, y2: H, visibility: "hidden" });
    const now = values[last];
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${name} ${m.title}: ${now === null ? "no data" : m.show(now)}` },
      s("text", { class: "name", y: 12 }, name),
      s("text", { class: "value", x: W, y: 12, "text-anchor": "end" }, now === null ? "no data" : m.show(now)),
      s("line", { class: "grid", x2: W, y1: H - 4, y2: H - 4 }),
      s("line", { class: "limit", x2: W, y1: y(data.limits[m.limit]), y2: y(data.limits[m.limit]) }),
      s("path", { class: "line", d }), hair);
    svg.addEventListener("pointermove", (e) => {
      const box = svg.getBoundingClientRect(), i = tickAt(state.at - 300 + ((e.clientX - box.left) / box.width) * 300);
      hair.setAttribute("visibility", "visible"); hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i));
      tip(e, `${name} at ${clock(data.times[i])}: ${values[i] === null ? "no data" : m.show(values[i])} (alerts above ${m.show(data.limits[m.limit])})`);
    });
    svg.addEventListener("pointerleave", (e) => { hair.setAttribute("visibility", "hidden"); tip(e, ""); });
    cells.push(svg);
  }
  $("charts").replaceChildren(...cells);
}

// ---- incident -------------------------------------------------------------------
let shown = "";
function drawIncident() {
  const i = current(), events = i ? i.timeline.filter((e) => e.ts <= state.at + 0.5) : [];
  const key = i ? `${i.id}|${events.length}|${isOver(i)}|${i.ai.summary}|${i.status}|${i.severity}` : `none|${state.data.incidents.length}`;
  if (key === shown) return;
  shown = key;
  if (!i) {
    $("incident").replaceChildren(h("h2", {}, "No incidents yet"),
      h("p", { class: "quiet" }, recorded ? "Every service was healthy at this point in the recording. Press play, or jump to the next incident."
        : "Every service looks healthy. Run “python lab/inject.py” to break something."));
    return;
  }
  const over = isOver(i), lasted = i.recovered_at ? i.recovered_at - i.started_at : null;
  const fact = (name, value) => h("div", {}, h("dt", {}, name), h("dd", {}, value));
  const top = i.candidates[0]?.score || 1;
  $("incident").replaceChildren(...[
    h("div", { class: "head" }, h("span", { class: `sev s${i.severity}` }, `SEV${i.severity}`), h("span", {}, i.id),
      h("span", {}, over ? "Resolved" : "Open"), h("span", {}, `Detected at ${clock(i.detected_at)}`)),
    h("h2", {}, i.title),
    h("p", { class: "summary" }, i.ai.summary), h("p", { class: "summary" }, i.ai.impact),
    h("p", { class: "by" }, i.ai.source === "template" ? "Written from a template." : `Written by ${i.ai.source}, running locally, and checked against the measured facts.`),
    recorded && !over && h("p", { class: "by" }, "Severity, root cause and text are the final analysis of this incident. The timeline follows the marker."),
    h("dl", { class: "facts" }, fact("Root cause", i.root_cause), fact("Failure type", words(i.category)),
      fact("Detected after", span(i.detected_at - i.started_at)), fact("Lasted", over && lasted ? span(lasted) : "Ongoing")),
    h("h3", {}, "Why this is the likely root cause"),
    ...i.candidates.map((c) => h("div", { class: "suspect" }, h("b", {}, c.node),
      h("div", { class: "track" }, h("i", { style: `width:${(c.score / top) * 100}%` })), h("span", { class: "score" }, c.score.toFixed(1)),
      h("ul", {}, c.evidence.map((e) => h("li", {}, e))))),
    h("h3", {}, "Recovery steps"),
    h("ol", { class: "steps" }, i.recommendations.map((r) => h("li", {}, r.do, r.run && h("code", { tabindex: 0 }, r.run)))),
    h("h3", {}, "Timeline"),
    h("ul", { class: "events" }, events.map((e) => h("li", { class: e.kind }, h("time", {}, clock(e.ts)), h("span", {}, e.text)))),
    h("h3", {}, "Errors in the logs"),
    i.log_patterns.length ? h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { class: "num" }, "Count"), h("th", {}, "Service"), h("th", {}, "Category"), h("th", {}, "Message"))),
      h("tbody", {}, i.log_patterns.slice(0, 5).map((p) => h("tr", {}, h("td", { class: "num" }, p.count), h("td", {}, p.service),
        h("td", {}, words(p.category)), h("td", { class: "msg" }, p.message)))))) : h("p", { class: "quiet" }, "No error lines."),
    h("p", { style: "margin-top:20px" }, h("button", { onclick: () => openPostmortem(i) }, "Read the postmortem"))].filter(Boolean));
}

// ---- postmortem -------------------------------------------------------------------
// Renders the small Markdown subset that postmortem.py writes. Text only, never HTML.
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((part) =>
    part.startsWith("**") ? h("strong", {}, part.slice(2, -2)) : part.startsWith("`") ? h("code", {}, part.slice(1, -1)) : part);
}
function markdown(source) {
  const out = [];
  let list = null, table = null;
  for (const line of source.split("\n")) {
    const heading = line.match(/^(#+) (.*)/), item = line.match(/^(-|\d+\.) (\[ \] )?(.*)/);
    if (line.startsWith("|")) {
      if (/^[|:\- ]+$/.test(line) && line.includes("-")) continue;
      const cells = line.slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim().replaceAll("\\|", "|"));
      if (cells.every((c) => !c)) continue;
      if (!table) out.push(h("div", { class: "scroll" }, table = h("table")));
      table.append(h("tr", {}, cells.map((c) => h("td", {}, inline(c)))));
      continue;
    }
    table = null;
    if (item) {
      const tag = item[1] === "-" ? "ul" : "ol";
      if (list?.localName !== tag) out.push(list = h(tag));
      list.append(h("li", {}, inline(item[3])));
      continue;
    }
    if (list && line.startsWith("   ")) { list.lastChild.append(h("br"), ...inline(line.trim())); continue; }
    list = null;
    if (heading) out.push(h(`h${heading[1].length}`, {}, heading[2]));
    else if (line.trim()) out.push(h("p", {}, inline(line.replace(/^_(.*)_$/, "$1"))));
  }
  return out;
}
async function openPostmortem(i) {
  pause();
  const text = i.postmortem;
  $("postmortem").querySelector("article").replaceChildren(...markdown(text));
  $("download").onclick = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    h("a", { href: url, download: `${i.id}.md` }).click();
    URL.revokeObjectURL(url);
  };
  $("postmortem").showModal();
  $("postmortem").scrollTop = 0;
}

// ---- scores -----------------------------------------------------------------------
function drawScores() {
  const e = state.data.evaluation;
  if (!e) { $("scores").replaceChildren(); return; }
  const t = e.totals, longest = Math.max(...e.faults.map((f) => Math.max(f.seconds_to_recover ?? 0, f.end - f.start))) * 1.04;
  const W = 420, x = (sec) => (sec / longest) * (W - 12) + 6;
  const verdict = (ok, text) => (ok ? text : h("span", { class: "wrong" }, `${text} (wrong)`));
  $("scores").replaceChildren(
    h("h2", {}, `${t.detected} of ${t.injected} injected failures detected, ${t.root_cause_correct} with the right root cause`),
    h("p", {}, `${t.harmless} harmless event${t.harmless === 1 ? " was" : "s were"} mixed in and ${t.false_alarms === 0 ? "raised no false alarms" : `there were ${t.false_alarms} false alarms`}. `
      + `Half of the failures were detected within ${Math.round(t.median_seconds_to_detect)} seconds and half were over within ${span(t.median_seconds_to_recover)}. `
      + "Recovery includes the time each failure was deliberately held, plus up to 30 seconds for the metrics window to clear."),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["What was injected", "Root cause found", "Failure type", "Severity"].map((c) => h("th", {}, c)),
        h("th", { class: "num" }, "Detected"), h("th", { class: "num" }, "Recovered"),
        h("th", { class: "plot" }, "Seconds since injection: ", h("b", {}, "●"), " detected, ", h("b", {}, "○"), " recovered, bar shows how long it was held"))),
      h("tbody", {}, e.faults.map((f) => {
        const found = f.expect && f.detected;
        const cells = found
          ? [verdict(f.root_cause_ok, f.root_cause), verdict(f.category_ok, words(f.category)), `SEV${f.severity}`]
          : [f.expect ? h("span", { class: "wrong" }, "Missed") : f.incidents.length ? h("span", { class: "wrong" }, "False alarm") : "No incident, correctly", "", ""];
        const y = 11;
        return h("tr", {}, h("td", {}, f.title), cells.map((c) => h("td", {}, c)),
          h("td", { class: "num" }, found ? `${Math.round(f.seconds_to_detect)}s` : ""),
          h("td", { class: "num" }, found && f.seconds_to_recover !== null ? `${Math.round(f.seconds_to_recover)}s` : ""),
          h("td", { class: "plot" }, s("svg", { viewBox: `0 0 ${W} 22`, "aria-hidden": "true" },
            s("line", { class: "held", x1: x(0), x2: x(f.end - f.start), y1: y, y2: y }),
            found && f.seconds_to_recover !== null && s("circle", { class: "dot-recover", cx: x(f.seconds_to_recover), cy: y, r: 5 }),
            found && s("circle", { class: "dot-detect", cx: x(f.seconds_to_detect), cy: y, r: 6 }))));
      })))));
}

// ---- playback ---------------------------------------------------------------------
function draw() {
  const { data } = state;
  $("clock").textContent = clock(state.at);
  $("head").setAttribute("transform", `translate(${scale.x(state.at)} 0)`);
  $("head").setAttribute("aria-valuenow", Math.round(state.at - data.start));
  $("head").setAttribute("aria-valuetext", clock(state.at));
  $("prev").disabled = !data.incidents.some((i) => i.detected_at < state.at - 1);
  $("next").disabled = !data.incidents.some((i) => i.detected_at > state.at + 1);
  $("live").hidden = recorded || state.following;
  scale.drawBars(); drawMap(); drawCharts(); drawIncident();
}
function seek(ts) {
  state.at = Math.min(Math.max(ts, state.data.start), state.data.end);
  state.following = !recorded && state.at >= state.data.end - 1;
  draw();
}
function pause() { state.playing = false; $("play").textContent = "Play"; }
function play() {
  if (state.at >= state.data.end - 1) state.at = state.data.start;
  state.playing = true; $("play").textContent = "Pause";
  let before = performance.now();
  requestAnimationFrame(function frame(now) {
    if (!state.playing) return;
    if (now - before >= 60) {
      seek(state.at + ((now - before) / 1000) * Number($("speed").value));
      before = now;
      if (state.at >= state.data.end) return pause();
    }
    requestAnimationFrame(frame);
  });
}
$("play").onclick = () => (state.playing ? pause() : play());
$("next").onclick = () => { const i = state.data.incidents.find((i) => i.detected_at > state.at + 1); pause(); seek(i.detected_at); };
$("prev").onclick = () => { const i = state.data.incidents.findLast((i) => i.detected_at < state.at - 1); pause(); seek(i.detected_at); };
$("live").onclick = () => { pause(); seek(state.data.end); };
$("close").onclick = () => $("postmortem").close();

async function load() {
  const response = await fetch(recorded ? "recording.json" : "api/snapshot");
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = await response.json();
  if (!data.times.length) { $("notice").textContent = "Waiting for the first measurements. This takes a few seconds after start-up."; return; }
  const first = !state.data;
  state.data = data;
  $("notice").textContent = "";
  $("content").hidden = false;
  drawLanes(); drawScores();
  if (first && recorded) {
    // Open in the middle of an outage, which shows the most.
    const i = data.incidents.find((i) => i.category === "outage") ?? data.incidents[0];
    seek(i ? (i.detected_at + (i.recovered_at ?? data.end)) / 2 : data.start);
  }
  else seek(state.following ? data.end : state.at);
  const day = new Date(data.start * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });
  $("mode").textContent = recorded ? `Recording of a real ${Math.round((data.end - data.start) / 60)}-minute lab run on ${day}` : "Live, last 30 minutes";
}
async function refresh() {
  try { await load(); } catch (error) { $("notice").textContent = `Could not load data (${error.message}).${recorded ? "" : " Retrying."}`; }
  if (!recorded) setTimeout(refresh, 5000);
}
new ResizeObserver(() => { if (state.data) { drawLanes(); draw(); } }).observe($("lanes"));
if (!recorded) { $("speed-label").hidden = true; $("play").hidden = true; }
refresh();
