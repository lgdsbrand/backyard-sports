export interface CbbTeamRecord {
  overall: string;
  splitLabel: string;
  split: string;
  home: string;
  away: string;
  conf: string;
  last10: string;
  ats: string;
  ou: string;
  adjEmRank: number | null;
  apRank: number | null;
}

export interface CbbTeamSummary {
  id: number;
  abbrev: string;
  name: string;
  displayName: string;
  conference: string;
  logo: string;
  color: string;
  apRank: number | null;
  adjEmRank: number | null;
  adjO: number;
  adjD: number;
  adjEM: number;
  tempo: number;
  restDays: number;
  isB2B: boolean;
  s5Porpag: number;
  top8Porpag: number;
  dPorpag: number;
  missingPorpag: number;
  record: CbbTeamRecord;
}

export type CbbTier = "BEST ANGLE" | "LEAN" | "WATCHLIST";

export interface CbbMoneylinePred {
  pickSide: "home" | "away";
  pickTeam: string;
  pickLabel: string;
  homeWinProb: number;
  awayWinProb: number;
  pickProb: number;
  marketProb: number;
  homeOdds?: number | null;
  awayOdds?: number | null;
  pickOdds: number;
  edgePct: number;
  tier: CbbTier;
  confidence?: number;
  grade?: string;
  units?: number;
}

export interface CbbSpreadPred {
  pickSide: "home" | "away";
  pickTeam: string;
  pickLabel: string;
  bookHomeSpread?: number | null;
  openHomeSpread?: number | null;
  evalSpread?: number;
  estHomeSpread?: number;
  pickLine: number;
  pickProb: number;
  edgePts: number;
  edgePct: number;
  tier: CbbTier;
  confidence?: number;
  grade?: string;
  units?: number;
}

export interface CbbTotalPred {
  pickSide: "OVER" | "UNDER";
  pickLabel: string;
  bookTotal?: number | null;
  openTotal?: number | null;
  evalTotal?: number;
  estTotal?: number;
  pickProb: number;
  edgePts: number;
  edgePct: number;
  tier: CbbTier;
  confidence?: number;
  grade?: string;
  units?: number;
}

export interface CbbBestAngle {
  market: "MONEYLINE" | "SPREAD" | "TOTAL";
  title: string;
  pickLabel: string;
  prob: number;
  marketProb: number;
  edgePct: number;
  odds: number;
  confidence: number;
  grade: string;
  units: number;
  score: number;
}

export interface CbbEvidenceStat {
  label: string;
  awayDisplay: string;
  homeDisplay: string;
  advantage: "home" | "away" | "even";
  isCore: boolean;
}

export interface CbbPlayerCard {
  athleteId: number;
  espnId: string;
  name: string;
  position: string;
  headshot: string;
  games: number;
  startRate: number;
  minShare: number;
  minPg: number;
  porpag: number;
  dPorpag: number;
  twoWay: number;
  usage: number;
  ortg: number;
  drtg: number;
  netRtg: number;
  efgPct: number;
  tsPct: number;
  ppg: number;
  rpg: number;
  apg: number;
  gameScore: number;
  starter: boolean;
  injuryStatus: "OUT" | "GTD" | null;
  injuryDetail: string;
}

export interface CbbMissingPlayer {
  name: string;
  position: string;
  porpag: number;
  ppg: number;
  minPg: number;
  status: string | null;
  detail: string;
}

export interface CbbLast10Game {
  date: string;
  opponent: string;
  isHome: boolean;
  myPts: number;
  oppPts: number;
  h1: string | null;
  won: boolean;
  margin: number;
  ats: string;
  ou: string;
  conf: boolean;
}

export interface CbbH2HGame {
  date: string;
  season: string;
  homeTeamId: number;
  awayTeamId: number;
  homeTeam: string;
  awayTeam: string;
  homePoints: number;
  awayPoints: number;
  h1Score: string | null;
  neutralSite: boolean;
}

export interface CbbActualOutcome {
  homeScore: number;
  awayScore: number;
  h1HomeScore: number | null;
  h1AwayScore: number | null;
  fgMlHit: boolean;
  fgSpreadHit: boolean | null;
  fgTotalHit: boolean | null;
  h1MlHit: boolean | null;
  h1SpreadHit: boolean | null;
  h1TotalHit: boolean | null;
}

export interface CbbGame {
  gameId: number;
  espnId: string;
  date: string;
  startTimeEt: string;
  startDateIso: string;
  status: "final" | "live" | "scheduled";
  neutralSite: boolean;
  conferenceGame: boolean;
  venue: string;
  provider: string;
  hasBookOdds: boolean;
  sortScore: number;
  awayTeam: CbbTeamSummary;
  homeTeam: CbbTeamSummary;
  fullGame: {
    projAwayScore: number;
    projHomeScore: number;
    projMargin: number;
    projTotal: number;
    moneyline: CbbMoneylinePred;
    spread: CbbSpreadPred;
    total: CbbTotalPred;
  };
  firstHalf: {
    projAwayScore: number;
    projHomeScore: number;
    projMargin: number;
    projTotal: number;
    moneyline: CbbMoneylinePred;
    spread: CbbSpreadPred;
    total: CbbTotalPred;
  };
  bestAngle: CbbBestAngle;
  lineMovementText: string;
  evidenceStats: CbbEvidenceStat[];
  lineups: {
    away: CbbPlayerCard[];
    home: CbbPlayerCard[];
    awayMissing: CbbMissingPlayer[];
    homeMissing: CbbMissingPlayer[];
  };
  awayLast10: CbbLast10Game[];
  homeLast10: CbbLast10Game[];
  h2h: CbbH2HGame[];
  actual: CbbActualOutcome | null;
}

export interface CbbDateTab {
  date: string;
  label: string;
  count: number;
  isToday: boolean;
  isYesterday: boolean;
}

export interface CbbPredictionsPayload {
  generatedAt: string;
  season: string;
  todayDate: string;
  yesterdayDate: string;
  dates: CbbDateTab[];
  games: CbbGame[];
}

export interface CbbBettingSplit {
  bets: number;
  wins: number;
  losses: number;
  pushes?: number;
  winPct: number;
  units: number;
  roiPct: number;
}

export interface CbbArenaModel {
  key: string;
  name: string;
  logLoss?: number;
  brier?: number;
  accuracy?: number;
  auc?: number;
  roi?: CbbBettingSplit | null;
  mae?: number;
  rmse?: number;
  residStd?: number;
  betting?: {
    all: CbbBettingSplit;
    strong: CbbBettingSplit;
    strongThreshold: string;
  };
}

export interface CbbMarketBacktest {
  marketKey: string;
  marketLabel: string;
  task: "classification" | "regression";
  gamesEvaluated: number;
  winner: CbbArenaModel;
  residStd?: number;
  arena: CbbArenaModel[];
  bySeason: Array<{
    season: string;
    games: number;
    logLoss?: number;
    brier?: number;
    accuracy?: number;
    auc?: number;
    roi?: CbbBettingSplit | null;
    mae?: number;
    rmse?: number;
    betting?: {
      all: CbbBettingSplit;
      strong: CbbBettingSplit;
      strongThreshold: string;
    };
  }>;
  blendWeights: Record<string, number>;
}

export interface CbbBacktestPayload {
  generatedAt: string;
  seasonsTrained: string[];
  testSeasons: string[];
  totalGamesDataset: number;
  markets: {
    fg_ml: CbbMarketBacktest;
    fg_spread: CbbMarketBacktest;
    fg_total: CbbMarketBacktest;
    h1_ml: CbbMarketBacktest;
    h1_spread: CbbMarketBacktest;
    h1_total: CbbMarketBacktest;
  };
}

export interface CbbFeatureAnalysisPayload {
  generatedAt: string;
  gamesEvaluated: number;
  testSeasons: string[];
  fullModelSummary: {
    mlLogLoss: number;
    mlAuc: number;
    spreadMae: number;
    totalMae: number;
  };
  categoryAblation: Array<{
    category: string;
    featureCount: number;
    standaloneMlGainMN: number;
    standaloneAuc: number;
    uniqueMlGainMN: number;
    standaloneSpreadMaeGain: number;
    uniqueSpreadMaeGain: number;
    standaloneTotalMaeGain: number;
    uniqueTotalMaeGain: number;
  }>;
  featureRankings: Array<{
    rank: number;
    feature: string;
    label: string;
    category: string;
    primaryMarket: string;
    mlGainMN: number;
    mlAuc: number;
    spreadMaeGain: number;
    totalMaeGain: number;
    lgbImportancePct: number;
    seasonsPositive: number;
    totalSeasons: number;
    lineupCore: boolean;
  }>;
}

export interface CbbSnapshotPayload {
  generatedAt: string;
  season: string;
  yesterdayDate: string;
  yesterday: {
    games: number;
    fgMl: { wins: number; losses: number; winPct: number };
    fgSpread: { wins: number; losses: number; winPct: number };
    fgTotal: { wins: number; losses: number; winPct: number };
    h1Ml: { wins: number; losses: number; winPct: number };
    h1Spread: { wins: number; losses: number; winPct: number };
    h1Total: { wins: number; losses: number; winPct: number };
  };
  seasonYtd: Record<string, unknown>;
}
