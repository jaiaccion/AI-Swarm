const P: Record<string, string> = {
  dashboard: 'M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z',
  agent: 'M12 3a4 4 0 100 8 4 4 0 000-8zM4 21c0-4 4-6 8-6s8 2 8 6',
  swarm: 'M12 2l9 5v10l-9 5-9-5V7zM12 22V12M3 7l9 5 9-5',
  run: 'M5 3l14 9-14 9z',
  interview: 'M4 4h16v12H8l-4 4zM8 9h8M8 12h5',
  approval: 'M5 12l4 4 10-10M3 3h18v18H3z',
  audit: 'M6 2h9l5 5v15H6zM9 12h8M9 16h8M9 8h4',
  graph: 'M6 6a2 2 0 100 .01M18 8a2 2 0 100 .01M12 18a2 2 0 100 .01M7.5 7l3.5 9M16.5 9.5L13 16.5M8 6l8 2',
  plug: 'M9 2v6M15 2v6M6 8h12v4a6 6 0 01-12 0zM12 18v4',
  settings: 'M12 9a3 3 0 100 6 3 3 0 000-6zM19 12l2-1-2-4-2 1-2-1-1-2H9L8 7 6 8 4 7l-2 4 2 1v0l-2 1 2 4 2-1 2 1 1 2h4l1-2 2-1 2 1 2-4z',
}
export const Icon = ({ n }: { n: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={P[n] || P.dashboard} /></svg>
)
