"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { SportLogo, type SportLogoKey } from "./SportLogo";
import { Sports3DVisualizer, type VisualizerSportStat } from "./Sports3DVisualizer";
import { buildCbbBotSummary, buildNhlBotSummary, buildSoccerBotSummary } from "@/lib/botSummary";
import type { SinglePlayMarket, TrackedPlay } from "@/lib/canvasCards";
import type { CbbPredictionsPayload } from "@/lib/cbbTypes";
import { fmtAmerican, type EuroDashboardSnapshot, type EuroMatchup } from "@/lib/soccerTypes";
import type { TennisMatchesPayload } from "@/lib/tennisTypes";
import type {
  PredictedGame,
  PredictionsPayload,
  PropInjuryItem,
  SnapshotPayload,
} from "@/lib/types";

function mapSoccerMarket(rawMarket: string): SinglePlayMarket {
  const u = rawMarket.toUpperCase();
  if (u.includes("BTTS")) return "BTTS";
  if (u.includes("O/U") || u.includes("OVER") || u.includes("UNDER") || u.includes("TOTAL")) {
    return "Over/Under";
  }
  return "1X2";
}

function toPct(val: number | null | undefined): number {
  if (val === null || val === undefined || !Number.isFinite(val)) return 0;
  return val <= 1 ? val * 100 : val;
}

function calcWinProfit(stake: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? stake * (o / 100) : stake * (100 / Math.abs(o));
}

function fmtShortTimeET(iso: string | undefined): string {
  if (!iso) return "TBD";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "TBD";
    return d.toLocaleTimeString("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      minute: "2-digit",
    }) + " ET";
  } catch {
    return "TBD";
  }
}

function fmtDateAndTimeET(iso: string | undefined, fallbackDate?: string): string {
  if (!iso) return fallbackDate || "Upcoming";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return fallbackDate || "Upcoming";
    const monDay = d.toLocaleDateString("en-US", {
      timeZone: "America/New_York",
      month: "short",
      day: "numeric",
    });
    const time = d.toLocaleTimeString("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      minute: "2-digit",
    });
    return `${monDay} · ${time} ET`;
  } catch {
    return fallbackDate || "Upcoming";
  }
}

function getEtDateKey(iso: string | undefined): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
    return d.toLocaleDateString("en-CA", { timeZone: "America/New_York" });
  } catch {
    return iso.slice(0, 10);
  }
}

type MatchupFilter =
  | "FEATURED"
  | "NHL"
  | "CBB"
  | "EPL"
  | "BUNDESLIGA"
  | "LALIGA"
  | "SERIEA"
  | "LIGUE1"
  | "UEFA";

interface FeaturedMatchupCardData {
  key: string;
  sportKey: "nhl" | "soccer" | "cbb";
  leagueCode: string;
  leagueColor: string;
  dateTimeLabel: string;
  awayName: string;
  awayShort: string;
  awayLogo: string;
  awayProb: number;
  awayOdds: number | null;
  homeName: string;
  homeShort: string;
  homeLogo: string;
  homeProb: number;
  homeOdds: number | null;
  pickLogo: string;
  pickText: string;
  pickOdds: number | null;
  pickTrackPayload: Omit<TrackedPlay, "addedAt" | "status">;
  analysisHeadline: string;
  analysisSnippet: string;
  analysisTone: "strong" | "lean" | "caution";
  priorityScore: number;
}

export default function AllSportsHub({
  nhlPredictions,
  nhlSnapshot,
  nhlInjuriesByGameId,
  soccerSnapshot,
  cbbPredictions,
  tennisMatches,
  unitSize,
  activeCheckedIds,
  onTogglePlay,
  onNavigate,
}: {
  nhlPredictions: PredictionsPayload;
  nhlSnapshot: SnapshotPayload;
  nhlInjuriesByGameId: Record<number, { away: PropInjuryItem[]; home: PropInjuryItem[] }>;
  soccerSnapshot: EuroDashboardSnapshot;
  cbbPredictions?: CbbPredictionsPayload;
  tennisMatches?: TennisMatchesPayload | null;
  unitSize: number | null;
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  onNavigate: (
    sport: SportLogoKey | "propbot",
    nhlInitialTab?: "predictions" | "props"
  ) => void;
}) {
  const [matchupFilter, setMatchupFilter] = useState<MatchupFilter>("FEATURED");
  const [feedFilter, setFeedFilter] = useState<"ALL" | "NHL" | "SOCCER">("ALL");
  const [tickerPaused, setTickerPaused] = useState(false);

  const slateDate = nhlPredictions.slateDate;

  const todayNhlGames = useMemo<PredictedGame[]>(
    () => nhlPredictions.games.filter((g) => g.date === slateDate && !g.isCompleted),
    [nhlPredictions.games, slateDate]
  );

  const todayCbbGames = useMemo(
    () =>
      (cbbPredictions?.games || []).filter(
        (g) => g.date === (cbbPredictions?.todayDate || slateDate)
      ),
    [cbbPredictions, slateDate]
  );

  const upcomingCbbCount = useMemo(
    () => (cbbPredictions?.games || []).filter((g) => g.status !== "final").length,
    [cbbPredictions]
  );

  const todayTennisCount = useMemo(
    () =>
      (tennisMatches?.matches || []).filter(
        (m) => m.date === (tennisMatches?.todayDate || slateDate) && m.status !== "final"
      ).length,
    [tennisMatches, slateDate]
  );

  const upcomingTennisCount = useMemo(
    () => (tennisMatches?.summary.upcomingCount ?? 0) + (tennisMatches?.summary.liveCount ?? 0),
    [tennisMatches]
  );

  // Soccer fixtures scheduled for today (ET) — if early/off-day, fall back to next day's fixtures for ticker visibility
  const todaySoccerFixtures = useMemo<EuroMatchup[]>(() => {
    const all = soccerSnapshot.matchups || [];
    const exactToday = all.filter((m) => getEtDateKey(m.kickoff) === slateDate);
    return exactToday;
  }, [soccerSnapshot.matchups, slateDate]);

  // Soccer fixtures for ticker (today's fixtures, or nearest upcoming 12 if today is quiet)
  const tickerSoccerFixtures = useMemo<EuroMatchup[]>(() => {
    if (todaySoccerFixtures.length > 0) return todaySoccerFixtures;
    return (soccerSnapshot.matchups || []).slice(0, 12);
  }, [todaySoccerFixtures, soccerSnapshot.matchups]);

  // Scrolling Scoreboard Ticker items (all games today across NHL + CBB + Soccer)
  const tickerGames = useMemo(() => {
    const items: Array<{
      id: string;
      sport: "nhl" | "soccer" | "cbb";
      league: string;
      timeLabel: string;
      awayLabel: string;
      awayLogo: string;
      homeLabel: string;
      homeLogo: string;
      sep: "@" | "vs";
      favTag: string;
    }> = [];

    for (const g of todayNhlGames) {
      const fav = g.predictedWinner;
      const favP = g.homeWinProb >= g.awayWinProb ? g.homeWinProb : g.awayWinProb;
      items.push({
        id: `tk-nhl-${g.gameId}`,
        sport: "nhl",
        league: "NHL",
        timeLabel: fmtShortTimeET(g.startTimeUTC),
        awayLabel: g.awayTeam,
        awayLogo: g.awayLogo,
        homeLabel: g.homeTeam,
        homeLogo: g.homeLogo,
        sep: "@",
        favTag: `${fav} ${favP.toFixed(0)}%`,
      });
    }

    for (const g of todayCbbGames.slice(0, 18)) {
      const ml = g.fullGame.moneyline;
      items.push({
        id: `tk-cbb-${g.gameId}`,
        sport: "cbb",
        league: "CBB",
        timeLabel: g.startTimeEt,
        awayLabel: g.awayTeam.abbrev,
        awayLogo: g.awayTeam.logo,
        homeLabel: g.homeTeam.abbrev,
        homeLogo: g.homeTeam.logo,
        sep: "@",
        favTag: `${ml.pickTeam} ${ml.pickProb.toFixed(0)}%`,
      });
    }

    for (const m of tickerSoccerFixtures) {
      const hp = toPct(m.prediction.home_win_prob);
      const ap = toPct(m.prediction.away_win_prob);
      const fav = hp >= ap ? m.home_abbr || m.home_team : m.away_abbr || m.away_team;
      const favP = Math.max(hp, ap);
      items.push({
        id: `tk-soc-${m.event_id}`,
        sport: "soccer",
        league: m.league,
        timeLabel: fmtShortTimeET(m.kickoff),
        awayLabel: m.home_abbr || m.home_team,
        awayLogo: m.home_logo,
        homeLabel: m.away_abbr || m.away_team,
        homeLogo: m.away_logo,
        sep: "vs",
        favTag: `${fav} ${favP.toFixed(0)}%`,
      });
    }

    return items;
  }, [todayNhlGames, todayCbbGames, tickerSoccerFixtures]);

  // All 10 Sports Today's Game Count Strip + 3D Visualizer Data
  const sportCounts = useMemo<VisualizerSportStat[]>(
    () => [
      {
        key: "nhl",
        label: "NHL",
        countToday: todayNhlGames.length,
        upcomingCount: nhlPredictions.games.filter((g) => !g.isCompleted).length,
        live: true,
        color: "#38bdf8",
      },
      {
        key: "cbb",
        label: "CBB",
        countToday: todayCbbGames.length,
        upcomingCount: upcomingCbbCount,
        live: true,
        color: "#0ea5e9",
      },
      {
        key: "soccer",
        label: "Soccer",
        countToday: todaySoccerFixtures.length,
        upcomingCount: soccerSnapshot.summary.upcoming_fixtures,
        live: true,
        color: "#10b981",
      },
      { key: "nfl", label: "NFL", countToday: 0, live: false, color: "#3b82f6" },
      { key: "nba", label: "NBA", countToday: 0, live: false, color: "#f97316" },
      { key: "mlb", label: "MLB", countToday: 0, live: false, color: "#22c55e" },
      { key: "cfb", label: "CFB", countToday: 0, live: false, color: "#f59e0b" },
      { key: "golf", label: "Golf", countToday: 0, live: false, color: "#14b8a6" },
      { key: "ufc", label: "UFC", countToday: 0, live: false, color: "#ef4444" },
      {
        key: "tennis",
        label: "Tennis",
        countToday: todayTennisCount,
        upcomingCount: upcomingTennisCount,
        live: true,
        color: "#a3e635",
      },
    ],
    [
      todayNhlGames.length,
      nhlPredictions.games,
      todayCbbGames.length,
      upcomingCbbCount,
      todaySoccerFixtures.length,
      soccerSnapshot.summary.upcoming_fixtures,
      todayTennisCount,
      upcomingTennisCount,
    ]
  );

  // Build "Today's Top Matchups" cards (inspired by reference screenshot)
  const allFeaturedCards = useMemo<FeaturedMatchupCardData[]>(() => {
    const out: FeaturedMatchupCardData[] = [];

    // 1. Today's NHL Matchups
    for (const g of todayNhlGames) {
      const homeFav = g.homeWinProb >= g.awayWinProb;
      const favTeam = homeFav ? g.homeTeam : g.awayTeam;
      const favLogo = homeFav ? g.homeLogo : g.awayLogo;
      const favMl = homeFav ? g.vegas?.homeML ?? null : g.vegas?.awayML ?? null;
      const ouOdds =
        g.totals.pick === "OVER"
          ? g.vegas?.overOdds ?? -110
          : g.vegas?.underOdds ?? -110;
      const useTotalPick =
        (g.totals.edge ?? 0) > (g.mlEdge ?? 0) && (g.totals.edge ?? 0) >= 2.5;

      const pickText = useTotalPick
        ? `${g.awayTeam} @ ${g.homeTeam} ${g.totals.pick} ${g.totals.line} (${fmtAmerican(ouOdds)})`
        : `${favTeam} ML (${fmtAmerican(favMl)}) · ${g.confidence.toFixed(0)}% Model`;

      const pickPayload: Omit<TrackedPlay, "addedAt" | "status"> = useTotalPick
        ? {
            id: `${g.totals.pick === "OVER" ? "ou-over" : "ou-under"}-${g.gameId}`,
            sport: "NHL",
            gameId: g.gameId,
            date: g.date,
            matchup: `${g.awayTeam} @ ${g.homeTeam}`,
            market: "Over/Under",
            sideLabel: `${g.totals.pick} ${g.totals.line}`,
            odds: ouOdds,
            modelProb: g.totals.pick === "OVER" ? g.totals.overProb : g.totals.underProb,
            units: g.totals.recommendedUnits,
          }
        : {
            id: `${homeFav ? "ml-home" : "ml-away"}-${g.gameId}`,
            sport: "NHL",
            gameId: g.gameId,
            date: g.date,
            matchup: `${g.awayTeam} @ ${g.homeTeam}`,
            market: "Moneyline",
            sideLabel: `${favTeam} ML`,
            odds: favMl,
            modelProb: g.confidence,
            units: g.recommendedUnits,
          };

      const bot = buildNhlBotSummary(g, nhlInjuriesByGameId[g.gameId]);

      out.push({
        key: `feat-nhl-${g.gameId}`,
        sportKey: "nhl",
        leagueCode: "NHL",
        leagueColor: "#0284c7",
        dateTimeLabel: fmtDateAndTimeET(g.startTimeUTC, g.date),
        awayName: g.awayTeamName,
        awayShort: g.awayTeam,
        awayLogo: g.awayLogo,
        awayProb: g.awayWinProb,
        awayOdds: g.vegas?.awayML ?? null,
        homeName: g.homeTeamName,
        homeShort: g.homeTeam,
        homeLogo: g.homeLogo,
        homeProb: g.homeWinProb,
        homeOdds: g.vegas?.homeML ?? null,
        pickLogo: favLogo,
        pickText,
        pickOdds: useTotalPick ? ouOdds : favMl,
        pickTrackPayload: pickPayload,
        analysisHeadline: bot.headline,
        analysisSnippet: bot.alerts[0]?.label || bot.verdictLabel,
        analysisTone: bot.verdictTone,
        priorityScore: 100 + g.confidenceScore * 0.4 + Math.max(0, g.mlEdge ?? 0) * 3,
      });
    }

    // 2. Top Soccer Matchups across active leagues (prioritize today's games, then top upcoming per league)
    const soccerPool = (soccerSnapshot.matchups || []).slice(0, 48);
    const leagueColorMap: Record<string, string> = {
      EPL: "#059669",
      UCL: "#1d4ed8",
      UEL: "#ea580c",
      LALIGA: "#d97706",
      SERIEA: "#0369a1",
      BUNDESLIGA: "#dc2626",
      LIGUE1: "#475569",
    };

    for (const m of soccerPool) {
      const hp = toPct(m.prediction.home_win_prob);
      const ap = toPct(m.prediction.away_win_prob);
      const topPlay = m.plays?.[0];
      const homeFav = hp >= ap;
      const favName = homeFav ? m.home_team : m.away_team;
      const favLogo = homeFav ? m.home_logo : m.away_logo;
      const favOdds = homeFav ? m.vegas?.home_ml ?? null : m.vegas?.away_ml ?? null;
      const dateStr = (m.kickoff || "").slice(0, 10) || slateDate;
      const isTodayMatch = getEtDateKey(m.kickoff) === slateDate;

      const pickText = topPlay
        ? `${topPlay.selection} (${fmtAmerican(topPlay.vegas_odds_american ?? topPlay.fair_odds_american)}) · +${topPlay.edge_pct.toFixed(1)}% Edge`
        : `${favName} Win (${fmtAmerican(favOdds)}) · ${Math.max(hp, ap).toFixed(0)}% Model`;

      const pickPayload: Omit<TrackedPlay, "addedAt" | "status"> = topPlay
        ? {
            id: `soc-${topPlay.event_id}-${topPlay.market}-${topPlay.selection}`
              .replace(/\s+/g, "_")
              .toLowerCase(),
            sport: "SOCCER",
            gameId: topPlay.event_id,
            date: dateStr,
            matchup: `${m.home_team} vs ${m.away_team}`,
            market: mapSoccerMarket(topPlay.market),
            sideLabel: topPlay.selection,
            odds: topPlay.vegas_odds_american ?? topPlay.fair_odds_american ?? null,
            modelProb: topPlay.model_prob,
            units: Math.max(0.5, Math.round((topPlay.units || 1) * 2) / 2),
          }
        : {
            id: `soc-${m.event_id}-${homeFav ? "home" : "away"}`,
            sport: "SOCCER",
            gameId: m.event_id,
            date: dateStr,
            matchup: `${m.home_team} vs ${m.away_team}`,
            market: "1X2",
            sideLabel: `${favName} Win`,
            odds: favOdds,
            modelProb: Math.max(hp, ap),
            units: 1.0,
          };

      const bot = buildSoccerBotSummary(m);

      out.push({
        key: `feat-soc-${m.event_id}`,
        sportKey: "soccer",
        leagueCode: m.league,
        leagueColor: leagueColorMap[m.league] || "#0d8a55",
        dateTimeLabel: fmtDateAndTimeET(m.kickoff, dateStr),
        awayName: m.home_team,
        awayShort: m.home_abbr || m.home_team,
        awayLogo: m.home_logo,
        awayProb: hp,
        awayOdds: m.vegas?.home_ml ?? null,
        homeName: m.away_team,
        homeShort: m.away_abbr || m.away_team,
        homeLogo: m.away_logo,
        homeProb: ap,
        homeOdds: m.vegas?.away_ml ?? null,
        pickLogo: favLogo,
        pickText,
        pickOdds: pickPayload.odds,
        pickTrackPayload: pickPayload,
        analysisHeadline: bot.headline,
        analysisSnippet: bot.alerts[0]?.label || bot.verdictLabel,
        analysisTone: bot.verdictTone,
        priorityScore:
          (isTodayMatch ? 95 : 40) +
          (topPlay ? topPlay.edge_pct * 4 : 0) +
          Math.max(hp, ap) * 0.25,
      });
    }

    // 3. Top CBB Matchups (ranked/power conference & top PORPAGATU edges)
    for (const g of todayCbbGames.slice(0, 12)) {
      const ba = g.bestAngle;
      const ml = g.fullGame.moneyline;
      const bot = buildCbbBotSummary(g);
      const market: SinglePlayMarket =
        ba.market === "SPREAD" ? "Spread" : ba.market === "TOTAL" ? "Over/Under" : "Moneyline";
      const pickLogo =
        ml.pickSide === "home" ? g.homeTeam.logo : g.awayTeam.logo;

      out.push({
        key: `feat-cbb-${g.gameId}`,
        sportKey: "cbb",
        leagueCode: "CBB",
        leagueColor: "#0ea5e9",
        dateTimeLabel: fmtDateAndTimeET(g.startDateIso, g.date),
        awayName: g.awayTeam.name,
        awayShort: g.awayTeam.abbrev,
        awayLogo: g.awayTeam.logo,
        awayProb: ml.awayWinProb,
        awayOdds: ml.awayOdds ?? null,
        homeName: g.homeTeam.name,
        homeShort: g.homeTeam.abbrev,
        homeLogo: g.homeTeam.logo,
        homeProb: ml.homeWinProb,
        homeOdds: ml.homeOdds ?? null,
        pickLogo,
        pickText: `${ba.pickLabel} (${fmtAmerican(ba.odds)}) · ${ba.prob.toFixed(0)}% Model`,
        pickOdds: ba.odds,
        pickTrackPayload: {
          id: `cbb-fg-${ba.market.toLowerCase()}-${g.gameId}`,
          sport: "CBB",
          gameId: g.gameId,
          date: g.date,
          matchup: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev}`,
          market,
          sideLabel: ba.pickLabel,
          odds: ba.odds,
          modelProb: ba.prob / 100,
          units: ba.units,
        },
        analysisHeadline: bot.headline,
        analysisSnippet: bot.alerts[0]?.label || bot.verdictLabel,
        analysisTone: bot.verdictTone,
        priorityScore: 98 + g.sortScore + Math.max(0, ba.edgePct) * 2.5,
      });
    }

    return out.sort((a, b) => b.priorityScore - a.priorityScore);
  }, [todayNhlGames, todayCbbGames, nhlInjuriesByGameId, soccerSnapshot.matchups, slateDate]);

  // Balanced Featured selection (mix top NHL + CBB + Soccer) or filtered by league
  const visibleMatchupCards = useMemo(() => {
    if (matchupFilter === "FEATURED") {
      const nhlTop = allFeaturedCards.filter((c) => c.sportKey === "nhl").slice(0, 1);
      const cbbTop = allFeaturedCards.filter((c) => c.sportKey === "cbb").slice(0, 2);
      const socTop: FeaturedMatchupCardData[] = [];
      const seenLeagues = new Set<string>();
      for (const c of allFeaturedCards.filter((x) => x.sportKey === "soccer")) {
        if (!seenLeagues.has(c.leagueCode)) {
          seenLeagues.add(c.leagueCode);
          socTop.push(c);
        }
        if (socTop.length >= 1) break;
      }
      const merged = [...nhlTop, ...cbbTop, ...socTop];
      if (merged.length < 4) {
        const used = new Set(merged.map((x) => x.key));
        for (const c of allFeaturedCards) {
          if (!used.has(c.key)) {
            merged.push(c);
            used.add(c.key);
          }
          if (merged.length >= 4) break;
        }
      }
      return merged.slice(0, 4);
    }
    if (matchupFilter === "NHL") {
      return allFeaturedCards.filter((c) => c.sportKey === "nhl").slice(0, 8);
    }
    if (matchupFilter === "CBB") {
      return allFeaturedCards.filter((c) => c.sportKey === "cbb").slice(0, 8);
    }
    if (matchupFilter === "UEFA") {
      return allFeaturedCards
        .filter((c) => c.leagueCode === "UCL" || c.leagueCode === "UEL")
        .slice(0, 8);
    }
    return allFeaturedCards.filter((c) => c.leagueCode === matchupFilter).slice(0, 8);
  }, [allFeaturedCards, matchupFilter]);

  // Cross-Sport EV+ Plays Feed
  const combinedTopPlays = useMemo(() => {
    const items: Array<{
      id: string;
      sport: "NHL" | "SOCCER";
      leagueBadge: string;
      gameId: number | string;
      date: string;
      matchup: string;
      market: SinglePlayMarket;
      sideLabel: string;
      odds: number | null;
      modelProb: number;
      edgePct: number;
      units: number;
      tier: string;
    }> = [];

    for (const g of todayNhlGames) {
      const homeFav = g.homeWinProb >= g.awayWinProb;
      const favTeam = homeFav ? g.homeTeam : g.awayTeam;
      const favOdds = homeFav ? g.vegas?.homeML ?? null : g.vegas?.awayML ?? null;
      if (g.mlEdge !== null && g.mlEdge >= 2.0 && favOdds !== null && favOdds >= -240 && favOdds <= 200) {
        items.push({
          id: `${homeFav ? "ml-home" : "ml-away"}-${g.gameId}`,
          sport: "NHL",
          leagueBadge: "NHL",
          gameId: g.gameId,
          date: g.date,
          matchup: `${g.awayTeam} @ ${g.homeTeam}`,
          market: "Moneyline",
          sideLabel: `${favTeam} ML`,
          odds: favOdds,
          modelProb: g.confidence,
          edgePct: g.mlEdge,
          units: g.recommendedUnits,
          tier: `Grade ${g.confidenceGrade}`,
        });
      }
      if (g.totals.edge !== null && g.totals.edge >= 2.0) {
        const ouOdds =
          g.totals.pick === "OVER"
            ? g.vegas?.overOdds ?? -110
            : g.vegas?.underOdds ?? -110;
        items.push({
          id: `${g.totals.pick === "OVER" ? "ou-over" : "ou-under"}-${g.gameId}`,
          sport: "NHL",
          leagueBadge: "NHL",
          gameId: g.gameId,
          date: g.date,
          matchup: `${g.awayTeam} @ ${g.homeTeam}`,
          market: "Over/Under",
          sideLabel: `${g.totals.pick} ${g.totals.line}`,
          odds: ouOdds,
          modelProb: g.totals.pick === "OVER" ? g.totals.overProb : g.totals.underProb,
          edgePct: g.totals.edge,
          units: g.totals.recommendedUnits,
          tier: `Grade ${g.totals.grade}`,
        });
      }
    }

    for (const p of (soccerSnapshot.recommended_plays || []).slice(0, 14)) {
      const playId = `soc-${p.event_id}-${p.market}-${p.selection}`
        .replace(/\s+/g, "_")
        .toLowerCase();
      items.push({
        id: playId,
        sport: "SOCCER",
        leagueBadge: p.league,
        gameId: p.event_id,
        date: (p.kickoff || "").slice(0, 10) || "Upcoming",
        matchup: p.matchup,
        market: mapSoccerMarket(p.market),
        sideLabel: p.selection,
        odds: p.vegas_odds_american ?? p.fair_odds_american ?? null,
        modelProb: p.model_prob,
        edgePct: p.edge_pct,
        units: Math.max(0.5, Math.round((p.units || 1) * 2) / 2),
        tier: p.tier,
      });
    }

    items.sort((a, b) => b.edgePct - a.edgePct);
    return items;
  }, [todayNhlGames, soccerSnapshot.recommended_plays]);

  const visiblePlays = useMemo(() => {
    if (feedFilter === "ALL") return combinedTopPlays.slice(0, 8);
    return combinedTopPlays.filter((p) => p.sport === feedFilter).slice(0, 8);
  }, [combinedTopPlays, feedFilter]);

  const totalLiveToday =
    todayNhlGames.length + todayCbbGames.length + todaySoccerFixtures.length;
  const nhlMl = nhlSnapshot.moneyline;

  return (
    <div className="hub-root home-root">
      {/* 1. LIVE SCROLLING SCOREBOARD TICKER (ALL GAMES TODAY: MATCHUP + TIME) */}
      <section
        id="home-scoreboard-ticker"
        className="home-ticker-bar"
        aria-label="Today's games scrolling scoreboard"
      >
        <div className="home-ticker-lead">
          <span className="nav-live-dot" />
          <span>TODAY&apos;S SLATE</span>
          <button
            type="button"
            className="home-ticker-pause"
            onClick={() => setTickerPaused((v) => !v)}
            title={tickerPaused ? "Resume scrolling" : "Pause scrolling"}
          >
            {tickerPaused ? "▶" : "❚❚"}
          </button>
        </div>

        <div className="home-ticker-viewport">
          <div className={`home-ticker-track ${tickerPaused ? "paused" : ""}`}>
            {[...tickerGames, ...tickerGames].map((item, idx) => (
              <button
                key={`${item.id}-${idx}`}
                type="button"
                className="home-ticker-tile"
                onClick={() => onNavigate(item.sport)}
              >
                <div className="home-ticker-top">
                  <span className={`ticker-lg-pill lg-${item.sport}`}>{item.league}</span>
                  <span className="ticker-time">{item.timeLabel}</span>
                </div>
                <div className="home-ticker-matchup">
                  {item.awayLogo && (
                    <img src={item.awayLogo} alt="" className="ticker-logo" loading="lazy" />
                  )}
                  <strong>{item.awayLabel}</strong>
                  <span className="ticker-sep">{item.sep}</span>
                  {item.homeLogo && (
                    <img src={item.homeLogo} alt="" className="ticker-logo" loading="lazy" />
                  )}
                  <strong>{item.homeLabel}</strong>
                </div>
                <span className="ticker-fav-chip">{item.favTag}</span>
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* 2. TODAY'S GAMES COUNT BY SPORT STRIP */}
      <section className="panel home-counts-panel" aria-label="Games today by sport">
        <div className="home-counts-head">
          <div>
            <h2 className="home-section-heading">Today&apos;s Slate by Sport</h2>
            <p className="home-section-sub">
              <strong>{totalLiveToday}</strong> games live today across active models (
              <strong>{todayNhlGames.length} NHL</strong> ·{" "}
              <strong>{todayCbbGames.length} CBB</strong> ·{" "}
              <strong>{todaySoccerFixtures.length} Soccer today</strong> /{" "}
              {soccerSnapshot.summary.upcoming_fixtures} upcoming) · 26–27 NHL ML{" "}
              <strong className="mono">
                {nhlMl ? `${nhlMl.wins}-${nhlMl.losses}` : "—"}
              </strong>
            </p>
          </div>
          <Link href="/tracker" className="home-tracker-link">
            📅 Open Bet Tracker →
          </Link>
        </div>

        <div className="home-counts-grid">
          {sportCounts.map((sp) => (
            <button
              key={sp.key}
              type="button"
              className={`home-sport-count-card ${sp.live ? "is-live" : "is-soon"}`}
              onClick={() => onNavigate(sp.key)}
            >
              <div className="hsc-top">
                <SportLogo sport={sp.key} size={22} />
                <span className="hsc-name">{sp.label}</span>
              </div>
              <div className="hsc-count-row">
                {sp.live ? (
                  <>
                    <strong className="mono hsc-num">{sp.countToday}</strong>
                    <span className="hsc-lbl">
                      {sp.countToday === 1 ? "Game Today" : "Games Today"}
                    </span>
                  </>
                ) : (
                  <span className="hsc-soon-pill">Coming Soon</span>
                )}
              </div>
              {sp.live && sp.upcomingCount !== undefined && sp.upcomingCount > sp.countToday && (
                <div className="hsc-sub-note">{sp.upcomingCount} upcoming</div>
              )}
            </button>
          ))}
        </div>
      </section>

      {/* 3. TODAY'S TOP MATCHUPS (SCREENSHOT-INSPIRED DARK BAND + 4 ELEVATED CARDS) */}
      <section className="home-featured-section" aria-label="Today's Top Matchups">
        <div className="home-featured-band">
          <div className="home-featured-header">
            <h2 className="home-featured-title">Today&apos;s Top Matchups</h2>
            <span className="home-featured-sub">
              Top model edges &amp; Bot Summaries from every active league today
            </span>
          </div>

          {/* Filter Pills Row (Screenshot Style) */}
          <div className="home-feat-pills">
            {(
              [
                { id: "FEATURED", label: "Featured", logo: null },
                { id: "NHL", label: "NHL", logo: "nhl" as SportLogoKey },
                { id: "CBB", label: "CBB", logo: "cbb" as SportLogoKey },
                { id: "EPL", label: "EPL", logo: "soccer" as SportLogoKey },
                { id: "BUNDESLIGA", label: "Bundesliga", logo: "soccer" as SportLogoKey },
                { id: "LALIGA", label: "La Liga", logo: "soccer" as SportLogoKey },
                { id: "SERIEA", label: "Serie A", logo: "soccer" as SportLogoKey },
                { id: "LIGUE1", label: "Ligue 1", logo: "soccer" as SportLogoKey },
                { id: "UEFA", label: "UCL / UEL", logo: "soccer" as SportLogoKey },
              ] as const
            ).map((f) => (
              <button
                key={f.id}
                type="button"
                className={`home-feat-pill ${matchupFilter === f.id ? "active" : ""}`}
                onClick={() => setMatchupFilter(f.id)}
              >
                {f.logo ? (
                  <SportLogo sport={f.logo} size={15} />
                ) : (
                  <span className="home-feat-star">★</span>
                )}
                <span>{f.label}</span>
              </button>
            ))}
          </div>

          {/* Quick Links Strip (Screenshot Style) */}
          <div className="home-feat-links">
            <button type="button" onClick={() => onNavigate("nhl", "predictions")}>
              NHL Scoreboard &amp; Picks
            </button>
            <button type="button" onClick={() => onNavigate("cbb")}>
              CBB PORPAGATU &amp; 1H Model
            </button>
            <button type="button" onClick={() => onNavigate("nhl", "props")}>
              NHL Player Props
            </button>
            <button type="button" onClick={() => onNavigate("soccer")}>
              7-League Soccer Odds
            </button>
            <button type="button" onClick={() => onNavigate("propbot")}>
              ⚡ PropBot Scanner
            </button>
            <Link href="/tracker">Bet Tracker</Link>
          </div>
        </div>

        {/* 4-Column Elevated Matchup Cards Overlapping the Dark Band */}
        <div className="home-featured-grid">
          {visibleMatchupCards.length === 0 ? (
            <div className="panel home-feat-empty">
              No scheduled matchups in this league filter right now — select{" "}
              <strong>★ Featured</strong> to see today&apos;s active games.
            </div>
          ) : (
            visibleMatchupCards.map((c) => {
              const pickAdded = activeCheckedIds.has(c.pickTrackPayload.id);
              return (
                <article key={c.key} className="home-feat-card">
                  {/* Top Badge + Kickoff/Puck-Drop Time */}
                  <div className="hfc-top-badges">
                    <span
                      className="hfc-league-badge"
                      style={{ background: c.leagueColor }}
                    >
                      {c.leagueCode}
                    </span>
                    <span className="hfc-time-pill">{c.dateTimeLabel}</span>
                  </div>

                  {/* Matchup Rows (Logo + Team + Win% + Odds Box) */}
                  <div className="hfc-teams-block">
                    <div className="hfc-team-row">
                      <div className="hfc-team-left">
                        {c.awayLogo && (
                          <img src={c.awayLogo} alt="" className="hfc-team-logo" loading="lazy" />
                        )}
                        <span className="hfc-team-abbr" title={c.awayName}>
                          {c.awayShort}
                        </span>
                      </div>
                      <div className="hfc-team-right">
                        <span className="hfc-prob mono">{c.awayProb.toFixed(0)}%</span>
                        <span className="hfc-odds-box mono">
                          {c.awayOdds !== null ? fmtAmerican(c.awayOdds) : "—"}
                        </span>
                      </div>
                    </div>

                    <div className="hfc-team-row">
                      <div className="hfc-team-left">
                        {c.homeLogo && (
                          <img src={c.homeLogo} alt="" className="hfc-team-logo" loading="lazy" />
                        )}
                        <span className="hfc-team-abbr" title={c.homeName}>
                          {c.homeShort}
                        </span>
                      </div>
                      <div className="hfc-team-right">
                        <span className="hfc-prob mono">{c.homeProb.toFixed(0)}%</span>
                        <span className="hfc-odds-box mono">
                          {c.homeOdds !== null ? fmtAmerican(c.homeOdds) : "—"}
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* MODEL PICK Section (Coral/Orange Badge Like Screenshot) */}
                  <div className="hfc-section-block">
                    <span className="hfc-pick-badge">MODEL PICK</span>
                    <div className="hfc-pick-row">
                      {c.pickLogo && (
                        <img src={c.pickLogo} alt="" className="hfc-pick-logo" loading="lazy" />
                      )}
                      <span className="hfc-pick-text">{c.pickText}</span>
                      <button
                        type="button"
                        className={`mini-add-btn ${pickAdded ? "added" : ""}`}
                        title={
                          pickAdded
                            ? "Remove from My Plays / Parlay"
                            : "Add Model Pick to My Plays / Parlay Builder"
                        }
                        onClick={() => onTogglePlay(c.pickTrackPayload)}
                      >
                        {pickAdded ? "✓" : "+"}
                      </button>
                    </div>
                  </div>

                  {/* BOT ANALYSIS Section (Blue Badge Like Screenshot) */}
                  <div className="hfc-section-block">
                    <span className="hfc-analysis-badge">BOT ANALYSIS</span>
                    <div className="hfc-analysis-headline">{c.analysisHeadline}</div>
                    <div className="hfc-analysis-snippet">{c.analysisSnippet}</div>
                  </div>

                  {/* Full-Width View Matchup Button (Screenshot Style) */}
                  <button
                    type="button"
                    className="hfc-view-btn"
                    onClick={() => onNavigate(c.sportKey, "predictions")}
                  >
                    View Matchup
                  </button>
                </article>
              );
            })
          )}
        </div>
      </section>

      {/* 4. ANIMATED 3D MULTI-SPORT VISUALIZER GRAPHIC */}
      <Sports3DVisualizer
        sports={sportCounts}
        totalGamesToday={totalLiveToday}
        totalEvPlays={combinedTopPlays.length}
        onSelectSport={(k) => onNavigate(k)}
      />

      {/* 5. TODAY'S TOP CROSS-SPORT EV+ PLAYS FEED */}
      <section className="suggested-panel">
        <div className="suggested-head">
          <div>
            <h2 className="panel-title">Today&apos;s Top Cross-Sport EV+ Plays</h2>
            <p className="panel-sub">
              Highest-edge model plays across <strong>NHL</strong> and{" "}
              <strong>European Soccer</strong> · Turn on <strong>Parlay Builder</strong> in the
              top bar to combine legs into one slip.
            </p>
          </div>
          <div className="pp-mkt-pills-wrap">
            {(
              [
                ["ALL", "All Live"],
                ["NHL", "NHL Only"],
                ["SOCCER", "Soccer Only"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                className={`pp-mkt-pill ${feedFilter === k ? "active" : ""}`}
                onClick={() => setFeedFilter(k)}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        {visiblePlays.length === 0 ? (
          <div className="empty-state">
            No EV+ plays match this filter right now. Open NHL or Soccer to browse the full slate.
          </div>
        ) : (
          <div className="suggested-grid">
            {visiblePlays.map((p) => {
              const isAdded = activeCheckedIds.has(p.id);
              const stake = unitSize !== null ? p.units * unitSize : null;
              const toWin =
                stake !== null ? calcWinProfit(stake, p.odds) : calcWinProfit(p.units, p.odds);

              return (
                <div key={p.id} className="suggested-card">
                  <div className="suggested-top">
                    <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                      <span
                        className={`sport-tag-pill ${
                          p.sport === "NHL" ? "sport-nhl" : "sport-soccer"
                        }`}
                      >
                        {p.leagueBadge}
                      </span>
                      <span className="suggested-mkt">{p.market}</span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                      <span className="conf-badge grade-a">{p.tier}</span>
                      <button
                        type="button"
                        className={`mini-add-btn ${isAdded ? "added" : ""}`}
                        title={isAdded ? "Remove from My Plays / Parlay" : "Add to My Plays / Parlay"}
                        onClick={() =>
                          onTogglePlay({
                            id: p.id,
                            sport: p.sport,
                            gameId: p.gameId,
                            date: p.date,
                            matchup: p.matchup,
                            market: p.market,
                            sideLabel: p.sideLabel,
                            odds: p.odds,
                            modelProb: p.modelProb,
                            units: p.units,
                          })
                        }
                      >
                        {isAdded ? "✓" : "+"}
                      </button>
                    </div>
                  </div>

                  <div>
                    <div className="suggested-play">
                      {p.sideLabel}{" "}
                      <span className="mono" style={{ color: "#0057b8" }}>
                        ({fmtAmerican(p.odds)})
                      </span>
                    </div>
                    <div className="suggested-matchup">
                      {p.matchup} · Model <strong>{p.modelProb.toFixed(1)}%</strong>
                    </div>
                  </div>

                  <div className="suggested-metrics">
                    <span className="edge-badge edge-pos">+{p.edgePct.toFixed(1)}% Edge</span>
                    <span className="stake-pill">
                      {p.units.toFixed(1)}u
                      {stake !== null ? ` · $${Math.round(stake)}` : ""}
                    </span>
                    <span style={{ color: "#0d8a55", fontWeight: 600 }}>
                      {stake !== null ? `Win $${Math.round(toWin)}` : `Win +${toWin.toFixed(2)}u`}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
