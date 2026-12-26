// ticket4u web: list events, buy tickets, follow the order. Data comes from /api (proxied by nginx).
import './style.css'

const $ = (id) => document.getElementById(id)
const el = (tag, text, cls) => {
  const e = document.createElement(tag)
  if (text !== undefined) e.textContent = text // EN: textContent, never innerHTML (no XSS)
  if (cls) e.className = cls
  return e
}

$('web-version').textContent = import.meta.env.VITE_APP_VERSION || 'dev'

async function api(path, options) {
  const res = await fetch(path, options)
  $('served-by').textContent = res.headers.get('X-Served-By') || '?'
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

function money(cents) {
  return (cents / 100).toLocaleString('en-CA', { style: 'currency', currency: 'USD' })
}

function eventCard(ev) {
  const card = el('article', undefined, 'card')
  card.append(el('h2', ev.artist), el('p', `${ev.city} · ${ev.venue}`))
  card.append(el('p', new Date(ev.starts_at).toLocaleString('en-CA', { dateStyle: 'medium', timeStyle: 'short' })))
  card.append(el('p', `${money(ev.price_cents)} · ${ev.seats_left} seats left`, 'meta'))
  const form = el('form')
  const qty = el('input'); qty.type = 'number'; qty.min = 1; qty.max = 10; qty.value = 1; qty.ariaLabel = 'Quantity'
  const email = el('input'); email.type = 'email'; email.required = true; email.placeholder = 'you@example.com'; email.ariaLabel = 'Email'
  const buy = el('button', 'Buy'); buy.type = 'submit'; buy.disabled = ev.seats_left === 0
  form.append(qty, email, buy)
  form.addEventListener('submit', async (e) => {
    e.preventDefault()
    buy.disabled = true
    try {
      const order = await api('/api/orders', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_id: ev.id, quantity: Number(qty.value), email: email.value }),
      })
      follow(order.id)
    } catch (err) {
      alert(`Order failed: ${err.message}`)
    } finally {
      buy.disabled = false
    }
  })
  card.append(form)
  return card
}

async function follow(id, tries = 0) {
  $('order').hidden = false
  const order = await api(`/api/orders/${id}`).catch(() => null)
  const status = order ? order.status : 'unknown'
  $('order-status').textContent = `Order ${id.slice(0, 8)}: ${status}${order && order.reason ? ` (${order.reason})` : ''}`
  $('tickets').replaceChildren(...(order ? order.tickets : []).map((t) => el('li', t)))
  if (status === 'pending' && tries < 30) setTimeout(() => follow(id, tries + 1), 1000)
  if (status !== 'pending') loadEvents()
}

async function loadEvents() {
  try {
    const events = await api('/api/events')
    $('events').replaceChildren(...events.map(eventCard))
  } catch (err) {
    $('events').replaceChildren(el('p', `The shop is unavailable right now (${err.message}).`, 'error'))
  }
  fetch('/api/version').then((r) => r.json()).then((v) => { $('api-version').textContent = v.version }).catch(() => {})
}

loadEvents()
