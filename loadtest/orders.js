// EN: k6 load test: browse events and buy tickets. Run: k6 run -e BASE_URL=http://127.0.0.1:8080 loadtest/orders.js
// FR: Test de charge k6 : consulter les événements et acheter des billets.
import http from 'k6/http'
import { check, sleep } from 'k6'

const BASE = __ENV.BASE_URL || 'http://127.0.0.1:8080'

export const options = {
  scenarios: {
    shoppers: {
      executor: 'ramping-vus',
      stages: [
        { duration: '20s', target: Number(__ENV.VUS || 20) },
        { duration: __ENV.HOLD || '40s', target: Number(__ENV.VUS || 20) },
        { duration: '10s', target: 0 },
      ],
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500'],
  },
}

export default function () {
  const events = http.get(`${BASE}/api/events`)
  check(events, { 'events 200': (r) => r.status === 200 })
  if (Math.random() < 0.3 && events.status === 200) {
    const list = events.json()
    const ev = list[Math.floor(Math.random() * list.length)]
    const res = http.post(`${BASE}/api/orders`,
      JSON.stringify({ event_id: ev.id, quantity: 1, email: 'load@example.com' }),
      { headers: { 'Content-Type': 'application/json' } })
    check(res, { 'order 202': (r) => r.status === 202 })
  }
  sleep(1)
}
