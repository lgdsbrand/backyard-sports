import fs from "node:fs";
import path from "node:path";
import BackyardSportsApp from "@/components/BackyardSportsApp";
import type { EuroDashboardSnapshot } from "@/lib/soccerTypes";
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
    />
  );
}
