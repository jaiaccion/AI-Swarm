import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { openWs } from '../api/client'

export type StreamKind = 'mic' | 'call' | 'single'
const TAG: Record<string, number> = { mic: 1, call: 2 } // server: 1 = interviewer stream, 2 = candidate stream
const LOCK_PREFIX = 'swarm_capture_'
const LOCK_TTL = 6000

/** Audio capture for the live copilot (mic / call audio / single mic) over the interview WebSocket.
 *  Capture only runs in the window where the user pressed start. A heartbeat in localStorage tells other windows of the
 *  same browser (e.g. the compact popup) that capture is active elsewhere, so they only observe and never double-capture. */
export function useLiveCapture(ivId: string, cfgNow: { provider: string; model: string; auto: boolean }) {
  const qc = useQueryClient()
  const [on, setOn] = useState<Record<StreamKind, boolean>>({ mic: false, call: false, single: false })
  const [wsErr, setWsErr] = useState('')
  const [thinking, setThinking] = useState(false)
  const [elsewhere, setElsewhere] = useState(false)
  const sock = useRef<WebSocket | null>(null)
  const streams = useRef<Partial<Record<StreamKind, () => void>>>({})
  const lastRefresh = useRef(0)
  const winId = useRef(Math.random().toString(36).slice(2))
  const cfg = useRef(cfgNow)
  cfg.current = cfgNow
  const lockKey = LOCK_PREFIX + ivId
  const refresh = () => { const n = Date.now(); if (n - lastRefresh.current > 500) { lastRefresh.current = n; qc.invalidateQueries({ queryKey: ['interview', ivId] }) } }
  const capturing = on.mic || on.call || on.single

  // heartbeat while capturing here; watch for a heartbeat from another window otherwise
  useEffect(() => {
    const check = () => {
      try {
        const v = JSON.parse(localStorage.getItem(lockKey) || 'null')
        setElsewhere(!!v && v.id !== winId.current && Date.now() - v.ts < LOCK_TTL)
      } catch { setElsewhere(false) }
    }
    const beat = () => { if (capturing) localStorage.setItem(lockKey, JSON.stringify({ id: winId.current, ts: Date.now() })); else check() }
    beat()
    const t = setInterval(beat, 2000)
    window.addEventListener('storage', check)
    return () => { clearInterval(t); window.removeEventListener('storage', check) }
  }, [capturing, lockKey])
  useEffect(() => {
    if (capturing) return
    try { const v = JSON.parse(localStorage.getItem(lockKey) || 'null'); if (v?.id === winId.current) localStorage.removeItem(lockKey) } catch { /* ignore */ }
  }, [capturing, lockKey])
  useEffect(() => {
    const off = () => { try { const v = JSON.parse(localStorage.getItem(lockKey) || 'null'); if (v?.id === winId.current) localStorage.removeItem(lockKey) } catch { /* ignore */ } }
    window.addEventListener('pagehide', off)
    return () => window.removeEventListener('pagehide', off)
  }, [lockKey])

  useEffect(() => { if (sock.current?.readyState === WebSocket.OPEN) sock.current.send(JSON.stringify({ type: 'config', ...cfgNow })) }, [cfgNow.provider, cfgNow.model, cfgNow.auto]) // eslint-disable-line

  const ensureSocket = async (): Promise<WebSocket> => {
    if (sock.current && sock.current.readyState === WebSocket.OPEN) return sock.current
    const ws = openWs(`/ws/interview/${ivId}/audio`)
    ws.onmessage = ev => {
      try {
        const m = JSON.parse(ev.data)
        if (m.type === 'error') setWsErr(typeof m.data === 'string' ? m.data : JSON.stringify(m.data))
        else if (m.type === 'status') setThinking(!!m.data?.suggesting)
        else refresh()
      } catch { /* ignore */ }
    }
    ws.onerror = () => setWsErr('Audio connection error - use the typed transcript instead.')
    ws.onclose = () => { Object.values(streams.current).forEach(f => f?.()); streams.current = {}; setOn({ mic: false, call: false, single: false }); setThinking(false) }
    await new Promise<void>((res, rej) => { ws.onopen = () => res(); setTimeout(() => rej(new Error('Audio socket timeout')), 5000) })
    ws.send(JSON.stringify({ type: 'config', ...cfg.current }))
    sock.current = ws
    return ws
  }

  const stopKind = (k: StreamKind) => {
    streams.current[k]?.(); delete streams.current[k]
    setOn(o => ({ ...o, [k]: false }))
    if (!Object.keys(streams.current).length) { sock.current?.close(); sock.current = null }
  }
  useEffect(() => () => { Object.values(streams.current).forEach(f => f?.()); sock.current?.close() }, [])

  const runStream = (kind: StreamKind, stream: MediaStream, ws: WebSocket) => {
    const AC = window.AudioContext || (window as any).webkitAudioContext
    const ctx: AudioContext = new AC()
    const an = ctx.createAnalyser(); an.fftSize = 1024
    ctx.createMediaStreamSource(stream).connect(an)
    const buf = new Uint8Array(an.fftSize); let peak = 0
    const meter = setInterval(() => { an.getByteTimeDomainData(buf); for (const v of buf) peak = Math.max(peak, Math.abs(v - 128) / 128) }, 120)
    let stopped = false; let timer: any; let rec: MediaRecorder | null = null
    const cycle = () => { // restart every ~4s so each chunk is a standalone decodable webm; silent chunks are not sent
      if (stopped || !stream.active || ws.readyState !== WebSocket.OPEN) return
      peak = 0
      const r = new MediaRecorder(stream, { mimeType: 'audio/webm;codecs=opus' }); rec = r
      r.ondataavailable = e => { if (e.data.size > 0 && peak > 0.015 && ws.readyState === WebSocket.OPEN) ws.send(TAG[kind] ? new Blob([new Uint8Array([TAG[kind]]), e.data]) : e.data) }
      r.onstop = () => cycle()
      r.start(); timer = setTimeout(() => r.state !== 'inactive' && r.stop(), 4000)
    }
    cycle()
    streams.current[kind] = () => { stopped = true; clearTimeout(timer); clearInterval(meter); if (rec && rec.state !== 'inactive') rec.stop(); stream.getTracks().forEach(t => t.stop()); ctx.close().catch(() => {}) }
    stream.getAudioTracks()[0]?.addEventListener('ended', () => stopKind(kind))
    setOn(o => ({ ...o, [kind]: true }))
  }

  const startMic = async (kind: 'mic' | 'single') => {
    setWsErr('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      runStream(kind, stream, await ensureSocket())
    } catch (e) { setWsErr((e as Error).message || 'Microphone unavailable - use the typed transcript.') }
  }
  const shareCall = async () => {
    setWsErr('')
    try {
      const disp = await navigator.mediaDevices.getDisplayMedia({ audio: true, video: true })
      const audio = disp.getAudioTracks()
      disp.getVideoTracks().forEach(t => t.stop())
      if (!audio.length) { setWsErr('No audio was shared. Share the Teams/Zoom/Meet tab or the entire screen and tick "Share tab audio" / "Share system audio".'); return }
      runStream('call', new MediaStream(audio), await ensureSocket())
    } catch (e) { setWsErr((e as Error).name === 'NotAllowedError' ? 'Sharing was cancelled or blocked.' : (e as Error).message) }
  }

  return { on, wsErr, setWsErr, thinking, elsewhere, startMic, shareCall, stopKind }
}
