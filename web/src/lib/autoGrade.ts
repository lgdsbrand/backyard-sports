import type { ParlayLeg, SinglePlayMarket, SportTag, TrackedPlay } from "./canvasCards";
import type { EuroMatchup } from "./soccerTypes";

export interface GradedGameResult {
  gameId: number;
  date: string;
  awayTeam: string;
  homeTeam: string;
  awayGoals: number;
  homeGoals: number;
  totalGoals: number;
  winner: string;
}

export interface GradedPlayerBox {
  g: number;
  a: number;
  p: number;
  s: number;
  b: number;
  hi: number;
  pm: number;
  t: number;
  sv?: number;
}

export interface GradingResultsPayload {
  generatedAt: string;
  cutoffDate: string;
  games: Record<string, GradedGameResult>;
  players: Record<string, GradedPlayerBox>;
}

type GradeOutcome = {
  status: "PENDING" | "WIN" | "LOSS" | "PUSH";
  actualSummary?: string;
};

const MARKET_SHORT_LABELS: Record<string, string> = {
  sog: "SOG",
  points: "Pts",
  goals: "G",
  assists: "A",
  blocks: "Blk",
  hits: "Hits",
  pim: "PIM",
  toi: "TOI",
  sog_bs: "SOG+BS",
  p_pim: "P+PIM",
  saves: "Saves",
};

function extractStatFromBox(box: GradedPlayerBox, market: string): number {
  switch (market) {
    case "sog":
      return box.s;
    case "points":
      return box.p;
    case "goals":
      return box.g;
    case "assists":
      return box.a;
    case "blocks":
      return box.b;
    case "hits":
      return box.hi;
    case "pim":
      return box.pm;
    case "toi":
      return box.t;
    case "sog_bs":
      return box.s + box.b;
    case "p_pim":
      return box.p + box.pm;
    case "saves":
      return box.sv ?? 0;
    default:
      return 0;
  }
}

function gradeSoccerEntry(
  entry: {
    id: string;
    gameId: number | string;
    market: SinglePlayMarket;
    sideLabel: string;
  },
  soccerMap: Map<string, EuroMatchup>
): GradeOutcome {
  const match = soccerMap.get(String(entry.gameId));
  if (
    !match ||
    match.home_score === null ||
    match.home_score === undefined ||
    match.away_score === null ||
    match.away_score === undefined
  ) {
    return { status: "PENDING" };
  }

  const hg = match.home_score;
  const ag = match.away_score;
  const total = hg + ag;
  const scoreStr = `FT: ${match.home_team} ${hg}–${ag} ${match.away_team}`;
  const label = entry.sideLabel.trim();
  const upper = label.toUpperCase();

  // Over / Under goals (e.g. "Over 2.5 Goals", "Under 2.5")
  const ouMatch = upper.match(/\b(OVER|UNDER)\s+(\d+(?:\.\d+)?)/);
  if (entry.market === "Over/Under" || ouMatch) {
    if (!ouMatch) return { status: "PENDING" };
    const dir = ouMatch[1];
    const line = Number(ouMatch[2]);
    if (!Number.isFinite(line)) return { status: "PENDING" };
    if (total === line) return { status: "PUSH", actualSummary: `${scoreStr} (${total}G)` };
    const hit = dir === "OVER" ? total > line : total < line;
    return { status: hit ? "WIN" : "LOSS", actualSummary: `${scoreStr} (${total}G)` };
  }

  // BTTS (Both Teams To Score)
  if (entry.market === "BTTS" || upper.includes("BTTS")) {
    const bothScored = hg >= 1 && ag >= 1;
    const wantsNo = upper.includes("NO");
    const hit = wantsNo ? !bothScored : bothScored;
    return { status: hit ? "WIN" : "LOSS", actualSummary: scoreStr };
  }

  // 1X2 / Match Winner (Home Win, Draw, Away Win)
  if (upper.includes("DRAW")) {
    return { status: hg === ag ? "WIN" : "LOSS", actualSummary: scoreStr };
  }
  const cleanLabel = upper.replace(/\s+(ML|WIN|1X2)$/g, "").trim();
  const homeU = match.home_team.toUpperCase();
  const awayU = match.away_team.toUpperCase();
  if (cleanLabel === homeU || cleanLabel.includes(homeU) || homeU.includes(cleanLabel)) {
    return { status: hg > ag ? "WIN" : "LOSS", actualSummary: scoreStr };
  }
  if (cleanLabel === awayU || cleanLabel.includes(awayU) || awayU.includes(cleanLabel)) {
    return { status: ag > hg ? "WIN" : "LOSS", actualSummary: scoreStr };
  }

  return { status: "PENDING" };
}

export function gradeSingleEntry(
  entry: {
    id: string;
    sport?: SportTag;
    gameId: number | string;
    market: SinglePlayMarket;
    sideLabel: string;
  },
  nhlResults: GradingResultsPayload | null,
  soccerMap: Map<string, EuroMatchup>
): GradeOutcome {
  if (entry.sport === "SOCCER" || entry.id.startsWith("soc-")) {
    return gradeSoccerEntry(entry, soccerMap);
  }
  if (entry.sport === "TENNIS" || entry.sport === "CBB" || entry.sport === "NBA") {
    return { status: "PENDING" };
  }

  if (!nhlResults) return { status: "PENDING" };

  const game = nhlResults.games[String(entry.gameId)];
  if (!game) {
    return { status: "PENDING" };
  }

  const scoreStr = `Final: ${game.awayTeam} ${game.awayGoals}–${game.homeGoals} ${game.homeTeam}`;

  if (entry.market === "Moneyline") {
    const m = entry.sideLabel.trim().toUpperCase().match(/^([A-Z]{2,4})\b/);
    let pickedTeam = m ? m[1] : "";
    if (!pickedTeam) {
      if (entry.id.startsWith("ml-home-")) pickedTeam = game.homeTeam;
      else if (entry.id.startsWith("ml-away-")) pickedTeam = game.awayTeam;
    }
    if (!pickedTeam) return { status: "PENDING" };
    return {
      status: pickedTeam === game.winner ? "WIN" : "LOSS",
      actualSummary: scoreStr,
    };
  }

  if (entry.market === "Spread") {
    const m = entry.sideLabel.trim().toUpperCase().match(/^([A-Z]{2,4})\s+([+-]?\d+(?:\.\d+)?)/);
    if (!m) return { status: "PENDING" };
    const pickedTeam = m[1];
    const spread = Number(m[2]);
    if (!Number.isFinite(spread)) return { status: "PENDING" };
    const isHome = pickedTeam === game.homeTeam;
    const isAway = pickedTeam === game.awayTeam;
    if (!isHome && !isAway) return { status: "PENDING" };
    const teamGoals = isHome ? game.homeGoals : game.awayGoals;
    const oppGoals = isHome ? game.awayGoals : game.homeGoals;
    const diff = teamGoals + spread - oppGoals;
    return {
      status: diff > 0 ? "WIN" : diff < 0 ? "LOSS" : "PUSH",
      actualSummary: scoreStr,
    };
  }

  if (entry.market === "Over/Under") {
    const m = entry.sideLabel.trim().toUpperCase().match(/\b(OVER|UNDER)\s+(\d+(?:\.\d+)?)/);
    if (!m) return { status: "PENDING" };
    const dir = m[1];
    const line = Number(m[2]);
    if (!Number.isFinite(line)) return { status: "PENDING" };
    if (game.totalGoals === line) {
      return { status: "PUSH", actualSummary: `${scoreStr} (${game.totalGoals}G)` };
    }
    const hit = dir === "OVER" ? game.totalGoals > line : game.totalGoals < line;
    return {
      status: hit ? "WIN" : "LOSS",
      actualSummary: `${scoreStr} (${game.totalGoals}G)`,
    };
  }

  if (entry.market === "BTTS 2+") {
    const hit = game.awayGoals >= 2 && game.homeGoals >= 2;
    return {
      status: hit ? "WIN" : "LOSS",
      actualSummary: scoreStr,
    };
  }

  if (entry.market === "Player Prop") {
    const pm = entry.id.match(/^prop-(\d+)-(\d+)-([a-z_]+)-(\d+(?:\.\d+)?)-(over|under)$/);
    if (!pm) return { status: "PENDING" };
    const gid = pm[1];
    const pid = pm[2];
    const mkt = pm[3];
    const line = Number(pm[4]);
    const dir = pm[5];
    if (!Number.isFinite(line)) return { status: "PENDING" };

    const box = nhlResults.players[`${gid}_${pid}`];
    if (!box) {
      return { status: "PUSH", actualSummary: "DNP (Void)" };
    }

    const actual = extractStatFromBox(box, mkt);
    const shortLbl = MARKET_SHORT_LABELS[mkt] || mkt.toUpperCase();
    const actText = `Actual: ${mkt === "toi" ? `${actual.toFixed(1)}m` : actual} ${shortLbl}`;

    if (actual === line) {
      return { status: "PUSH", actualSummary: actText };
    }
    const hit = dir === "over" ? actual > line : actual < line;
    return {
      status: hit ? "WIN" : "LOSS",
      actualSummary: actText,
    };
  }

  return { status: "PENDING" };
}

export function autoGradeTrackedPlays(
  plays: TrackedPlay[],
  nhlResults: GradingResultsPayload | null,
  soccerRecentResults: EuroMatchup[] = []
): { updated: TrackedPlay[]; changed: boolean; newlyGradedCount: number } {
  const soccerMap = new Map<string, EuroMatchup>();
  for (const m of soccerRecentResults) {
    soccerMap.set(String(m.event_id), m);
  }

  let changed = false;
  let newlyGradedCount = 0;

  const updated = plays.map((play) => {
    if (play.manualOverride) return play;

    if (play.market === "Parlay" && play.legs && play.legs.length > 0) {
      let legsChanged = false;
      const gradedLegs: ParlayLeg[] = play.legs.map((leg) => {
        const res = gradeSingleEntry(leg, nhlResults, soccerMap);
        if (
          res.status !== (leg.status ?? "PENDING") ||
          res.actualSummary !== leg.actualSummary
        ) {
          legsChanged = true;
        }
        return {
          ...leg,
          status: res.status,
          actualSummary: res.actualSummary,
        };
      });

      const hasLoss = gradedLegs.some((l) => l.status === "LOSS");
      const allSettled = gradedLegs.every((l) => l.status && l.status !== "PENDING");
      const hasWin = gradedLegs.some((l) => l.status === "WIN");

      let parlayStatus: TrackedPlay["status"] = "PENDING";
      if (hasLoss) {
        parlayStatus = "LOSS";
      } else if (allSettled) {
        parlayStatus = hasWin ? "WIN" : "PUSH";
      }

      const wins = gradedLegs.filter((l) => l.status === "WIN").length;
      const losses = gradedLegs.filter((l) => l.status === "LOSS").length;
      const pushes = gradedLegs.filter((l) => l.status === "PUSH").length;
      const legSummary =
        wins + losses + pushes > 0
          ? `Legs: ${wins}W-${losses}L${pushes > 0 ? `-${pushes}P` : ""}/${gradedLegs.length}`
          : undefined;

      if (
        legsChanged ||
        parlayStatus !== play.status ||
        legSummary !== play.actualSummary
      ) {
        changed = true;
        if (play.status === "PENDING" && parlayStatus !== "PENDING") {
          newlyGradedCount += 1;
        }
        return {
          ...play,
          status: parlayStatus,
          legs: gradedLegs,
          actualSummary: legSummary,
          autoGraded: parlayStatus !== "PENDING" ? true : play.autoGraded,
        };
      }
      return play;
    }

    if (play.market !== "Parlay") {
      const res = gradeSingleEntry(
        {
          id: play.id,
          sport: play.sport === "MULTI" ? undefined : play.sport,
          gameId: play.gameId,
          market: play.market,
          sideLabel: play.sideLabel,
        },
        nhlResults,
        soccerMap
      );
      if (
        res.status !== "PENDING" &&
        (res.status !== play.status || res.actualSummary !== play.actualSummary)
      ) {
        changed = true;
        if (play.status === "PENDING") {
          newlyGradedCount += 1;
        }
        return {
          ...play,
          status: res.status,
          actualSummary: res.actualSummary,
          autoGraded: true,
        };
      }
    }

    return play;
  });

  return { updated, changed, newlyGradedCount };
}
