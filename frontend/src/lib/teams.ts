import { app, meeting } from '@microsoft/teams-js'

export interface TeamsCtx { meetingId: string | null; chatId: string | null; userAadId: string | null; tenantId: string | null; mock: boolean }

export const isMock = () => new URLSearchParams(location.search).get('mock') === '1'

let initP: Promise<void> | null = null
export function initTeams(): Promise<void> {
  if (isMock()) return Promise.resolve()
  return (initP ??= Promise.race([
    app.initialize(),
    new Promise<void>((_, rej) => setTimeout(() => rej(new Error('Not running inside Microsoft Teams.')), 6000)),
  ]).then(() => { try { app.notifySuccess() } catch { /* ignore */ } }))
}

export async function getTeamsContext(): Promise<TeamsCtx> {
  if (isMock()) return { meetingId: 'mock-meeting', chatId: 'mock-chat', userAadId: '00000000-0000-0000-0000-000000000001', tenantId: 'mock-tenant', mock: true }
  await initTeams()
  const c = await app.getContext()
  return { meetingId: c.meeting?.id ?? null, chatId: c.chat?.id ?? null, userAadId: c.user?.id ?? null, tenantId: c.user?.tenant?.id ?? null, mock: false }
}

/** Meeting join URL from Teams, or null when unavailable (user then pastes the link). */
export async function getJoinUrl(): Promise<string | null> {
  if (isMock()) return 'https://teams.microsoft.com/l/meetup-join/mock'
  try {
    const d: any = await new Promise((res, rej) => meeting.getMeetingDetails((e: any, d: any) => (e ? rej(e) : res(d))))
    return d?.details?.joinUrl ?? null
  } catch { return null }
}

const key = (meetingId: string | null) => 'teams_iid_' + (meetingId ?? 'none')
const mem: Record<string, string> = {}
export const getMeetingIid = (m: string | null): string | null => { try { return localStorage.getItem(key(m)) ?? mem[key(m)] ?? null } catch { return mem[key(m)] ?? null } }
export const setMeetingIid = (m: string | null, iid: string | null) => {
  if (iid) mem[key(m)] = iid; else delete mem[key(m)]
  try { iid ? localStorage.setItem(key(m), iid) : localStorage.removeItem(key(m)) } catch { /* ignore */ }
}

/** Open a URL in the system browser (Teams desktop) or a new window (web/mock). */
export async function openExternal(url: string) {
  if (!isMock()) { try { await initTeams(); await app.openLink(url); return } catch { /* fall back */ } }
  window.open(url, '_blank', 'noopener,width=420,height=640')
}
