import fs from "node:fs";
import path from "node:path";
import BackyardSportsApp from "@/components/BackyardSportsApp";
import type {
  CbbBacktestPayload,
  CbbFeatureAnalysisPayload,
  CbbPredictionsPayload,
  CbbSnapshotPayload,
} from "@/lib/cbbTypes";
import type { NbaPropsPayload } from "@/lib/nbaPropsTypes";
import type { EuroDashboardSnapshot } from "@/lib/soccerTypes";
import type {
  TennisCalendarPayload,
  TennisMatchesPayload,
  TennisPlayersPayload,
  TennisResearchPayload,
} from "@/lib/tennisTypes";
import type {
  BacktestPayload,
  FeatureAnalysisPayload,
  PlayerPropsPayload,
  PowerRankingsPayload,
  PredictionsPayload,
  PropInjuryItem,
  SnapshotPayload,
} from "@/lib/types";

function readJson<T>(...segments: string[]): T {
  const filePath = path.join(process.cwd(), "public", "data", ...segments);
  return JSON.parse(fs.readFileSync(filePath, "utf-8")) as T;
}

export default function HomePage() {
  const nhlPredictions = readJson<PredictionsPayload>("nhl", "predictions.json");
  const nhlSnapshot = readJson<SnapshotPayload>("nhl", "snapshot.json");
  const nhlBacktest = readJson<BacktestPayload>("nhl", "backtest.json");
  const nhlFeatureAnalysis = readJson<FeatureAnalysisPayload>("nhl", "feature_analysis.json");
  const nhlPowerRankings = readJson<PowerRankingsPayload>("nhl", "power_rankings.json");
  const soccerSnapshot = readJson<EuroDashboardSnapshot>("soccer", "snapshot.json");

  const cbbPredictions = readJson<CbbPredictionsPayload>("cbb", "predictions.json");
  const cbbBacktest = readJson<CbbBacktestPayload>("cbb", "backtest.json");
  const cbbFeatureAnalysis = readJson<CbbFeatureAnalysisPayload>("cbb", "feature_analysis.json");
  const cbbSnapshot = readJson<CbbSnapshotPayload>("cbb", "snapshot.json");

  let nbaProps: NbaPropsPayload | null = null;
  try {
    nbaProps = readJson<NbaPropsPayload>("nba", "player_props.json");
  } catch {
    nbaProps = null;
  }

  let tennisMatches: TennisMatchesPayload | null = null;
  let tennisPlayers: TennisPlayersPayload | null = null;
  let tennisResearch: TennisResearchPayload | null = null;
  let tennisCalendar: TennisCalendarPayload | null = null;
  try {
    tennisMatches = readJson<TennisMatchesPayload>("tennis", "matches.json");
  } catch {
    tennisMatches = null;
  }
  try {
    tennisPlayers = readJson<TennisPlayersPayload>("tennis", "players.json");
  } catch {
    tennisPlayers = null;
  }
  try {
    tennisResearch = readJson<TennisResearchPayload>("tennis", "research.json");
  } catch {
    tennisResearch = null;
  }
  try {
    tennisCalendar = readJson<TennisCalendarPayload>("tennis", "calendar.json");
  } catch {
    tennisCalendar = null;
  }

  const nhlInjuriesByGameId: Record<
    number,
    { away: PropInjuryItem[]; home: PropInjuryItem[] }
  > = {};
  try {
    const propsData = readJson<PlayerPropsPayload>("nhl", "player_props.json");
    for (const g of propsData.games || []) {
      if (g.injuries) {
        nhlInjuriesByGameId[g.gameId] = g.injuries;
      }
    }
  } catch {
    // optional if player_props.json not generated yet
  }

  return (
    <BackyardSportsApp
      nhlPredictions={nhlPredictions}
      nhlSnapshot={nhlSnapshot}
      nhlBacktest={nhlBacktest}
      nhlFeatureAnalysis={nhlFeatureAnalysis}
      nhlPowerRankings={nhlPowerRankings}
      nhlInjuriesByGameId={nhlInjuriesByGameId}
      soccerSnapshot={soccerSnapshot}
      cbbPredictions={cbbPredictions}
      cbbBacktest={cbbBacktest}
      cbbFeatureAnalysis={cbbFeatureAnalysis}
      cbbSnapshot={cbbSnapshot}
      nbaProps={nbaProps}
      tennisMatches={tennisMatches}
      tennisPlayers={tennisPlayers}
      tennisResearch={tennisResearch}
      tennisCalendar={tennisCalendar}
    />
  );
}
