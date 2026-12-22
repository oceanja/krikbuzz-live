export interface Team {
  key: string
  name: string
  short: string
}

export interface BatterBoard {
  name: string
  runs: number
  balls: number
  fours: number
  sixes: number
}

export interface Board {
  battingTeam: string
  bowlingTeam: string
  bowler: { name: string; overs: string; runs: number; wickets: number }
  partnership: { runs: number; balls: number }
  inningsOver: boolean
  striker: BatterBoard | null
  nonStriker: BatterBoard | null
  target?: number
  need?: number
  ballsLeft?: number
  requiredRate?: number | null
}

export interface Wicket {
  kind: string
  playerOut: string
  fielder: string | null
}

export interface Ball {
  type: 'ball'
  seq: number
  matchId: string
  runNo: number
  innings: number
  over: number
  ball: number
  batter: string
  nonStriker: string
  bowler: string
  runs: number
  extras: { type: 'wide' | 'noball' | 'bye' | 'legbye' | null; runs: number }
  wicket: Wicket | null
  totalRuns: number
  isLegal: boolean
  display: string
  score: { runs: number; wickets: number; overs: string; runRate: number }
  board: Board
  ts: number
  commentary?: { text: string; source: 'ai' | 'fallback' }
  replay?: boolean
}

export interface InningsScore {
  runs: number
  wickets: number
  overs: string
  runRate: number
  team: string
}

export interface PredictionWindow {
  runNo: number
  innings: number
  over: number
  state: 'open' | 'locked' | 'void'
  locksWhen?: string
}

export interface WinProb {
  runNo: number
  teams: Record<string, number>
  sims: number
  after: string
  innings: number
  label: string
}

export interface MatchSnapshot {
  id: string
  title: string
  status: string
  loop: boolean
  intervalMs: number
  runNo: number
  lastSeq: number
  runStartSeq: number
  watching: number
  teams: Team[]
  result: string | null
  winProbability: WinProb | null
  winHistory: Array<Record<string, number | string>>
  battingFirst?: Team
  battingSecond?: Team
  innings: number | null
  innings1?: InningsScore
  innings2?: InningsScore | null
  score: InningsScore | null
  board?: Board | null
  thisOver?: Ball[]
  lastBall?: Ball | null
  currentOver?: { innings: number; over: number } | null
  nextBall?: { innings: number; over: number } | null
  ballsLeftInOver?: number
  predictionWindow?: PredictionWindow
}

export interface MatchListItem {
  id: string
  title: string
  status: string
  isDemo: boolean
  teams: Team[]
  runNo: number
  lastSeq: number
  score: InningsScore | null
  innings: number | null
  innings1: InningsScore | null
  result: string | null
  watching: number
}

export interface ChatMsg {
  id: number
  userId: number
  name: string
  text: string
  time: string
}

export interface Highlight {
  title: string
  text: string
  seqs: number[]
}

export interface InningsSummary {
  runNo: number
  innings: number
  totals: { team: string; runs: number; wickets: number; overs: string; runRate: number }
  highlights: Highlight[]
  text: string
  source: 'ai' | 'fallback'
  target?: number | null
}

export interface OverResult {
  runNo: number
  innings: number
  over: number
  runs: number
  bucket: string
  predictionsScored: number
}

export interface LeaderRow {
  rank: number | null
  userId: number
  name: string
  points: number
  predictions: number
  exact: number
}

export interface User {
  id: number
  email: string
  name: string
  role: 'fan' | 'admin'
}

export interface AskAnswer {
  question: string
  answer: string
  answerable: boolean
  intent: string
  router: 'ai' | 'rules'
  computedBy: string | null
  data: Record<string, unknown>
  evidence: { seq: number; innings: number; label: string }[]
  evidenceCount: number
}

export interface Prediction {
  id: number
  runNo: number
  innings: number
  over: number
  bucket: string
  status: 'pending' | 'scored' | 'void'
  overRuns: number | null
  points: number | null
}
