export type TennisSurface = "Hard" | "Clay" | "Grass";
export type TennisSurfaceKey = "Overall" | TennisSurface;
export type TennisTour = "ATP" | "WTA" | "CHALLENGER";

export interface TennisSurfaceStat {
  elo: number;
  matches: number;
  servePtsSample: number;
  spw: number;
  rpw: number;
  ace: number;
  df: number;
  firstIn: number;
  firstWon: number;
  secondWon: number;
  bpSaved: number;
  bpConv: number;
  hold: number;
  brk: number;
}

export interface TennisRecentMatch {
  date: string;
  tournament: string;
  surface: string;
  round: string;
  opponent: string;
  opponentRank: number | null;
  result: "W" | "L";
  score: string;
}

export interface TennisTourneyMatch {
  date: string;
  round: string;
  opponent: string;
  opponentRank: number | null;
  result: "W" | "L";
  score: string;
}

export interface TennisTourneyEdition {
  year: number;
  roundReached: string;
  wins: number;
  losses: number;
  matches: TennisTourneyMatch[];
}

export interface TennisTourneyHistory {
  tournament: string;
  wins: number;
  losses: number;
  winPct: number;
  appearances: number;
  titles: number;
  bestRound: string;
  editions: TennisTourneyEdition[];
}

export interface TennisMatchPlayer {
  id: string;
  name: string;
  country: string;
  hand: string;
  age: number | null;
  heightCm: number | null;
  rank: number | null;
  rankPoints: number | null;
  eloOverall: number;
  eloSurface: number;
  win10Pct: number;
  l10Record: string;
  form10: number;
  min7: number;
  min14: number;
  restDays: number;
  surfaceStats: Record<TennisSurfaceKey, TennisSurfaceStat>;
  tourneyHistory: TennisTourneyHistory;
  recentMatches: TennisRecentMatch[];
}

export interface TennisH2HMeeting {
  date: string;
  tournament: string;
  surface: TennisSurface | string;
  round: string;
  score: string;
  winnerSide: "A" | "B";
  winnerName: string;
}

export interface TennisH2H {
  aWins: number;
  bWins: number;
  total: number;
  bySurface: Record<TennisSurface, { aWins: number; bWins: number }>;
  meetings: TennisH2HMeeting[];
}

export interface TennisSetLine {
  line: number;
  overProb: number;
  underProb: number;
  overFairOdds: number;
  underFairOdds: number;
}

export interface TennisGameLine {
  line: number;
  overProb: number;
  underProb: number;
  overFairOdds: number;
  underFairOdds: number;
  isVegasLine: boolean;
}

export interface TennisPredictionsBlock {
  winner: {
    pA: number;
    pB: number;
    fairOddsA: number;
    fairOddsB: number;
    pickSide: "A" | "B";
    pickProb: number;
    vegasOddsA: number | null;
    vegasOddsB: number | null;
    edgeA: number | null;
    edgeB: number | null;
    confidence: number;
    grade: string;
    units: number;
  };
  totalSets: {
    expectedSets: number;
    exactScores: Array<{ score: string; prob: number }>;
    setLines: TennisSetLine[];
    pickSummary: string;
  };
  totalGames: {
    expectedGames: number;
    keyLine: number;
    keyOverProb: number;
    keyUnderProb: number;
    keyPick: "OVER" | "UNDER";
    gameLines: TennisGameLine[];
  };
  eachWinsSet: {
    pAWinsSet: number;
    pBWinsSet: number;
    fairOddsA: number;
    fairOddsB: number;
  };
  bothWinSet: {
    yesProb: number;
    noProb: number;
    fairOddsYes: number;
    fairOddsNo: number;
    pick: "Yes" | "No";
  };
  set1Winner: {
    pA: number;
    pB: number;
    fairOddsA: number;
    fairOddsB: number;
    pickSide: "A" | "B";
  };
}

export interface TennisVegasOdds {
  bookmaker: string | null;
  moneylineA: number | null;
  moneylineB: number | null;
  impliedA: number | null;
  impliedB: number | null;
  totalGamesLine: number | null;
  overOdds: number | null;
  underOdds: number | null;
  totPickSide: "OVER" | "UNDER" | null;
  totEdgePct: number | null;
}

export interface TennisMatch {
  matchId: string;
  source: string;
  tour: TennisTour;
  gender: "m" | "w";
  tournament: string;
  surface: TennisSurface;
  indoor: boolean;
  tier: number;
  round: string;
  bestOf: number;
  formatNote: string | null;
  date: string;
  startTimeUtc: string;
  startTimeEt: string;
  status: "upcoming" | "live" | "final";
  actual: {
    score: string;
    winnerSide: "A" | "B" | null;
    winnerName: string | null;
  } | null;
  playerA: TennisMatchPlayer;
  playerB: TennisMatchPlayer;
  h2h: TennisH2H;
  predictions: TennisPredictionsBlock;
  vegas: TennisVegasOdds | null;
  hasVegasOdds: boolean;
}

export interface TennisDateEntry {
  date: string;
  label: string;
  count: number;
  isToday: boolean;
  isYesterday: boolean;
}

export interface TennisMatchesPayload {
  generatedAt: string;
  todayDate: string;
  dates: TennisDateEntry[];
  summary: {
    totalMatches: number;
    upcomingCount: number;
    liveCount: number;
    finalCount: number;
    tours: {
      ATP: number;
      WTA: number;
      CHALLENGER: number;
    };
    hasVegasOdds: boolean;
    activeOddsSports: string[];
    ltaEnabled: boolean;
    testAcc: number;
    testMatches: number;
  };
  matches: TennisMatch[];
}

export interface TennisExplorerPlayer {
  id: string;
  name: string;
  tour: TennisTour;
  gender: "m" | "w";
  country: string;
  hand: string;
  age: number | null;
  heightCm: number | null;
  rank: number | null;
  rankPoints: number | null;
  eloOverall: number;
  eloHard: number;
  eloClay: number;
  eloGrass: number;
  win10Pct: number;
  l10Record: string;
  surfaceStats: Record<TennisSurfaceKey, TennisSurfaceStat>;
  topTournaments: TennisTourneyHistory[];
  recentMatches: TennisRecentMatch[];
}

export interface TennisExplorerH2HPair {
  gender: "m" | "w";
  p1Id: string;
  p2Id: string;
  p1Name: string;
  p2Name: string;
  p1Wins: number;
  p2Wins: number;
  total: number;
  bySurface: Record<TennisSurface, { p1: number; p2: number }>;
  meetings: TennisH2HMeeting[];
}

export interface TennisPlayersPayload {
  generatedAt: string;
  playerCount: number;
  h2hPairCount: number;
  surfaceMu: Record<string, number>;
  players: TennisExplorerPlayer[];
  h2hPairs: Record<string, TennisExplorerH2HPair>;
}

export interface TennisResearchPayload {
  generatedAt: string;
  split: {
    warmup: string;
    train: string;
    valid: string;
    test: string;
    nTrain: number;
    nValid: number;
    nTest: number;
  };
  winner: {
    fullAcc: number;
    fullLogloss: number;
    brier: number;
    eloAcc: number;
    eloLogloss: number;
    rankAcc: number;
    rankLogloss: number;
    coinLogloss: number;
    byTour: Array<{ tour: string; acc: number; logloss: number }>;
    reliability: Array<{ bucket: string; n: number; predPct: number; actualPct: number }>;
  };
  topFeatures: Array<{ feature: string; label: string; importance: number }>;
  groupAblation: Array<{
    group: string;
    label: string;
    deltaIfRemoved: number;
    onlyAcc: number;
    onlyLogloss: number;
  }>;
  markovDayForm: {
    sigRel: number;
    sigTot: number;
    bothWinSet: {
      baseLogloss: number;
      directLogloss: number;
      markovLogloss: number;
      blendLogloss: number;
      actualRatePct: number;
    };
    totalGames: {
      baseMae: number;
      directMae: number;
      markovMae: number;
      blendMae: number;
    };
    set1: {
      markovLogloss: number;
      matchProbLogloss: number;
    };
    overUnder: Array<{
      key: string;
      bestOf: number;
      line: number;
      overRate: number;
      baseLogloss: number;
      markovLogloss: number;
      directLogloss: number;
      blendLogloss: number;
    }>;
  };
  takeaways: string[];
}

export interface TennisCalendarEvent {
  id: string;
  season: number;
  tour: TennisTour;
  name: string;
  startDate: string;
  endDate: string;
  month: number;
  monthLabel: string;
  surface: TennisSurface;
  level: string;
  isMajor: boolean;
  indoor: boolean | null;
  venue: string | null;
  status: "active" | "upcoming" | "completed";
  defendingChampion: string | null;
  champion: string | null;
  runnerUp: string | null;
  finalScore: string | null;
  activeMatchCount: number;
  slateTourneyName: string | null;
}

export interface TennisCalendarPayload {
  generatedAt: string;
  todayDate: string;
  seasons: number[];
  defaultSeason: number;
  totalEvents: number;
  events: TennisCalendarEvent[];
}

