import { useState } from 'react'
import axios from 'axios'

export default function LoginBox({ api, user, onChange, C }) {
  const [password, setPassword] = useState(''), [error, setError] = useState('')
  const small = { whiteSpace: 'nowrap', borderRadius: 10, padding: '7px 14px', fontSize: 11, fontFamily: 'inherit', fontWeight: 600, border: `1px solid ${C.border}`, background: 'rgba(255,255,255,0.05)', color: C.text }

  const login = async event => {
    event.preventDefault()
    try { const { data } = await axios.post(`${api}/api/login`, { password }); setPassword(''); setError(''); onChange(data.user) } catch (e) { setError(e.response?.data?.error || 'Connection error.') }
  }
  const logout = async () => { try { await axios.post(`${api}/api/logout`) } finally { onChange(null) } }

  if (user) return <button style={{ ...small, cursor: 'pointer' }} onClick={logout}>Log out</button>
  return (
    <form onSubmit={login} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      {error && <span role="alert" style={{ color: C.danger, fontSize: 11 }}>{error}</span>}
      <input type="password" autoComplete="current-password" aria-label="Operator password" placeholder="Operator password" value={password} onChange={e => setPassword(e.target.value)} style={{ ...small, width: 140 }} />
      <button type="submit" disabled={!password} style={{ ...small, cursor: 'pointer' }}>Log in</button>
    </form>
  )
}
