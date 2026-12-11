export const EURO_LEAGUES = ["ALL", "UCL", "UEL", "EPL", "LALIGA", "SERIEA", "BUNDESLIGA", "LIGUE1"] as const;
export type EuroLeagueKey = (typeof EURO_LEAGUES)[number];

export const EURO_LEAGUE_LABELS: Record<string, string> = {
  ALL: "All 7 Leagues",
  UCL: "Champions League",
  UEL: "Europa League",
  EPL: "Premier League",
  LALIGA: "La Liga",
  SERIEA: "Serie A",
  BUNDESLIGA: "Bundesliga",
  LIGUE1: "Ligue 1",
};

export interface EuroVegasOdds {
  provider?: string;
  details?: string;
  home_ml?: number | null;
  draw_ml?: number | null;
  away_ml?: number | null;
  home_dec?: number | null;
  draw_dec?: number | null;
  away_dec?: number | null;
  implied_home?: number | null;
  implied_draw?: number | null;
  implied_away?: number | null;
  ou_line?: number | null;
  over_ml?: number | null;
  under_ml?: number | null;
  over_dec?: number | null;
  under_dec?: number | null;
  implied_over?: number | null;
  implied_under?: number | null;
  spread?: number | null;
}

export interface EuroGoalBucket {
  goals: string;
  prob: number;
}

export interface EuroScoreline {
  score: string;
  prob: number;
}

export interface EuroPrediction {
  home_win_prob: number;
  draw_prob: number;
  away_win_prob: number;
  btts_prob: number;
  over_15_prob: number;
  over_25_prob: number;
  over_35_prob: number;
  over_45_prob: number;
  expected_home_goals: number;
  expected_away_goals: number;
  expected_total_goals: number;
  goal_distribution: EuroGoalBucket[];
  top_scorelines: EuroScoreline[];
  models_used: { winner: string; totals: string; btts: string };
  model_votes: {
    winner: Record<string, number[]>;
    over25: Record<string, number>;
    btts: Record<string, number>;
  };
}

export interface EuroRecordSplit {
  gp: number;
  w: number;
  d: number;
  l: number;
  record: string;
  pts: number;
  gf: number;
  ga: number;
  gd: number;
}

export interface EuroRateStat {
  hits: number;
  n: number;
  pct: number;
}

export interface EuroTeamProfile {
  team: string;
  league: string;
  rank: number | null;
  zone: string;
  zone_color: string;
  elo: number;
  overall: EuroRecordSplit;
  home_record: EuroRecordSplit;
  away_record: EuroRecordSplit;
  last5: string[];
  metrics: {
    avg_gf5: number;
    avg_ga5: number;
    avg_xg5: number;
    avg_xga5: number;
    avg_total_goals_10: number;
    o15_5: EuroRateStat;
    o25_5: EuroRateStat;
    o25_10: EuroRateStat;
    o35_10: EuroRateStat;
    u25_10: EuroRateStat;
    btts_5: EuroRateStat;
    btts_10: EuroRateStat;
    cs_10: EuroRateStat;
    scored_5: EuroRateStat;
    conceded_5: EuroRateStat;
  };
  streaks: Record<string, number>;
  trends: { type: string; text: string }[];
}

export interface EuroStakesInfo {
  stakes_level: string;
  stakes_badge: string;
  stakes_reason: string;
  rotation_risk: "Low" | "Medium" | "High" | string;
  rotation_reasons: string[];
  rest_days: number | null;
}

export interface EuroStarter {
  name: string;
  jersey: string;
  position: string;
  place: number;
  starter: boolean;
}

export interface EuroLineup {
  formation: string | null;
  starters: EuroStarter[];
  subs_count: number;
  confirmed: boolean;
  source_label: string;
}

export interface EuroPlay {
  event_id: string;
  league: string;
  league_name: string;
  kickoff: string;
  matchup: string;
  home_team: string;
  away_team: string;
  home_logo?: string;
  away_logo?: string;
  market: string;
  selection: string;
  tier: string;
  model_prob: number;
  implied_prob: number | null;
  edge_pct: number;
  ev_pct: number | null;
  vegas_odds_american: number | null;
  vegas_odds_dec: number | null;
  fair_odds_american: number | null;
  units: number;
  best_model_used: string;
  backtest_market_roi: number | null;
  provider: string;
  rationale: string;
  caution: string;
}

export interface EuroMatchWeather {
  city: string;
  temp_f: number;
  wind_mph: number;
  gusts_mph: number;
  precip_mm: number;
  precip_prob: number;
  condition: string;
  impact_level: "high" | "moderate" | "none";
  betting_lean: string;
}

export interface EuroInjuryItem {
  name: string;
  position: string;
  status: string;
  comment?: string;
}

export interface EuroMatchup {
  event_id: string;
  league: string;
  league_name: string;
  kickoff: string;
  status: string;
  completed?: boolean;
  home_score?: number | null;
  away_score?: number | null;
  venue: string;
  home_team: string;
  away_team: string;
  home_abbr: string;
  away_abbr: string;
  home_logo: string;
  away_logo: string;
  vegas: EuroVegasOdds;
  prediction: EuroPrediction;
  home_profile: EuroTeamProfile;
  away_profile: EuroTeamProfile;
  home_stakes: EuroStakesInfo;
  away_stakes: EuroStakesInfo;
  home_lineup: EuroLineup;
  away_lineup: EuroLineup;
  weather?: EuroMatchWeather | null;
  injuries?: { home: EuroInjuryItem[]; away: EuroInjuryItem[] };
  scouting_brief: { headline: string; bullets: string[] };
  plays: EuroPlay[];
}

export interface EuroTrendItem {
  league: string;
  league_name: string;
  team: string;
  logo?: string;
  rank: number | null;
  category: string;
  stat: string;
  detail: string;
  score: number;
  last5: string[];
  record: string;
}

export interface EuroTableRow {
  rank: number;
  team: string;
  display_name: string;
  abbr: string;
  logo: string;
  played: number;
  wins: number;
  draws: number;
  losses: number;
  gf: number;
  ga: number;
  gd: number;
  points: number;
  ppg: number;
  record: string;
  home_record: string;
  away_record: string;
  last5: string[];
  elo: number;
  o25_pct: number;
  btts_pct: number;
  avg_xg5: number;
  avg_xga5: number;
  zone: string;
  zone_color: string;
}

export interface EuroLeaderboardRow {
  model_name: string;
  uses_odds: boolean;
  is_baseline: boolean;
  log_loss: number;
  brier: number;
  accuracy_pct: number;
  bets: number;
  wins: number;
  win_rate: number;
  profit_units: number;
  roi_edge5_pct: number;
}

export interface EuroFeatureImp {
  feature: string;
  label: string;
  importance_pct: number;
}

export interface EuroBacktestReport {
  train_seasons: string[];
  test_seasons: string[];
  total_dataset_matches: number;
  train_matches: number;
  test_matches: number;
  best_models: {
    winner: EuroLeaderboardRow;
    winner_pure_stats: EuroLeaderboardRow;
    totals: EuroLeaderboardRow;
    totals_pure_stats: EuroLeaderboardRow;
    btts: EuroLeaderboardRow;
    btts_pure_stats: EuroLeaderboardRow;
  };
  leaderboards: {
    winner: EuroLeaderboardRow[];
    totals: EuroLeaderboardRow[];
    btts: EuroLeaderboardRow[];
  };
  feature_importance: {
    winner: EuroFeatureImp[];
    totals: EuroFeatureImp[];
    btts: EuroFeatureImp[];
  };
  decision_tree_rules: {
    winner: string[];
    totals: string[];
    btts: string[];
  };
  league_breakdown: {
    league: string;
    matches: number;
    winner_acc: number;
    totals_acc: number;
    btts_acc: number;
    avg_goals: number;
    btts_rate: number;
    over25_rate: number;
  }[];
}

export interface EuroDashboardSnapshot {
  generated_at: string;
  summary: {
    total_historical_matches: number;
    upcoming_fixtures: number;
    recommended_plays: number;
    strong_plays: number;
    leagues_covered: number;
  };
  recommended_plays: EuroPlay[];
  matchups: EuroMatchup[];
  recent_results?: EuroMatchup[];
  trend_radar: EuroTrendItem[];
  league_tables: Record<string, EuroTableRow[]>;
  backtest: EuroBacktestReport;
}

export function fmtAmerican(odds: number | null | undefined): string {
  if (odds === null || odds === undefined || Number.isNaN(odds)) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

export function fmtKickoff(iso: string): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-US", {
      weekday: "short",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}
