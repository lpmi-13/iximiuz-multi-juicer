const $ = id => document.getElementById(id)
const stamp = event => Date.parse(event.event_time)
const chronological = (a, b) => stamp(a) - stamp(b)
const format = new Intl.NumberFormat()
const clock = new Intl.DateTimeFormat([], { timeStyle: "medium" })
const controls = { scrub: $("scrub"), play: $("play"), live: $("live") }
let model = { events: [], snapshot: null }
let live = true
let playing = false
let cursor = 0
let teamFilter = ""
let activeTeam = ""
let disconnected = false
let lastTick = performance.now()

function element(tag, text, className) {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (className) node.className = className
  return node
}

function teamsAt(events) {
  const teams = new Map()
  for (const event of events) {
    if (event.kind === "team_created") {
      teams.set(event.team, { team: event.team, score: 0, solved: 0, ready: null })
    } else if (event.kind === "team_removed") {
      teams.delete(event.team)
    } else if (event.kind === "challenge_solved" || event.kind === "team_status") {
      const team = teams.get(event.team)
      if (!team) continue
      if (event.kind === "team_status") team.ready = event.ready
      else {
        team.score += event.points
        team.solved += 1
      }
    }
  }
  const ranked = [...teams.values()].sort((a, b) => b.score - a.score || a.team.localeCompare(b.team))
  ranked.forEach((team, index) => { team.rank = index + 1 })
  return ranked
}

function describe(event) {
  return event.kind === "team_created"
    ? event.team + " joined"
    : event.team + " solved " + event.name
}

function readiness(ready) {
  if (ready === null) return "Checking"
  return ready ? "Ready" : "Starting"
}

function scoreHistory(solves, start, end) {
  const canvas = $("history")
  const width = canvas.clientWidth
  const height = canvas.clientHeight
  const scale = devicePixelRatio || 1
  canvas.width = width * scale
  canvas.height = height * scale
  const ctx = canvas.getContext("2d")
  ctx.scale(scale, scale)
  const total = solves.reduce((sum, item) => sum + item.points, 0)
  const span = Math.max(1, end - start)
  const x = time => 10 + (width - 20) * Math.max(0, Math.min(1, (time - start) / span))
  const y = score => height - 20 - (height - 36) * score / Math.max(1, total)
  ctx.strokeStyle = "#435b4d"
  for (const fraction of [0, .5, 1]) {
    ctx.beginPath()
    ctx.moveTo(x(start), y(total * fraction))
    ctx.lineTo(x(end), y(total * fraction))
    ctx.stroke()
  }
  ctx.beginPath()
  ctx.strokeStyle = "#a9e27b"
  ctx.lineWidth = 3
  let score = 0
  ctx.moveTo(x(start), y(score))
  for (const solve of solves) {
    ctx.lineTo(x(stamp(solve)), y(score))
    score += solve.points
    ctx.lineTo(x(stamp(solve)), y(score))
  }
  ctx.lineTo(x(end), y(score))
  ctx.stroke()
  canvas.setAttribute("aria-label", "Score history ending at " + total + " points over " + solves.length + " solves")
}

function options(select, data, active) {
  const fingerprint = JSON.stringify(data)
  if (select.dataset.options === fingerprint) return
  select.dataset.options = fingerprint
  select.replaceChildren(...data.map(([value, label]) => new Option(label, value)))
  if (data.some(([value]) => value === active)) select.value = active
}

function render() {
  const events = model.events
  const snapshot = model.snapshot
  const stale = !model.fixture && (disconnected || !snapshot || Date.now() - Date.parse(snapshot.updated) > 7000)
  $("source").textContent = model.fixture ? "Fixture replay" : stale ? "Source stale" : live ? "Live" : "Replay"
  $("source-detail").textContent = !model.fixture && snapshot ? "Updated " + clock.format(new Date(snapshot.updated)) : ""
  $("gap").hidden = !snapshot?.gap
  const start = events.length ? stamp(events[0]) : 0
  const end = events.length ? stamp(events.at(-1)) : 0
  const current = live ? end : cursor
  controls.scrub.max = Math.max(0, end - start)
  controls.scrub.value = Math.max(0, current - start)
  controls.scrub.disabled = controls.play.disabled = !events.length
  controls.play.textContent = playing ? "Pause" : "Play replay"
  $("time").textContent = events.length ? clock.format(new Date(current)) : "—"

  const included = live ? events : events.filter(event => stamp(event) <= current)
  const teams = live && snapshot ? snapshot.teams : teamsAt(included)
  $("team-count").textContent = format.format(live && snapshot ? snapshot.total : teams.length) + " teams"
  const latestJoins = new Map()
  for (const event of included) {
    if (event.kind === "team_created") latestJoins.set(event.team, stamp(event))
  }
  const solves = new Map()
  for (const event of included) {
    if (event.kind !== "challenge_solved" || stamp(event) < (latestJoins.get(event.team) ?? 0)) continue
    if (!solves.has(event.team)) solves.set(event.team, [])
    solves.get(event.team).push(event)
  }
  const tbody = $("scores")
  const focusedTeam = tbody.contains(document.activeElement) ? document.activeElement.dataset.team : null
  tbody.replaceChildren(...teams.map(team => {
    const row = element("tr")
    const pick = element("button", team.team, "team-button")
    pick.type = "button"
    pick.dataset.team = team.team
    pick.setAttribute("aria-pressed", String(activeTeam === team.team))
    pick.addEventListener("click", () => { activeTeam = team.team; render() })
    const name = element("td")
    name.append(pick)
    const points = element("td", format.format(team.score))
    const windowEnd = live && !model.fixture && snapshot ? Date.parse(snapshot.updated) : current
    const delta = (solves.get(team.team) || []).filter(event => stamp(event) >= windowEnd - 60000)
      .reduce((sum, event) => sum + event.points, 0)
    if (delta) points.append(element("small", " +" + delta, "delta"))
    row.append(element("td", team.rank), name, points, element("td", team.solved),
      element("td", readiness(team.ready), team.ready ? "ready" : "waiting"))
    return row
  }))
  if (!teams.length) {
    const cell = element("td", "Waiting for teams")
    cell.colSpan = 5
    tbody.append(element("tr"))
    tbody.lastChild.append(cell)
  }
  if (focusedTeam) tbody.querySelector('[data-team="' + focusedTeam + '"]')?.focus({ preventScroll: true })

  const team = teams.find(row => row.team === activeTeam)
  $("team-detail").hidden = !team
  if (team) {
    $("detail-title").textContent = team.team
    $("team-readiness").textContent = readiness(team.ready)
    $("detail-summary").textContent = format.format(team.score) + " points · " + team.solved + " solved"
    const history = solves.get(team.team) || []
    scoreHistory(history, latestJoins.get(team.team) ?? start, current)
    const categories = new Map()
    for (const solve of history) categories.set(solve.category, (categories.get(solve.category) || 0) + 1)
    $("categories").replaceChildren(...[...categories].map(([category, count]) => element("li", category + " · " + count)))
    if (!categories.size) $("categories").append(element("li", "No solves recorded"))
  }
  const timeline = included.filter(event => event.kind === "team_created" || event.kind === "challenge_solved").reverse()
  const teamNames = [...new Set(events.map(event => event.team).filter(Boolean))].sort()
  options($("filter"), [["", "All teams"], ...teamNames.map(name => [name, name])], teamFilter)
  const visible = timeline.filter(event => !teamFilter || event.team === teamFilter)
  $("events").replaceChildren(...visible.map(event => {
    const item = element("li")
    item.append(element("p", describe(event)), element("time", clock.format(new Date(stamp(event)))))
    if (event.kind === "challenge_solved") {
      item.append(element("small", " · " + event.category + " · Difficulty " + event.difficulty + " · +" + event.points))
      if (event.first) item.append(element("small", " · First solve", "first"))
    }
    if ($("technical").checked) item.append(element("div", event.event_time, "eyebrow"))
    return item
  }))
  if (!visible.length) $("events").append(element("li", "No events at this point in the replay"))

  const byId = new Map(events.map(event => [event.id, event]))
  const pinned = included.filter(event => event.kind === "highlight").reverse()
  const highlights = pinned.length ? pinned : timeline.filter(event => event.first).slice(0, 3)
  $("highlights").replaceChildren(...highlights.map(item => {
    const note = item.kind === "highlight" ? item : null
    const subject = note ? byId.get(note.key) : item
    const card = element("div", undefined, "highlight")
    if (subject) card.append(element("p", describe(subject)))
    card.append(element("small", note?.caption || (note ? "Pinned by host" : "First solve · +" + item.points + " points")))
    return card
  }))
  if (!highlights.length) $("highlights").append(element("p", "No highlights yet"))
  options($("pin-event"), timeline.map(event => [event.id, describe(event)]), $("pin-event").value)
}

async function refresh() {
  try {
    const response = await fetch("/api/board", { cache: "no-store" })
    if (!response.ok) throw new Error("Source unavailable")
    model = await response.json()
    model.events.sort(chronological)
    disconnected = false
  } catch {
    disconnected = true
  }
  render()
}

controls.scrub.addEventListener("input", () => {
  playing = live = false
  cursor = stamp(model.events[0]) + Number(controls.scrub.value)
  render()
})
controls.play.addEventListener("click", () => {
  if (live || cursor >= stamp(model.events.at(-1))) cursor = stamp(model.events[0])
  live = false
  playing = !playing
  lastTick = performance.now()
  render()
})
controls.live.addEventListener("click", () => { live = true; playing = false; render() })
$("filter").addEventListener("change", event => { teamFilter = event.target.value; render() })
$("technical").addEventListener("change", render)
$("pin").addEventListener("submit", async event => {
  event.preventDefault()
  try {
    const response = await fetch("/api/highlight", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + $("token").value },
      body: JSON.stringify({ id: $("pin-event").value, caption: $("caption").value }),
    })
    $("host-status").textContent = response.ok ? "Highlight pinned" : (await response.json()).error
    if (response.ok) {
      $("caption").value = ""
      await refresh()
    }
  } catch {
    $("host-status").textContent = "Unable to save highlight"
  }
})
setInterval(() => {
  if (!playing) return
  const now = performance.now()
  const end = stamp(model.events.at(-1))
  cursor = Math.min(end, cursor + (now - lastTick) * 12)
  lastTick = now
  if (cursor >= end) playing = false
  render()
}, 250)
window.addEventListener("resize", render)
refresh()
setInterval(refresh, 2000)
