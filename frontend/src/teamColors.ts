export const TEAM_COLORS: Record<string, string> = {
  bolts:    '#3b82f6',
  monsoons: '#22c55e',
  tigers:   '#f59e0b',
  kites:    '#e11d48',
}

export function teamColor(key?: string): string {
  return (key && TEAM_COLORS[key]) ?? '#ffd23f'
}
