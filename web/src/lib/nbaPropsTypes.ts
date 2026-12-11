export type NbaPropMarket =
  | "pts"
  | "reb"
  | "ast"
  | "tpm"
  | "pra"
  | "pr"
  | "pa"
  | "ra"
  | "blk"
  | "stl";

export interface NbaHitSplit {
  hits: number;
  total: number;
  pct: number | null;
  avg: number | null;
}

export interface NbaGameLogEntry {
  eventId: string;
  date: string;
  opp: string;
  isHome: boolean;
  result: string;
  min: number;
  pts: number;
  reb: number;
  ast: number;
  tpm: number;
  tpa: number;
  fga: number;
  blk: number;
  stl: number;
  to: number;
}

export interface NbaPosVsOppEntry {
  date: string;
  name: string;
  team: string;
  pos: string;
  min: number;
  pts: number;
  reb: number;
  ast: number;
  tpm: number;
  pra: number;
  blk: number;
  stl: number;
}

export interface NbaOutTeammate {
  name: string;
  pos: string;
  ppg: number;
  apg: number;
  rpg: number;
  status: string;
}

export interface NbaPlayerDossier {
  playerKey: string;
  athleteId: string;
  gameId: string;
  date: string;
  timeLabel: string;
  shortTime: string;
  venue: string;
  name: string;
  shortName: string;
  jersey: string;
  pos: string;
  posGroup: "G" | "F" | "C";
  height: string;
  weight: string;
  age: number | null;
  headshot: string;
  team: string;
  teamName: string;
  teamLogo: string;
  teamColor: string;
  opponent: string;
  oppName: string;
  oppLogo: string;
  isHome: boolean;
  injuryStatus: string | null;
  injuryDetail: string;
  outTeammates: NbaOutTeammate[];
  seasonAvgs: {
    min: number;
    pts: number;
    reb: number;
    ast: number;
    tpm: number;
    pra: number;
  };
  oppDefense: {
    defRating: number;
    defRank: number;
    pace: number;
    paceRank: number;
    dvpAllowed: Record<string, number>;
    dvpRanks: Record<string, number>;
  };
  last4PosVsOpp: NbaPosVsOppEntry[];
  gameLog: NbaGameLogEntry[];
  h2hLog: NbaGameLogEntry[];
}

export interface NbaPropRow {
  id: string;
  playerKey: string;
  athleteId: string;
  gameId: string;
  date: string;
  shortTime: string;
  name: string;
  pos: string;
  posGroup: "G" | "F" | "C";
  headshot: string;
  team: string;
  teamLogo: string;
  opponent: string;
  oppLogo: string;
  isHome: boolean;
  market: NbaPropMarket;
  marketLabel: string;
  line: number;
  projection: number;
  hasBookOdds: boolean;
  overOdds: number | null;
  underOdds: number | null;
  fairOverOdds: number;
  fairUnderOdds: number;
  overChance: number;
  underChance: number;
  overEdge: number | null;
  underEdge: number | null;
  matchupScore: number;
  matchupLabel: "Favorable" | "Neutral" | "Tough";
  oppDefRank: number;
  oppDvpAllowed: number;
  oppDvpRankLabel: string;
  oppTeamDefRank: number;
  oppPaceRank: number;
  l5: NbaHitSplit;
  l10: NbaHitSplit;
  l20: NbaHitSplit;
  szn: NbaHitSplit;
  split: NbaHitSplit;
  h2h: NbaHitSplit;
  outTeammates: NbaOutTeammate[];
  altLines: Array<{ line: number; overOdds: number | null; underOdds: number | null }>;
  cheatTags: string[];
}

export interface NbaGameSummary {
  gameId: string;
  date: string;
  startTimeIso: string;
  timeLabel: string;
  shortTime: string;
  venue: string;
  home: { id: string; abbrev: string; name: string; shortName: string; logo: string; color: string; record: string };
  away: { id: string; abbrev: string; name: string; shortName: string; logo: string; color: string; record: string };
  spread: number | null;
  overUnder: number | null;
}

export interface NbaPropsPayload {
  generatedAt: string;
  season: string;
  dates: string[];
  games: NbaGameSummary[];
  players: Record<string, NbaPlayerDossier>;
  props: NbaPropRow[];
}
