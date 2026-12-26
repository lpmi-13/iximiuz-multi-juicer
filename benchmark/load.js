import http from "k6/http"
import exec from "k6/execution"
import { Counter, Rate, Trend } from "k6/metrics"

const origin = __ENV.ORIGIN || "http://127.0.0.1:30080"
if (!/^http:\/\/127\.0\.0\.1:[0-9]+$/.test(origin)) {
  throw new Error("Use the private loopback labctl forward")
}
const sessions = Object.values(JSON.parse(open(__ENV.SESSIONS)))
const rate = Number(__ENV.RATE || 5)
const duration = Number(__ENV.DURATION || 120)
if (!sessions.length || !Number.isInteger(rate) || rate < 1 || !Number.isInteger(duration) || duration < 1) {
  throw new Error("Provide session cookies, a positive rate, and a positive duration")
}
const scoreboard = {
  latency: new Trend("scoreboard_latency", true),
  failures: new Rate("scoreboard_failures"),
  success: new Counter("scoreboard_success"),
}
const shop = {
  latency: new Trend("shop_latency", true),
  failures: new Rate("shop_failures"),
  success: new Counter("shop_success"),
}

export const options = {
  scenarios: {
    reads: {
      executor: "constant-arrival-rate",
      rate,
      timeUnit: "1s",
      duration: duration + "s",
      preAllocatedVUs: Math.max(10, rate),
      maxVUs: Math.max(20, rate * 4),
    },
  },
  summaryTrendStats: ["count", "p(50)", "p(95)", "p(99)"],
}

export default function () {
  const iteration = exec.scenario.iterationInTest
  const isScoreboard = iteration % 5 === 0
  const route = isScoreboard ? scoreboard : shop
  const teamIndex = (iteration - Math.floor(iteration / 5) - 1) % sessions.length
  const response = http.get(origin + (isScoreboard ? "/multi-juicer/api/score-board/top" : "/"), {
    redirects: 0,
    timeout: "5s",
    headers: isScoreboard ? {} : { Cookie: sessions[teamIndex] },
    tags: { route: isScoreboard ? "scoreboard" : "shop" },
  })
  let valid = false
  if (response.status === 200) {
    if (isScoreboard) {
      try { valid = Array.isArray(response.json("teams")) } catch { valid = false }
    } else {
      valid = typeof response.body === "string" && response.body.toLowerCase().includes("<app-root")
    }
  }
  route.latency.add(response.timings.duration)
  route.failures.add(!valid)
  route.success.add(valid ? 1 : 0)
}

export function handleSummary({ metrics }) {
  const route = prefix => ({
    requests: metrics[prefix + "_latency"]?.values.count ?? 0,
    p50_ms: metrics[prefix + "_latency"]?.values["p(50)"] ?? null,
    p95_ms: metrics[prefix + "_latency"]?.values["p(95)"] ?? null,
    p99_ms: metrics[prefix + "_latency"]?.values["p(99)"] ?? null,
    failed_percent: (metrics[prefix + "_failures"]?.values.rate ?? 1) * 100,
    successful_per_second: (metrics[prefix + "_success"]?.values.count ?? 0) / duration,
  })
  const result = {
    rate, duration, scoreboard: route("scoreboard"), shop: route("shop"),
    dropped_iterations: metrics.dropped_iterations?.values.count || 0,
  }
  result.passes = result.dropped_iterations === 0 && [result.scoreboard, result.shop].every(
    row => row.requests > 0 && row.p95_ms <= 500 && row.failed_percent < 1,
  )
  const json = JSON.stringify(result, null, 2) + "\n"
  return __ENV.SUMMARY ? { stdout: json, [__ENV.SUMMARY]: json } : { stdout: json }
}
