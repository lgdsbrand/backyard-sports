export interface GoalieSnapshot {
  playerId: number;
  name: string;
  headshot: string;
  isBackup: boolean;
  projectionNote: string;
  record: string;
  startsThisSeason: number;
  savePct2Yr: number;
  savePctThisYr?: number;
  gsax60ThisYr: number;
  gsax602Yr: number;
  gsax60PrevYr: number;
  hdGsax602Yr?: number;
}

export interface KeyFactor {
  feature: string;
  label: string;
  category: string;
  favors: string;
  impact: number;
  signedHomeImpact: number;
}

export interface GameContext {
  homeElo: number;
  awayElo: number;
  homeRestDays: number;
  awayRestDays: number;
  homeB2B: boolean;
  awayB2B: boolean;
  homeXgPct: number;
  awayXgPct: number;
  homeCorsiPct: number;
  awayCorsiPct: number;
  homeL10: string;
  awayL10: string;
}

export interface VegasOdds {
  provider: string;
  details: string;
  homeML: number | null;
  awayML: number | null;
  homeOpenML: number | null;
  awayOpenML: number | null;
  homeImpliedProb: number | null;
  awayImpliedProb: number | null;
  homeNoVigProb: number | null;
  awayNoVigProb: number | null;
  homeSpread: number | null;
  awaySpread: number | null;
  homeSpreadOdds: number | null;
  awaySpreadOdds: number | null;
  overUnder: number | null;
  overOdds: number | null;
  underOdds: number | null;
  overNoVigProb: number | null;
  underNoVigProb: number | null;
}

export interface TotalsPrediction {
  projectedTotal: number;
  line: number;
  pick: "OVER" | "UNDER";
  overProb: number;
  underProb: number;
  edge: number | null;
  confidenceScore: number;
  grade: string;
  recommendedUnits: number;
}

export interface Btts2Stats {
  prob: number;
  isHighlight: boolean;
  awayScored2L10: number;
  awayAllowed2L10: number;
  awayBtts2L10: number;
  awayL10Games: number;
  homeScored2L10: number;
  homeAllowed2L10: number;
  homeBtts2L10: number;
  homeL10Games: number;
  h2hBtts2Hits: number;
  h2hGames: number;
}

export interface GameOutcome {
  awayGoals: number;
  homeGoals: number;
  totalGoals: number;
  actualWinner: string;
  mlResult: "HIT" | "MISS";
  mlUnits: number;
  ouResult: "HIT" | "MISS" | "PUSH";
  ouUnits: number;
  btts2Actual?: boolean;
}

export interface TeamBettingSplits {
  atsOverall: string;
  atsHome: string;
  atsAway: string;
  atsL10: string;
  ouOverall: string;
  ouHome: string;
  ouAway: string;
  ouL10: string;
  avgTotalGoals: number;
  avgGF: number;
  avgGA: number;
  scored2L10?: number;
  allowed2L10?: number;
  btts2L10?: number;
  l10Games?: number;
  scored2L10Pct?: number;
  btts2L10Pct?: number;
}

export interface TeamLast10Game {
  gameId: number;
  date: string;
  homeTeam: string;
  awayTeam: string;
  homeGoals: number;
  awayGoals: number;
  winner: string;
  winnerLogo: string;
  opponent: string;
  isHome: boolean;
  teamGoals: number;
  oppGoals: number;
  totalGoals: number;
  btts2Hit: boolean;
  won: boolean;
  spread: number;
  atsResult: "W" | "L";
  ouLine: number;
  ouResult: "O" | "U" | "P";
  ouDisplay: string;
  mlDisplay: string;
  hsog: number;
  asog: number;
  hpp: string;
  app: string;
  goalieName: string;
  goalieBackup: boolean;
}

export interface HeadToHeadGame {
  gameId: number;
  date: string;
  awayTeam: string;
  homeTeam: string;
  awayGoals: number;
  homeGoals: number;
  totalGoals: number;
  btts2Hit: boolean;
  winner: string;
  winnerLogo: string;
  mlDisplay: string;
  ouDisplay: string;
  ouLine: number;
  hsog: number;
  asog: number;
  hpp: string;
  app: string;
  awayGoalie: string;
  homeGoalie: string;
}

export interface HeadToHeadSummary {
  games: number;
  awayWins: number;
  homeWins: number;
  avgTotal: number;
  overs6: number;
  unders6: number;
  pushes6: number;
  btts2Hits: number;
}

export interface MatchupDetails {
  awayBettingSplits: TeamBettingSplits | null;
  homeBettingSplits: TeamBettingSplits | null;
  awayLast10: TeamLast10Game[];
  homeLast10: TeamLast10Game[];
  headToHead: HeadToHeadGame[];
  h2hSummary: HeadToHeadSummary;
}

export interface PredictedGame {
  gameId: number;
  date: string;
  startTimeUTC: string;
  gameState: string;
  isCompleted: boolean;
  venue: string;
  awayTeam: string;
  awayTeamName: string;
  awayLogo: string;
  awayRecord: string;
  awaySplitRecord: string;
  awayL10: string;
  homeTeam: string;
  homeTeamName: string;
  homeLogo: string;
  homeRecord: string;
  homeSplitRecord: string;
  homeL10: string;
  homeWinProb: number;
  awayWinProb: number;
  homeFairOdds: string;
  awayFairOdds: string;
  predictedWinner: string;
  confidence: number;
  confidenceTier: string;
  confidenceScore: number;
  confidenceGrade: string;
  recommendedUnits: number;
  mlEdge: number | null;
  subModels: {
    logregSelected: number;
    logregAll56: number;
    lgbm: number;
  };
  vegas: VegasOdds | null;
  totals: TotalsPrediction;
  btts2: Btts2Stats;
  outcome: GameOutcome | null;
  homeGoalie: GoalieSnapshot;
  awayGoalie: GoalieSnapshot;
  context: GameContext;
  keyFactors: KeyFactor[];
  details: MatchupDetails;
}

export interface SuggestedPlayRules {
  minConfidence: number;
  minEdge: number;
  minOdds: number;
  maxOdds: number;
}

export interface PredictionsPayload {
  generatedAt: string;
  season: string;
  slateDate: string;
  yesterdayDate: string;
  upcomingDates: string[];
  totalHistoricalGames: number;
  historicalTeamGamesMatched: number;
  defaultRules: SuggestedPlayRules;
  games: PredictedGame[];
}

export interface SnapshotMarketStat {
  market: string;
  wins: number;
  losses: number;
  pushes: number;
  winPct: number;
  netUnits: number;
  roiPct: number;
}

export interface CumulativeUnitsPoint {
  date: string;
  mlUnits: number;
  ouUnits: number;
  suggestedUnits: number;
}

export interface SuggestedLedgerRow {
  gameId: number;
  date: string;
  matchup: string;
  score: string;
  market: string;
  play: string;
  odds: string;
  modelProb: number;
  edge: number | null;
  confidenceScore: number;
  grade: string;
  units: number;
  result: "WIN" | "LOSS" | "PUSH";
  netUnits: number;
}

export interface SnapshotPayload {
  generatedAt: string;
  season: string;
  oddsProvider: string;
  defaultRules: SuggestedPlayRules;
  moneyline: SnapshotMarketStat;
  overUnder: SnapshotMarketStat;
  suggestedPlays: SnapshotMarketStat & { totalUnitsRisked: number };
  btts2HighConf?: {
    wins: number;
    losses: number;
    winPct: number;
    games: number;
  };
  yesterdayRecap: {
    date: string;
    games: number;
    mlWins: number;
    mlLosses: number;
    mlNetUnits: number;
    ouWins: number;
    ouLosses: number;
    ouPushes: number;
    ouNetUnits: number;
    suggestedWins: number;
    suggestedLosses: number;
    suggestedNetUnits: number;
  };
  marketBreakdown: SnapshotMarketStat[];
  cumulativeUnitsCurve: CumulativeUnitsPoint[];
  recentSuggestedLedger: SuggestedLedgerRow[];
}

export interface ModelMetricRow {
  id: string;
  name: string;
  logLoss5yr: number;
  brier5yr: number;
  accuracy5yr: number;
  auc5yr: number;
  games5yr: number;
  logLoss2026: number;
  brier2026: number;
  accuracy2026: number;
  auc2026: number;
  games2026: number;
}

export interface SeasonBreakdownRow {
  season: string;
  seasonYear: number;
  isCurrentYTD: boolean;
  games: number;
  homeWinRate: number;
  ensembleLogLoss: number;
  ensembleAccuracy: number;
  ensembleAuc: number;
  ensembleBrier: number;
  selectedLogLoss: number;
  all56LogLoss: number;
  eloLogLoss: number;
  baselineLogLoss: number;
  gainVsBaselineMn: number;
}

export interface CalibrationBin {
  binLabel: string;
  predictedMean: number;
  actualRate: number;
  count: number;
}

export interface ConfidenceTierRow {
  tier: string;
  games: number;
  avgPredicted: number;
  actualWinRate: number;
}

export interface BacktestPayload {
  generatedAt: string;
  evalSeasons5yr: string[];
  currentSeason: string;
  models: ModelMetricRow[];
  seasonBreakdown: SeasonBreakdownRow[];
  calibrationBins: CalibrationBin[];
  confidenceTiers: ConfidenceTierRow[];
  totalsMae5yr?: number;
  totalsMae2026?: number;
  ensembleWeights: {
    logregSelected: number;
    logregAll56: number;
    lgbmSelected: number;
  };
}

export interface FeatureRankingRow {
  feature: string;
  label: string;
  category: string;
  description: string;
  logLossGain5yr: number;
  logLossGain2026: number;
  auc5yr: number;
  auc2026: number;
  acc5yr: number;
  seasonsPositive: number;
  totalSeasons: number;
  selected: boolean;
  selectionOrder: number | null;
}

export interface CategoryAblationRow {
  category: string;
  featureCount: number;
  standaloneGain5yr: number;
  standaloneGain2026: number;
  standaloneAuc5yr: number;
  standaloneAuc2026: number;
  uniqueGain5yr: number;
  uniqueGain2026: number;
}

export interface SelectionCurvePoint {
  step: number;
  feature: string;
  label: string;
  category: string;
  logLoss5yr: number;
  deltaMilliNats: number;
}

export interface SelectedWeightRow {
  feature: string;
  label: string;
  category: string;
  weight: number;
}

export interface FeatureAnalysisPayload {
  generatedAt: string;
  totalFeatures: number;
  selectedCount: number;
  featureRankings: FeatureRankingRow[];
  categoryAblation: CategoryAblationRow[];
  selectionCurve: SelectionCurvePoint[];
  selectedWeights: SelectedWeightRow[];
}

export interface PowerRankingTeam {
  rank: number;
  team: string;
  teamName: string;
  teamLogo: string;
  conference: string;
  division: string;
  record: string;
  homeRecord?: string;
  roadRecord?: string;
  points: number;
  pointPctg: number;
  goalDiff: number;
  l10: string;
  streak: string;
  elo: number;
  powerScore: number;
  xgPct5v5: number;
  corsiPct5v5: number;
  hdXgPct: number;
  ppPct: number;
  pkPct: number;
  teamGsax60: number;
  atsOverall?: string;
  ouOverall?: string;
  primaryGoalie: {
    playerId: number;
    name: string;
    headshot: string;
    starts: number;
    savePct2Yr: number;
    gsax602Yr: number;
    gsax60ThisYr: number;
  };
}

export interface RecentGameLogRow {
  gameId: number;
  date: string;
  awayTeam: string;
  homeTeam: string;
  awayGoals: number;
  homeGoals: number;
  awayGoalie: string;
  homeGoalie: string;
  awayGoalieBackup: boolean;
  homeGoalieBackup: boolean;
  homeWinProb: number;
  predictedWinner: string;
  actualWinner: string;
  confidence: number;
  correct: boolean;
}

export interface PowerRankingsPayload {
  generatedAt: string;
  season: string;
  teams: PowerRankingTeam[];
  recentGamesLog: RecentGameLogRow[];
}

export type PropMarketKey =
  | "sog"
  | "points"
  | "goals"
  | "assists"
  | "blocks"
  | "hits"
  | "pim"
  | "toi"
  | "sog_bs"
  | "p_pim"
  | "saves";

export interface PropHitBucket {
  hit: number;
  total: number;
  pct: number | null;
  avg: number | null;
}

export interface PropBookLine {
  line: number;
  overOdds: number | null;
  underOdds: number | null;
  openOverOdds: number | null;
  isPrimary: boolean;
}

export interface CompactPlayerLog {
  d: string;   // gameDate YYYY-MM-DD
  o: string;   // opponentTeamAbbrev
  h: 0 | 1;    // 1 = Home, 0 = Away
  g: number;   // goals
  a: number;   // assists
  p: number;   // points
  s: number;   // shots on goal (or shotsAgainst for goalies)
  b: number;   // blocked shots
  hi: number;  // hits
  pm: number;  // penalty minutes
  t: number;   // time on ice (minutes)
  sv?: number; // goalie saves
  ga?: number; // goalie goals against
}

export interface PlayerMarketRate {
  mu: number;
  varRatio: number;
  std: number;
  defRank: number;
}

export interface PropPlayerProfile {
  key: string;
  playerId: number;
  name: string;
  team: string;
  opponent: string;
  isHome: boolean;
  position: "C" | "LW" | "RW" | "D" | "G";
  headshot: string;
  gameId: number;
  date: string;
  startTimeUTC: string;
  matchup: string;
  gp: number;
  avgToi: number;
  injuryStatus: string;
  oppOverallDefRank: number;
  logs: CompactPlayerLog[];
  h2hLogs: CompactPlayerLog[];
  rates: Record<string, PlayerMarketRate>;
  bookLines: Record<string, PropBookLine[]>;
}

export interface PlayerPropRow {
  id: string;
  playerKey: string;
  playerId: number;
  name: string;
  headshot: string;
  team: string;
  opponent: string;
  isHome: boolean;
  position: "C" | "LW" | "RW" | "D" | "G";
  gameId: number;
  date: string;
  matchup: string;
  market: PropMarketKey;
  marketLabel: string;
  marketShort: string;
  line: number;
  oppDefRank: number;
  oppOverallDefRank: number;
  overChance: number;
  underChance: number;
  overOdds: number | null;
  underOdds: number | null;
  openOverOdds: number | null;
  fairOverOdds: number;
  fairUnderOdds: number;
  overEdge: number | null;
  underEdge: number | null;
  hasBookOdds: boolean;
  projected: number;
  l5: PropHitBucket;
  l10: PropHitBucket;
  l20: PropHitBucket;
  h2h: PropHitBucket;
  szn: PropHitBucket;
}

export interface DefVsPosStat {
  avg: number;
  rank: number;
  leagueAvg: number;
  leagueMin: number;
  leagueMax: number;
}

export interface TeamDefenseVsPos {
  team: string;
  gamesPlayed: number;
  overallRank: number;
  positions: Record<string, Record<string, DefVsPosStat>>;
}

export interface PropInjuryImpact {
  gp: number;
  gPg?: number;
  aPg?: number;
  ptsPg?: number;
  sogPg?: number;
  blkPg?: number;
  hitPg?: number;
  toiPg?: number;
  savePct?: number | null;
  isKeyPlayer: boolean;
  specialty: string;
  category: string;
  impactNote: string;
}

export interface PropInjuryItem {
  name: string;
  position: string;
  status: string;
  comment: string;
  team: string;
  impact?: PropInjuryImpact;
}

export interface PropSlateGame {
  gameId: number;
  date: string;
  startTimeUTC: string;
  awayTeam: string;
  homeTeam: string;
  awayLogo: string;
  homeLogo: string;
  matchup: string;
  awayGoalie: GoalieSnapshot | null;
  homeGoalie: GoalieSnapshot | null;
  injuries: {
    away: PropInjuryItem[];
    home: PropInjuryItem[];
  };
}

export interface PlayerPropsPayload {
  generatedAt: string;
  season: string;
  dates: string[];
  totalProps: number;
  totalWithBookOdds: number;
  games: PropSlateGame[];
  defenseVsPos: Record<string, TeamDefenseVsPos>;
  players: Record<string, PropPlayerProfile>;
  props: PlayerPropRow[];
}

