import fs from "node:fs";
import path from "node:path";
import BackyardSportsApp from "@/components/BackyardSportsApp";
import type { EuroDashboardSnapshot } from "@/lib/soccerTypes";
import type {
  BacktestPayload,
  FeatureAnalysisPayload,
  PowerRankingsPayload,
  PredictionsPayload,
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

  return (
    <BackyardSportsApp
      nhlPredictions={nhlPredictions}
      nhlSnapshot={nhlSnapshot}
      nhlBacktest={nhlBacktest}
      nhlFeatureAnalysis={nhlFeatureAnalysis}
      nhlPowerRankings={nhlPowerRankings}
      soccerSnapshot={soccerSnapshot}
    />
  );
}
