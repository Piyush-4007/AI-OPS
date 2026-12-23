import { useCallback, useEffect, useState } from 'react'
import axios from 'axios'

const STATUS = {
  open: ['Collecting evidence', 'warning'], awaiting: ['Waiting for your approval', 'warning'], monitoring: ['Watching', 'info'],
  fixing: ['Fix running', 'info'], recovered: ['Recovered after fix', 'success'], resolved: ['Alerts stopped', 'success'], failed: ['Fix did not help', 'danger'],
}
const FIX = { restart_testapp: 'Restart the app', scale_testapp: 'Add one replica', none: 'No action' }
const time = value => new Date(value).toLocaleTimeString()

function Incident({ api, incident, user, C, reload }) {
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [log, setLog] = useState([])
  const { id, status, diagnosis: d } = incident
  const [label, tone] = STATUS[status], color = C[tone]

  useEffect(() => { axios.get(`${api}/api/audit?incident=${id}`).then(r => setLog(r.data.reverse())).catch(() => {}) }, [api, id, incident])

  const decide = async decision => {
    setBusy(true); setError('')
    try { await axios.post(`${api}/api/incidents/${id}/${decision}`) } catch (e) { setError(e.response?.data?.error || 'Connection error.') }
    await reload(); setBusy(false)
  }
  const button = (text, decision, tint) => (
    <button disabled={busy || !user} onClick={() => decide(decision)} style={{ background: `${tint}20`, color: tint, border: `1px solid ${tint}60`, borderRadius: 10, padding: '9px 18px', fontSize: 13, fontWeight: 700, fontFamily: 'inherit', cursor: user ? 'pointer' : 'not-allowed', opacity: busy || !user ? 0.5 : 1 }}>{text}</button>
  )

  return (
    <section className="glass-card fade-up" style={{ padding: '20px 24px', borderLeft: `3px solid ${color}` }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12, fontSize: 13 }}>
        <strong>Incident {id}: {incident.alerts.map(a => a.name).join(', ')}</strong>
        <span style={{ color, fontWeight: 700 }}>{label}</span>
      </div>
      <div style={{ color: C.textDim, fontSize: 13, lineHeight: 1.7 }}>{incident.alerts.map(a => a.message).join('. ')}. Opened {time(incident.opened)}{incident.closed ? `, closed ${time(incident.closed)}` : ''}.</div>
      {d && (
        <div style={{ marginTop: 14, fontSize: 13, lineHeight: 1.7, color: C.textDim }}>
          <div style={{ color: C.text, fontSize: 14 }}>{d.cause}</div>
          <ul style={{ margin: '8px 0 8px 18px', listStyle: 'disc' }}>{d.evidence.map((e, i) => <li key={i}>{e}</li>)}</ul>
          <div><strong style={{ color: C.text }}>Suggested fix: {FIX[d.fix]}.</strong> {d.fix_reason}</div>
          <div style={{ fontSize: 11, color: C.textMuted, marginTop: 4 }}>Confidence: {d.confidence} · Source: {d.source}{d.note ? ` · ${d.note}` : ''}</div>
        </div>
      )}
      {status === 'awaiting' && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14 }}>
          {button(`Approve: ${FIX[d.fix].toLowerCase()}`, 'approve', C.success)}
          {button('Reject', 'reject', C.danger)}
          {!user && <span style={{ fontSize: 12, color: C.textMuted }}>Log in to decide.</span>}
        </div>
      )}
      {error && <div role="alert" style={{ color: C.danger, fontSize: 12, marginTop: 10 }}>{error}</div>}
      <details style={{ marginTop: 14, fontSize: 12, color: C.textMuted }}>
        <summary style={{ cursor: 'pointer' }}>History</summary>
        {log.map(l => <div key={l.id} style={{ padding: '4px 0' }}>{time(l.time)} · <strong>{l.actor}</strong> · {l.event}{l.detail ? `: ${l.detail}` : ''}</div>)}
      </details>
    </section>
  )
}

export default function IncidentsPage({ api, user, C }) {
  const [incidents, setIncidents] = useState(null)
  const reload = useCallback(() => axios.get(`${api}/api/incidents`).then(r => setIncidents(r.data)).catch(() => {}), [api])
  useEffect(() => { reload(); const t = setInterval(reload, 4000); return () => clearInterval(t) }, [reload])

  if (!incidents) return <div style={{ color: C.textMuted }}>Loading...</div>
  if (!incidents.length) return <div className="glass-card" style={{ padding: 40, textAlign: 'center' }}>No incidents yet. Trigger a fault on the Actions page to see one.</div>
  return <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>{incidents.map(i => <Incident key={i.id} api={api} incident={i} user={user} C={C} reload={reload} />)}</div>
}
