"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useMemo, useState } from "react";
import { SavedFilterBar } from "./SavedFilterBar";
import type { TrackedPlay } from "@/lib/canvasCards";
import { useSavedFiltersStore } from "@/lib/savedFilters";
import type {
  CompactPlayerLog,
  PlayerPropRow,
  PlayerPropsPayload,
  PropBookLine,
  PropHitBucket,
  PropMarketKey,
  PropPlayerProfile,
  TeamDefenseVsPos,
} from "@/lib/types";

type SubView = "props" | "defense";
type SideDir = "over" | "under";
type SortCol =
  | "player"
  | "chance"
  | "odds"
  | "defRank"
  | "l5"
  | "l10"
  | "l20"
  | "h2h"
  | "szn";
type ChartWindow = "l5" | "l10" | "l15" | "szn" | "h2h";
type ModalTab = "chart" | "defense" | "injuries";
type DefPosTab = "All" | "C" | "LW" | "RW" | "D" | "G";

const SKATER_MARKET_PILLS: Array<{ key: PropMarketKey; label: string; short: string; step: number }> = [
  { key: "sog", label: "Shots On Goal", short: "SOG", step: 1 },
  { key: "points", label: "Points", short: "Points", step: 1 },
  { key: "goals", label: "Goals", short: "Goals", step: 1 },
  { key: "assists", label: "Assists", short: "Assists", step: 1 },
  { key: "blocks", label: "Blocked Shots", short: "Blocks", step: 1 },
  { key: "hits", label: "Hits", short: "Hits", step: 1 },
  { key: "pim", label: "Penalty Mins", short: "PIM", step: 1 },
  { key: "toi", label: "Time On Ice", short: "TOI", step: 0.5 },
  { key: "sog_bs", label: "SOG + Blocks", short: "SOG+BS", step: 1 },
  { key: "p_pim", label: "Points + PIM", short: "P+PIM", step: 1 },
];

const ALL_MARKET_PILLS: Array<{ key: PropMarketKey; label: string; short: string; step: number }> = [
  ...SKATER_MARKET_PILLS,
  { key: "saves", label: "Goalie Saves", short: "Saves", step: 1 },
];

const MARKET_LABEL_MAP: Record<PropMarketKey, string> = Object.fromEntries(
  ALL_MARKET_PILLS.map((m) => [m.key, m.label])
) as Record<PropMarketKey, string>;

const MARKET_SHORT_MAP: Record<PropMarketKey, string> = Object.fromEntries(
  ALL_MARKET_PILLS.map((m) => [m.key, m.short])
) as Record<PropMarketKey, string>;

const DK_SUPPORTED_MARKETS = new Set<PropMarketKey>(["sog", "points", "goals", "assists", "saves"]);

function formatAmerican(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function formatDateTab(dateStr: string, index: number): string {
  const parts = dateStr.split("-").map(Number);
  if (parts.length !== 3) return dateStr;
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const monDay = dt.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
  if (index === 0) return `Today · ${monDay}`;
  const wk = dt.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
  return `${wk} · ${monDay}`;
}

function formatBarDate(dateStr: string): string {
  const parts = dateStr.split("-").map(Number);
  if (parts.length !== 3) return dateStr;
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const mon = dt.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
  return `${mon} ${parts[2]}`;
}

function formatStartTime(utcStr: string): string {
  if (!utcStr) return "TBD";
  const dt = new Date(utcStr);
  if (Number.isNaN(dt.getTime())) return "TBD";
  return (
    dt.toLocaleTimeString("en-US", {
      hour: "numeric",
      minute: "2-digit",
      timeZone: "America/New_York",
    }) + " ET"
  );
}

function teamLogoUrl(team: string): string {
  return `https://assets.nhle.com/logos/nhl/svg/${team}_light.svg`;
}

function defRankTone(rank: number): "weak" | "mid" | "elite" {
  // Higher rank (#21-32) = weaker defense (favorable for Overs = green)
  // Lower rank (#1-10) = elite defense (tough for Overs = red)
  if (rank >= 21) return "weak";
  if (rank >= 11) return "mid";
  return "elite";
}

function hitHeatTone(pct: number | null, total: number): "high" | "mid" | "low" | "empty" {
  if (pct === null || total === 0) return "empty";
  if (pct >= 70) return "high";
  if (pct >= 50) return "mid";
  return "low";
}

function chanceTone(pct: number): "high" | "mid" | "low" {
  if (pct >= 60) return "high";
  if (pct >= 48) return "mid";
  return "low";
}

function getLogStatValue(log: CompactPlayerLog, market: PropMarketKey): number {
  switch (market) {
    case "sog":
      return log.s;
    case "points":
      return log.p;
    case "goals":
      return log.g;
    case "assists":
      return log.a;
    case "blocks":
      return log.b;
    case "hits":
      return log.hi;
    case "pim":
      return log.pm;
    case "toi":
      return log.t;
    case "sog_bs":
      return log.s + log.b;
    case "p_pim":
      return log.p + log.pm;
    case "saves":
      return log.sv ?? 0;
  }
}

function flipBucketForSide(bucket: PropHitBucket, side: SideDir): PropHitBucket {
  if (side === "over" || bucket.total === 0 || bucket.pct === null) return bucket;
  const hit = bucket.total - bucket.hit;
  return {
    hit,
    total: bucket.total,
    pct: Math.round((1000 * hit) / bucket.total) / 10,
    avg: bucket.avg,
  };
}

function computeBucket(vals: number[], line: number, side: SideDir): PropHitBucket {
  const total = vals.length;
  if (total === 0) return { hit: 0, total: 0, pct: null, avg: null };
  const hit = vals.filter((v) => (side === "over" ? v > line : v < line)).length;
  const avg = vals.reduce((acc, v) => acc + v, 0) / total;
  return {
    hit,
    total,
    pct: Math.round((1000 * hit) / total) / 10,
    avg: Math.round(avg * 100) / 100,
  };
}

function computeMedian(vals: number[]): number | null {
  if (!vals.length) return null;
  const sorted = [...vals].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const med = sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
  return Math.round(med * 10) / 10;
}

// Client-side Poisson / NegBin / Normal survival approximation for live Alt Lines Chance%
function erfApprox(x: number): number {
  const sign = x < 0 ? -1 : 1;
  const ax = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * ax);
  const y =
    1 -
    (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
      t) *
      Math.exp(-ax * ax);
  return sign * y;
}

function normalCdf(z: number): number {
  return 0.5 * (1 + erfApprox(z / Math.SQRT2));
}

function logGamma(z: number): number {
  // Lanczos approximation
  const p = [
    676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012,
    9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  if (z < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * z)) - logGamma(1 - z);
  const zm = z - 1;
  let x = 0.99999999999980993;
  for (let i = 0; i < p.length; i++) x += p[i] / (zm + i + 1);
  const t = zm + p.length - 0.5;
  return 0.5 * Math.log(2 * Math.PI) + (zm + 0.5) * Math.log(t) - t + Math.log(x);
}

function estimateClientOverProb(
  market: PropMarketKey,
  line: number,
  mu: number,
  varRatio: number,
  std: number,
  sznVals: number[],
  l10Vals: number[]
): number {
  let paramP: number;
  if (market === "toi" || market === "saves") {
    const sigma = Math.max(std, market === "toi" ? 1.8 : 4.5);
    paramP = 1 - normalCdf((line - mu) / sigma);
  } else {
    const kMax = Math.floor(line);
    const muC = Math.max(0.03, mu);
    let cdf = 0;
    if (varRatio > 1.15) {
      const r = Math.max(0.5, muC / (varRatio - 1));
      const pNb = r / (r + muC);
      for (let k = 0; k <= kMax; k++) {
        const logPmf =
          logGamma(k + r) -
          logGamma(k + 1) -
          logGamma(r) +
          r * Math.log(pNb) +
          k * Math.log(1 - pNb);
        cdf += Math.exp(logPmf);
      }
    } else {
      let term = Math.exp(-muC);
      cdf = term;
      for (let k = 1; k <= kMax; k++) {
        term *= muC / k;
        cdf += term;
      }
    }
    paramP = Math.max(0, Math.min(1, 1 - cdf));
  }

  let blended = paramP;
  if (sznVals.length > 0) {
    const sznRate = (sznVals.filter((v) => v > line).length + 2 * paramP) / (sznVals.length + 2);
    const l10Rate =
      l10Vals.length > 0
        ? (l10Vals.filter((v) => v > line).length + 2 * paramP) / (l10Vals.length + 2)
        : sznRate;
    const empP = 0.55 * sznRate + 0.45 * l10Rate;
    blended = 0.68 * paramP + 0.32 * empP;
  }
  return Math.round(Math.max(3, Math.min(96, blended * 100)) * 10) / 10;
}

function PlayerHeadshot({
  src,
  name,
  team,
  size = 40,
}: {
  src: string;
  name: string;
  team: string;
  size?: number;
}) {
  const [failed, setFailed] = useState(false);
  const initials = name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  return (
    <div className="pp-avatar-wrap" style={{ width: size, height: size }}>
      {!src || failed ? (
        <div className="pp-avatar-fallback" style={{ width: size, height: size }}>
          {initials}
        </div>
      ) : (
        <img
          src={src}
          alt={name}
          className="pp-avatar-img"
          style={{ width: size, height: size }}
          loading="lazy"
          onError={() => setFailed(true)}
        />
      )}
      <img
        src={teamLogoUrl(team)}
        alt={team}
        className="pp-avatar-team-badge"
        loading="lazy"
      />
    </div>
  );
}

/* ============================================================================
   Screenshot-2 Defense vs Position Card Component (reused in Modal & Explorer)
   ============================================================================ */
function DefenseVsPosCard({
  teamDef,
  defaultPos = "All",
}: {
  teamDef: TeamDefenseVsPos;
  defaultPos?: DefPosTab;
}) {
  const [pos, setPos] = useState<DefPosTab>(defaultPos);

  const statDefs =
    pos === "G"
      ? [
          { key: "saves", label: "Opposing Saves" },
          { key: "shots", label: "Shots Faced" },
          { key: "goals", label: "Goals Allowed" },
        ]
      : [
          { key: "goals", label: "Goals" },
          { key: "assists", label: "Assists" },
          { key: "points", label: "Points" },
          { key: "shots", label: "Shots on Goal" },
          { key: "hits", label: "Hits" },
          { key: "blockedShots", label: "Blocked Shots" },
        ];

  const posData = teamDef.positions[pos] || teamDef.positions.All || {};
  const overallTone = defRankTone(teamDef.overallRank);

  return (
    <div className="dvp-card">
      <div className="dvp-header">
        <div className="dvp-title-row">
          <img src={teamLogoUrl(teamDef.team)} alt={teamDef.team} className="dvp-team-logo" />
          <div>
            <div className="dvp-title">{teamDef.team} Defense</div>
            <div className="dvp-sub">vs Position Rankings · 26/27 Season ({teamDef.gamesPlayed} GP)</div>
          </div>
        </div>
        <span className={`dvp-overall-pill tone-${overallTone}`}>
          #{teamDef.overallRank} DEF
        </span>
      </div>

      <div className="dvp-pos-tabs" role="tablist" aria-label="Position filter">
        {(["All", "C", "LW", "RW", "D", "G"] as DefPosTab[]).map((p) => (
          <button
            key={p}
            type="button"
            className={`dvp-pos-btn ${pos === p ? "active" : ""}`}
            onClick={() => setPos(p)}
          >
            {p}
          </button>
        ))}
      </div>

      <div className="dvp-col-labels">
        <span>STAT ALLOWED</span>
        <span>AVG/GAME SZN · RANK</span>
      </div>

      <div className="dvp-bars-list">
        {statDefs.map((sd) => {
          const item = posData[sd.key];
          if (!item) return null;
          const tone = defRankTone(item.rank);
          const span = Math.max(0.01, item.leagueMax - item.leagueMin);
          const pctWidth = Math.max(8, Math.min(100, ((item.avg - item.leagueMin) / span) * 85 + 15));

          return (
            <div key={sd.key} className="dvp-bar-row">
              <div className="dvp-bar-main">
                <div className="dvp-bar-label">{sd.label}</div>
                <div className="dvp-bar-track">
                  <div
                    className={`dvp-bar-fill tone-${tone}`}
                    style={{ width: `${pctWidth.toFixed(1)}%` }}
                  />
                </div>
              </div>
              <div className="dvp-bar-metrics">
                <span className="dvp-bar-avg">{item.avg.toFixed(1)}</span>
                <span className={`dvp-rank-box tone-${tone}`}>#{item.rank}</span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="dvp-legend">
        <span>Def rank (higher = weaker):</span>
        <span className="dvp-leg-item">
          <i className="dvp-dot tone-weak" /> #21–32 Weak
        </span>
        <span className="dvp-leg-item">
          <i className="dvp-dot tone-mid" /> #11–20 Mid
        </span>
        <span className="dvp-leg-item">
          <i className="dvp-dot tone-elite" /> #1–10 Elite
        </span>
      </div>
    </div>
  );
}

/* ============================================================================
   Screenshot-3 Player Prop Deep-Dive Modal
   ============================================================================ */
function PlayerDeepDiveModal({
  player,
  initialMarket,
  initialLine,
  initialSide,
  payload,
  onClose,
  isTracked,
  onToggleTrack,
  parlayMode,
}: {
  player: PropPlayerProfile;
  initialMarket: PropMarketKey;
  initialLine: number;
  initialSide: SideDir;
  payload: PlayerPropsPayload;
  onClose: () => void;
  isTracked: (id: string) => boolean;
  onToggleTrack: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  parlayMode: boolean;
}) {
  const isGoalie = player.position === "G";
  const availableMarkets = isGoalie
    ? ALL_MARKET_PILLS.filter((m) => m.key === "saves")
    : SKATER_MARKET_PILLS;

  const [market, setMarket] = useState<PropMarketKey>(
    isGoalie ? "saves" : initialMarket
  );
  const [line, setLine] = useState<number>(initialLine);
  const [side, setSide] = useState<SideDir>(initialSide);
  const [windowKey, setWindowKey] = useState<ChartWindow>("l10");
  const [modalTab, setModalTab] = useState<ModalTab>("chart");
  const [haFilter, setHaFilter] = useState<"all" | "home" | "away">("all");
  const [toiFilterOn, setToiFilterOn] = useState<boolean>(false);
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const toiThreshold = Math.max(10, Math.floor(player.avgToi));

  const switchMarket = (nextMkt: PropMarketKey) => {
    setMarket(nextMkt);
    const dkLines = player.bookLines[nextMkt] || [];
    const primary = dkLines.find((l) => l.isPrimary) || dkLines[0];
    if (primary) {
      setLine(primary.line);
      return;
    }
    const rate = player.rates[nextMkt];
    if (nextMkt === "toi") {
      setLine(Math.max(10.5, Math.floor(player.avgToi) - 0.5));
    } else if (nextMkt === "saves") {
      setLine(rate ? Math.floor(rate.mu) + 0.5 : 24.5);
    } else if (nextMkt === "sog_bs") {
      setLine(rate ? Math.max(1.5, Math.floor(rate.mu) - 0.5) : 2.5);
    } else if (rate && rate.mu >= 1.7) {
      setLine(Math.max(0.5, Math.floor(rate.mu) - 0.5));
    } else {
      setLine(0.5);
    }
  };

  // Filtered 2026-27 logs for quick filters (Home/Away & TOI)
  const filteredSznLogs = useMemo(() => {
    return player.logs.filter((l) => {
      if (haFilter === "home" && l.h !== 1) return false;
      if (haFilter === "away" && l.h !== 0) return false;
      if (toiFilterOn && l.t < toiThreshold) return false;
      return true;
    });
  }, [player.logs, haFilter, toiFilterOn, toiThreshold]);

  const filteredH2hLogs = useMemo(() => {
    return player.h2hLogs.filter((l) => {
      if (haFilter === "home" && l.h !== 1) return false;
      if (haFilter === "away" && l.h !== 0) return false;
      if (toiFilterOn && l.t < toiThreshold) return false;
      return true;
    });
  }, [player.h2hLogs, haFilter, toiFilterOn, toiThreshold]);

  const windowSummary = useMemo(() => {
    const vals26 = filteredSznLogs.map((l) => getLogStatValue(l, market));
    const valsH2h = filteredH2hLogs.map((l) => getLogStatValue(l, market));
    return {
      l5: computeBucket(vals26.slice(0, 5), line, side),
      l10: computeBucket(vals26.slice(0, 10), line, side),
      l15: computeBucket(vals26.slice(0, 15), line, side),
      szn: computeBucket(vals26, line, side),
      h2h: computeBucket(valsH2h, line, side),
    };
  }, [filteredSznLogs, filteredH2hLogs, market, line, side]);

  // Active logs for the bar chart (displayed left = oldest -> right = newest)
  const chartLogs = useMemo(() => {
    let slice: CompactPlayerLog[];
    if (windowKey === "l5") slice = filteredSznLogs.slice(0, 5);
    else if (windowKey === "l10") slice = filteredSznLogs.slice(0, 10);
    else if (windowKey === "l15") slice = filteredSznLogs.slice(0, 15);
    else if (windowKey === "h2h") slice = filteredH2hLogs.slice(0, 15);
    else slice = filteredSznLogs.slice(0, 25);
    return [...slice].reverse();
  }, [filteredSznLogs, filteredH2hLogs, windowKey]);

  const chartVals = useMemo(
    () => chartLogs.map((l) => getLogStatValue(l, market)),
    [chartLogs, market]
  );

  const activeBucket = windowSummary[windowKey];
  const activeMedian = useMemo(() => computeMedian(chartVals), [chartVals]);

  // Matching DraftKings odds for current market + line
  const matchedBookLine: PropBookLine | undefined = useMemo(() => {
    const list = player.bookLines[market] || [];
    return list.find((b) => Math.abs(b.line - line) < 0.05);
  }, [player.bookLines, market, line]);

  // Dynamic Model Chance% for current market + alt line
  const modelChance = useMemo(() => {
    const rate = player.rates[market];
    const sznVals = player.logs.map((l) => getLogStatValue(l, market));
    const l10Vals = sznVals.slice(0, 10);
    if (!rate) {
      const b = computeBucket(sznVals, line, side);
      return b.pct ?? 50;
    }
    const overP = estimateClientOverProb(
      market,
      line,
      rate.mu,
      rate.varRatio,
      rate.std,
      sznVals,
      l10Vals
    );
    return side === "over" ? overP : Math.round((100 - overP) * 10) / 10;
  }, [player, market, line, side]);

  const stepSize = market === "toi" ? 0.5 : 1;
  const minLine = market === "toi" ? 8.5 : market === "saves" ? 15.5 : 0.5;
  const maxLine =
    market === "toi"
      ? 28.5
      : market === "saves"
      ? 38.5
      : market === "sog_bs"
      ? 9.5
      : 6.5;

  const adjustLine = (delta: number) => {
    const next = Math.round((line + delta) * 10) / 10;
    setLine(Math.max(minLine, Math.min(maxLine, next)));
  };

  // Bar chart scale
  const maxChartVal = Math.max(line * 1.25, ...chartVals, market === "toi" ? 24 : 2);
  const lineBottomPct = Math.max(6, Math.min(92, (line / maxChartVal) * 100));

  const oppDef = payload.defenseVsPos[player.opponent];
  const gameObj = payload.games.find((g) => g.gameId === player.gameId);

  const trackId = `prop-${player.gameId}-${player.playerId}-${market}-${line}-${side}`;
  const tracked = isTracked(trackId);
  const activeOdds = side === "over" ? matchedBookLine?.overOdds ?? null : matchedBookLine?.underOdds ?? null;

  const handleTrack = () => {
    onToggleTrack({
      id: trackId,
      gameId: player.gameId,
      date: player.date,
      matchup: player.matchup,
      market: "Player Prop",
      sideLabel: `${player.name} ${side === "over" ? "O" : "U"} ${line} ${MARKET_SHORT_MAP[market]}`,
      odds: activeOdds,
      modelProb: modelChance,
      units: 1.0,
    });
  };

  const oppMarketDefRank = player.rates[market]?.defRank ?? player.oppOverallDefRank;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`${player.name} Player Prop Analysis`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="pp-modal-card">
        {/* Top Player Header */}
        <div className="pp-modal-header">
          <div className="pp-modal-player-left">
            <PlayerHeadshot src={player.headshot} name={player.name} team={player.team} size={56} />
            <div>
              <div className="pp-modal-meta">
                <span>{player.matchup}</span>
                <span>·</span>
                <span>{formatStartTime(player.startTimeUTC)}</span>
                <span>·</span>
                <span className={`pp-def-inline tone-${defRankTone(oppMarketDefRank)}`}>
                  vs {player.opponent} Def #{oppMarketDefRank}
                </span>
              </div>
              <div className="pp-modal-name-row">
                <h3>{player.name}</h3>
                <span className="pp-pos-chip">{player.position}</span>
                {player.injuryStatus && (
                  <span className="pp-inj-chip">{player.injuryStatus}</span>
                )}
              </div>
              <div className="pp-modal-prop-subtitle">
                {MARKET_LABEL_MAP[market]} ·{" "}
                <strong>
                  {side === "over" ? "Over" : "Under"} {line}
                </strong>
                {" · "}
                Model Chance:{" "}
                <strong className={`pp-chance-text tone-${chanceTone(modelChance)}`}>
                  {modelChance.toFixed(1)}%
                </strong>
                {player.rates[market] && (
                  <span className="pp-proj-note">
                    {" "}
                    (Proj: {player.rates[market].mu.toFixed(2)})
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="pp-modal-actions">
            {matchedBookLine ? (
              <div className="pp-dk-odds-pill">
                <span className="pp-dk-tag">DK</span>
                <span className="pp-dk-line">L {line}</span>
                <button
                  type="button"
                  className={`pp-dk-side-btn ${side === "over" ? "active" : ""}`}
                  onClick={() => setSide("over")}
                >
                  O {formatAmerican(matchedBookLine.overOdds)}
                </button>
                <button
                  type="button"
                  className={`pp-dk-side-btn ${side === "under" ? "active" : ""}`}
                  onClick={() => setSide("under")}
                >
                  U {formatAmerican(matchedBookLine.underOdds)}
                </button>
              </div>
            ) : (
              <div className="pp-side-toggle-sm">
                <button
                  type="button"
                  className={side === "over" ? "active" : ""}
                  onClick={() => setSide("over")}
                >
                  Over {line}
                </button>
                <button
                  type="button"
                  className={side === "under" ? "active" : ""}
                  onClick={() => setSide("under")}
                >
                  Under {line}
                </button>
              </div>
            )}

            <button
              type="button"
              className={`pp-track-modal-btn ${tracked ? "tracked" : ""} ${parlayMode ? "parlay-mode" : ""}`}
              onClick={handleTrack}
            >
              {parlayMode
                ? tracked
                  ? "✓ In Parlay"
                  : "+ Add Parlay Leg"
                : tracked
                ? "✓ Tracked"
                : "+ Track Play"}
            </button>

            <button type="button" className="modal-close-btn" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>

        {/* Modal Sub-Tabs */}
        <div className="pp-modal-nav">
          <button
            type="button"
            className={modalTab === "chart" ? "active" : ""}
            onClick={() => setModalTab("chart")}
          >
            Prop Chart & Logs
          </button>
          <button
            type="button"
            className={modalTab === "defense" ? "active" : ""}
            onClick={() => setModalTab("defense")}
          >
            {player.opponent} Defense vs Pos
          </button>
          <button
            type="button"
            className={modalTab === "injuries" ? "active" : ""}
            onClick={() => setModalTab("injuries")}
          >
            Injuries & Goalies
          </button>
        </div>

        <div className="pp-modal-body">
          {modalTab === "chart" && (
            <>
              {/* Market Switcher Pills (Screenshot 3 — NO PPP!) */}
              <div className="pp-market-strip">
                {availableMarkets.map((m) => {
                  const bk = player.bookLines[m.key];
                  const primaryLine = bk?.find((b) => b.isPrimary)?.line ?? bk?.[0]?.line;
                  const isActive = market === m.key;
                  return (
                    <button
                      key={m.key}
                      type="button"
                      className={`pp-mkt-tile ${isActive ? "active" : ""}`}
                      onClick={() => switchMarket(m.key)}
                    >
                      <span className="pp-mkt-tile-name">{m.short}</span>
                      <span className="pp-mkt-tile-line">
                        {isActive ? line : primaryLine !== undefined ? primaryLine : "—"}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Quick Filters Strip (Screenshot 3) */}
              <div className="pp-quick-filters">
                <span className="pp-qf-label">QUICK FILTERS</span>
                <button
                  type="button"
                  className={`pp-qf-pill ${haFilter === "all" ? "active" : ""}`}
                  onClick={() => setHaFilter("all")}
                >
                  All Splits
                </button>
                <button
                  type="button"
                  className={`pp-qf-pill ${haFilter === (player.isHome ? "home" : "away") ? "active" : ""}`}
                  onClick={() =>
                    setHaFilter((prev) =>
                      prev === (player.isHome ? "home" : "away")
                        ? "all"
                        : player.isHome
                        ? "home"
                        : "away"
                    )
                  }
                >
                  {player.isHome ? "Home Only" : "Away Only"}
                </button>
                <button
                  type="button"
                  className={`pp-qf-pill ${haFilter === (player.isHome ? "away" : "home") ? "active" : ""}`}
                  onClick={() =>
                    setHaFilter((prev) =>
                      prev === (player.isHome ? "away" : "home")
                        ? "all"
                        : player.isHome
                        ? "away"
                        : "home"
                    )
                  }
                >
                  {player.isHome ? "Away Only" : "Home Only"}
                </button>
                {!isGoalie && (
                  <button
                    type="button"
                    className={`pp-qf-pill ${toiFilterOn ? "active" : ""}`}
                    onClick={() => setToiFilterOn((v) => !v)}
                  >
                    Ice time {toiThreshold}+ min
                  </button>
                )}

                {/* Live DK Milestone Quick-Pick Chips if available */}
                {(player.bookLines[market] || []).length > 1 && (
                  <div className="pp-dk-alt-chips">
                    <span className="pp-qf-label">DK LINES:</span>
                    {(player.bookLines[market] || []).map((bl) => (
                      <button
                        key={bl.line}
                        type="button"
                        className={`pp-dk-alt-chip ${Math.abs(bl.line - line) < 0.05 ? "active" : ""}`}
                        onClick={() => setLine(bl.line)}
                      >
                        {bl.line} ({formatAmerican(side === "over" ? bl.overOdds : bl.underOdds)})
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Hit Rate Summary + Window Tabs (Screenshot 3) */}
              <div className="pp-chart-summary-row">
                <div className="pp-chart-kpi">
                  <div className="pp-chart-kpi-label">
                    {windowKey === "l5"
                      ? "LAST 5"
                      : windowKey === "l10"
                      ? "LAST 10"
                      : windowKey === "l15"
                      ? "LAST 15"
                      : windowKey === "szn"
                      ? "2026-27 SZN"
                      : `H2H vs ${player.opponent}`}
                  </div>
                  <div className="pp-chart-kpi-main">
                    <span className={`pp-big-pct tone-${hitHeatTone(activeBucket.pct, activeBucket.total)}`}>
                      {activeBucket.pct !== null ? `${Math.round(activeBucket.pct)}%` : "—"}
                    </span>
                    <span className="pp-big-count">
                      {activeBucket.hit} of {activeBucket.total}
                    </span>
                  </div>
                  <div className="pp-chart-kpi-sub">
                    <span>
                      Average: <strong>{activeBucket.avg !== null ? activeBucket.avg.toFixed(1) : "—"}</strong>
                    </span>
                    <span>
                      Median: <strong>{activeMedian !== null ? activeMedian.toFixed(1) : "—"}</strong>
                    </span>
                  </div>
                </div>

                <div className="pp-window-tabs">
                  {(
                    [
                      { k: "l5", label: "L5" },
                      { k: "l10", label: "L10" },
                      { k: "l15", label: "L15" },
                      { k: "szn", label: "2026" },
                      { k: "h2h", label: "H2H" },
                    ] as Array<{ k: ChartWindow; label: string }>
                  ).map((wt) => {
                    const b = windowSummary[wt.k];
                    const tone = hitHeatTone(b.pct, b.total);
                    return (
                      <button
                        key={wt.k}
                        type="button"
                        className={`pp-win-card ${windowKey === wt.k ? "active" : ""}`}
                        onClick={() => setWindowKey(wt.k)}
                      >
                        <span className="pp-win-label">{wt.label}</span>
                        <span className={`pp-win-pct tone-${tone}`}>
                          {b.pct !== null ? `${Math.round(b.pct)}%` : "—"}
                        </span>
                        <span className="pp-win-avg">
                          {b.avg !== null ? `Avg ${b.avg.toFixed(1)}` : "0 gm"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Game-by-Game Bar Chart (Screenshot 3!) */}
              <div className="pp-bar-chart-shell">
                {chartLogs.length === 0 ? (
                  <div className="pp-chart-empty">
                    No games match the active Quick Filters for this window.
                  </div>
                ) : (
                  <div className="pp-bar-chart-scroll">
                    <div className="pp-bar-chart-area">
                      {/* Horizontal Dashed Threshold Line */}
                      <div
                        className="pp-threshold-line"
                        style={{ bottom: `calc(54px + ${lineBottomPct}% * 0.72)` }}
                      >
                        <span className="pp-threshold-pill">{line}</span>
                      </div>

                      {chartLogs.map((lg, idx) => {
                        const val = getLogStatValue(lg, market);
                        const isHit = side === "over" ? val > line : val < line;
                        const barHeightPct =
                          val <= 0 ? 3 : Math.max(10, Math.min(100, (val / maxChartVal) * 100));
                        const displayVal = market === "toi" ? val.toFixed(1) : String(val);

                        return (
                          <div
                            key={`${lg.d}-${idx}`}
                            className="pp-bar-col"
                            onMouseEnter={() => setHoveredIdx(idx)}
                            onMouseLeave={() => setHoveredIdx(null)}
                          >
                            {hoveredIdx === idx && (
                              <div
                                className={`pp-bar-tooltip ${
                                  idx <= 1
                                    ? "align-left"
                                    : idx >= chartLogs.length - 2
                                    ? "align-right"
                                    : ""
                                }`}
                              >
                                <div className="pp-tt-top">
                                  {lg.h ? "vs" : "@"} {lg.o} · {formatBarDate(lg.d)}
                                </div>
                                {isGoalie ? (
                                  <div className="pp-tt-stats">
                                    SV: <b>{lg.sv ?? 0}</b> · SA: {lg.s} · GA: {lg.ga ?? 0} · TOI: {lg.t}m
                                  </div>
                                ) : (
                                  <div className="pp-tt-stats">
                                    G:{lg.g} A:{lg.a} P:<b>{lg.p}</b> · SOG:<b>{lg.s}</b> · HIT:{lg.hi} · BLK:{lg.b} · TOI:{lg.t}m
                                  </div>
                                )}
                              </div>
                            )}

                            <div className="pp-bar-plot-cell">
                              <div
                                className={`pp-bar-rect ${isHit ? "hit" : "miss"} ${val === 0 ? "zero" : ""}`}
                                style={{ height: `${barHeightPct.toFixed(1)}%` }}
                              >
                                <span className={`pp-bar-val-badge ${isHit ? "hit" : "miss"}`}>
                                  {displayVal}
                                </span>
                              </div>
                            </div>

                            <div className="pp-bar-x-axis">
                              <img
                                src={teamLogoUrl(lg.o)}
                                alt={lg.o}
                                className="pp-bar-opp-logo"
                                loading="lazy"
                              />
                              <span className="pp-bar-date">{formatBarDate(lg.d)}</span>
                            </div>
                          </div>
                        );
                      })}

                      {/* Upcoming Opponent "?" Slot (Screenshot 3 right column!) */}
                      <div className="pp-bar-col upcoming">
                        <div className="pp-bar-plot-cell">
                          <div className="pp-bar-upcoming-box">
                            <span>?</span>
                          </div>
                        </div>
                        <div className="pp-bar-x-axis">
                          <img
                            src={teamLogoUrl(player.opponent)}
                            alt={player.opponent}
                            className="pp-bar-opp-logo"
                            loading="lazy"
                          />
                          <span className="pp-bar-date">{formatBarDate(player.date)}</span>
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Alt Lines Interactive Slider & Stepper (Screenshot 3 bottom!) */}
              <div className="pp-alt-lines-bar">
                <span className="pp-alt-label">
                  Alt Lines: <strong>{line}</strong>
                </span>
                <input
                  type="range"
                  min={minLine}
                  max={maxLine}
                  step={stepSize}
                  value={line}
                  onChange={(e) => setLine(parseFloat(e.target.value))}
                  className="pp-alt-slider"
                  aria-label="Adjust alt line"
                />
                <div className="pp-alt-steppers">
                  <button
                    type="button"
                    onClick={() => adjustLine(-stepSize)}
                    disabled={line <= minLine}
                    aria-label="Decrease line"
                  >
                    −
                  </button>
                  <button
                    type="button"
                    onClick={() => adjustLine(stepSize)}
                    disabled={line >= maxLine}
                    aria-label="Increase line"
                  >
                    +
                  </button>
                </div>
              </div>
            </>
          )}

          {modalTab === "defense" && oppDef && (
            <DefenseVsPosCard
              teamDef={oppDef}
              defaultPos={player.position as DefPosTab}
            />
          )}

          {modalTab === "injuries" && (
            <div className="pp-injuries-grid">
              {gameObj && (
                <>
                  <div className="pp-inj-panel">
                    <div className="pp-inj-panel-hdr">
                      <img src={gameObj.awayLogo} alt={gameObj.awayTeam} className="pp-inj-logo" />
                      <span>{gameObj.awayTeam} Goalie & Injuries</span>
                    </div>
                    {gameObj.awayGoalie && (
                      <div className="pp-inj-goalie-row">
                        <strong>Proj. Starter:</strong> {gameObj.awayGoalie.name} (
                        {gameObj.awayGoalie.savePct2Yr.toFixed(3).replace(/^0/, "")} SV% ·{" "}
                        {gameObj.awayGoalie.gsax602Yr >= 0 ? "+" : ""}
                        {gameObj.awayGoalie.gsax602Yr.toFixed(2)} GSAx/60)
                      </div>
                    )}
                    {gameObj.injuries.away.length === 0 ? (
                      <p className="pp-inj-none">No reported injuries on ESPN.</p>
                    ) : (
                      <ul className="pp-inj-list">
                        {gameObj.injuries.away.map((inj, i) => (
                          <li key={i}>
                            <div className="pp-inj-item-top">
                              <strong>{inj.name}</strong>{" "}
                              {inj.position && <span className="pp-pos-chip">{inj.position}</span>}
                              <span className="pp-inj-status">{inj.status}</span>
                            </div>
                            {inj.comment && <p className="pp-inj-comment">{inj.comment}</p>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="pp-inj-panel">
                    <div className="pp-inj-panel-hdr">
                      <img src={gameObj.homeLogo} alt={gameObj.homeTeam} className="pp-inj-logo" />
                      <span>{gameObj.homeTeam} Goalie & Injuries</span>
                    </div>
                    {gameObj.homeGoalie && (
                      <div className="pp-inj-goalie-row">
                        <strong>Proj. Starter:</strong> {gameObj.homeGoalie.name} (
                        {gameObj.homeGoalie.savePct2Yr.toFixed(3).replace(/^0/, "")} SV% ·{" "}
                        {gameObj.homeGoalie.gsax602Yr >= 0 ? "+" : ""}
                        {gameObj.homeGoalie.gsax602Yr.toFixed(2)} GSAx/60)
                      </div>
                    )}
                    {gameObj.injuries.home.length === 0 ? (
                      <p className="pp-inj-none">No reported injuries on ESPN.</p>
                    ) : (
                      <ul className="pp-inj-list">
                        {gameObj.injuries.home.map((inj, i) => (
                          <li key={i}>
                            <div className="pp-inj-item-top">
                              <strong>{inj.name}</strong>{" "}
                              {inj.position && <span className="pp-pos-chip">{inj.position}</span>}
                              <span className="pp-inj-status">{inj.status}</span>
                            </div>
                            {inj.comment && <p className="pp-inj-comment">{inj.comment}</p>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ============================================================================
   Main PlayerPropsTab Component
   ============================================================================ */
export default function PlayerPropsTab({
  isTracked,
  onToggleTrack,
  trackedCount,
  onOpenMyPlays,
  parlayMode,
  parlayCount,
  onToggleParlayMode,
  cloudSignedIn = false,
}: {
  isTracked: (id: string) => boolean;
  onToggleTrack: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  trackedCount: number;
  onOpenMyPlays: () => void;
  parlayMode: boolean;
  parlayCount: number;
  onToggleParlayMode: () => void;
  cloudSignedIn?: boolean;
}) {
  const [payload, setPayload] = useState<PlayerPropsPayload | null>(null);
  const [loadError, setLoadError] = useState<string>("");

  // Sub-view: Props Table vs 32-Team Defense vs Position Explorer
  const [subView, setSubView] = useState<SubView>("props");

  // Filter controls
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [selectedGameId, setSelectedGameId] = useState<string>("all");
  const [selectedMarkets, setSelectedMarkets] = useState<PropMarketKey[]>([
    "sog",
    "points",
  ]);
  const [sideDir, setSideDir] = useState<SideDir>("over");
  const [positionFilter, setPositionFilter] = useState<string>("ALL");

  // Opponent Defense Rank Dual Slider (#1 Elite .. #32 Weak)
  const [defRankMin, setDefRankMin] = useState<number>(1);
  const [defRankMax, setDefRankMax] = useState<number>(32);

  // Odds filter
  const [oddsMinStr, setOddsMinStr] = useState<string>("-350");
  const [oddsMaxStr, setOddsMaxStr] = useState<string>("+500");
  const [dkOnly, setDkOnly] = useState<boolean>(true);

  // Table sort & pagination
  const [sortCol, setSortCol] = useState<SortCol>("l10");
  const [sortAsc, setSortAsc] = useState<boolean>(false);
  const [visibleCount, setVisibleCount] = useState<number>(60);

  // Saved NHL Player Props Filters hydration
  const savedStore = useSavedFiltersStore();
  const savedPropsDefault = savedStore.defaults["nhl_props"];
  const savedPropsKey = savedPropsDefault ? JSON.stringify(savedPropsDefault) : "";
  const [appliedPropsKey, setAppliedPropsKey] = useState<string>("");

  const applyPropsFilterConfig = (cfg: Record<string, unknown>) => {
    if (Array.isArray(cfg.selectedMarkets)) {
      setSelectedMarkets(cfg.selectedMarkets as PropMarketKey[]);
    }
    if (cfg.sideDir === "over" || cfg.sideDir === "under") setSideDir(cfg.sideDir);
    if (typeof cfg.positionFilter === "string") setPositionFilter(cfg.positionFilter);
    if (typeof cfg.defRankMin === "number") setDefRankMin(cfg.defRankMin);
    if (typeof cfg.defRankMax === "number") setDefRankMax(cfg.defRankMax);
    if (typeof cfg.oddsMinStr === "string") setOddsMinStr(cfg.oddsMinStr);
    if (typeof cfg.oddsMaxStr === "string") setOddsMaxStr(cfg.oddsMaxStr);
    if (typeof cfg.dkOnly === "boolean") setDkOnly(cfg.dkOnly);
    if (typeof cfg.sortCol === "string") setSortCol(cfg.sortCol as SortCol);
  };

  if (savedPropsKey && savedPropsKey !== appliedPropsKey) {
    setAppliedPropsKey(savedPropsKey);
    applyPropsFilterConfig(savedPropsDefault);
  }

  // Deep-dive modal state
  const [activeModal, setActiveModal] = useState<{
    playerKey: string;
    market: PropMarketKey;
    line: number;
  } | null>(null);

  // Standalone Defense vs Position Explorer state
  const [explorerPos, setExplorerPos] = useState<DefPosTab>("All");
  const [explorerTeam, setExplorerTeam] = useState<string>("");
  const [explorerSortKey, setExplorerSortKey] = useState<string>("overall");

  useEffect(() => {
    let alive = true;
    fetch("/data/nhl/player_props.json")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<PlayerPropsPayload>;
      })
      .then((data) => {
        if (!alive) return;
        setPayload(data);
        if (data.dates.length > 0) {
          setSelectedDate(data.dates[0]);
        }
        const firstTeam = Object.keys(data.defenseVsPos).sort()[0];
        if (firstTeam) {
          setExplorerTeam(data.games[0]?.homeTeam || firstTeam);
        }
      })
      .catch((err) => {
        if (!alive) return;
        setLoadError(err instanceof Error ? err.message : "Failed to load player props.");
      });
    return () => {
      alive = false;
    };
  }, []);

  const gamesForDate = useMemo(() => {
    if (!payload) return [];
    if (!selectedDate || selectedDate === "all") return payload.games;
    return payload.games.filter((g) => g.date === selectedDate);
  }, [payload, selectedDate]);

  const dateHasDkOdds = useMemo(() => {
    if (!payload) return false;
    return payload.props.some(
      (p) => (selectedDate === "all" || p.date === selectedDate) && p.hasBookOdds
    );
  }, [payload, selectedDate]);

  const selectedHasOnlyNonDkMarkets = useMemo(() => {
    if (selectedMarkets.length === 0) return false;
    return selectedMarkets.every((m) => !DK_SUPPORTED_MARKETS.has(m));
  }, [selectedMarkets]);

  const effectiveDkOnly = dkOnly && dateHasDkOdds && !selectedHasOnlyNonDkMarkets;

  const toggleMarket = (mkt: PropMarketKey) => {
    setVisibleCount(60);
    setSelectedMarkets((prev) => {
      if (prev.includes(mkt)) {
        return prev.filter((x) => x !== mkt);
      }
      return [...prev, mkt];
    });
    // If user clicks a non-DK market like Blocks/Hits/TOI, automatically uncheck DK-only so rows appear immediately
    if (!DK_SUPPORTED_MARKETS.has(mkt)) {
      setDkOnly(false);
    }
  };

  const handleSort = (col: SortCol) => {
    if (sortCol === col) {
      setSortAsc((v) => !v);
    } else {
      setSortCol(col);
      setSortAsc(col === "player");
    }
  };

  const filteredProps = useMemo(() => {
    if (!payload) return [];
    const q = searchQuery.trim().toLowerCase();
    const minOddsVal = oddsMinStr.trim() !== "" ? Number(oddsMinStr) : null;
    const maxOddsVal = oddsMaxStr.trim() !== "" ? Number(oddsMaxStr) : null;

    const rows = payload.props.filter((r) => {
      if (selectedDate && selectedDate !== "all" && r.date !== selectedDate) return false;
      if (selectedGameId !== "all" && String(r.gameId) !== selectedGameId) return false;
      if (selectedMarkets.length > 0 && !selectedMarkets.includes(r.market)) return false;
      if (positionFilter !== "ALL" && r.position !== positionFilter) return false;

      // Opponent Defense Rank Slider filter (#1 .. #32)
      if (r.oppDefRank < defRankMin || r.oppDefRank > defRankMax) return false;

      // Search bar (player name, team, opponent, matchup, market)
      if (q) {
        const hay = `${r.name} ${r.team} ${r.opponent} ${r.matchup} ${r.marketLabel}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }

      // Live DraftKings odds filter
      const activeOdds = sideDir === "over" ? r.overOdds : r.underOdds;
      if (effectiveDkOnly && activeOdds === null) return false;

      if (activeOdds !== null) {
        if (minOddsVal !== null && !Number.isNaN(minOddsVal) && activeOdds < minOddsVal) {
          return false;
        }
        if (maxOddsVal !== null && !Number.isNaN(maxOddsVal) && activeOdds > maxOddsVal) {
          return false;
        }
      }

      return true;
    });

    const getVal = (r: PlayerPropRow): number | string => {
      switch (sortCol) {
        case "player":
          return r.name.toLowerCase();
        case "chance":
          return sideDir === "over" ? r.overChance : r.underChance;
        case "odds": {
          const o = sideDir === "over" ? r.overOdds ?? r.fairOverOdds : r.underOdds ?? r.fairUnderOdds;
          return o;
        }
        case "defRank":
          return r.oppDefRank;
        case "l5":
          return flipBucketForSide(r.l5, sideDir).pct ?? -1;
        case "l10":
          return flipBucketForSide(r.l10, sideDir).pct ?? -1;
        case "l20":
          return flipBucketForSide(r.l20, sideDir).pct ?? -1;
        case "h2h":
          return flipBucketForSide(r.h2h, sideDir).pct ?? -1;
        case "szn":
          return flipBucketForSide(r.szn, sideDir).pct ?? -1;
      }
    };

    rows.sort((a, b) => {
      const va = getVal(a);
      const vb = getVal(b);
      if (va === vb) {
        const ca = sideDir === "over" ? a.overChance : a.underChance;
        const cb = sideDir === "over" ? b.overChance : b.underChance;
        return cb - ca;
      }
      if (typeof va === "string" && typeof vb === "string") {
        return sortAsc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      return sortAsc ? Number(va) - Number(vb) : Number(vb) - Number(va);
    });

    return rows;
  }, [
    payload,
    selectedDate,
    selectedGameId,
    selectedMarkets,
    positionFilter,
    defRankMin,
    defRankMax,
    searchQuery,
    oddsMinStr,
    oddsMaxStr,
    effectiveDkOnly,
    sideDir,
    sortCol,
    sortAsc,
  ]);

  const sortedDefTeams = useMemo(() => {
    if (!payload) return [];
    const list = Object.values(payload.defenseVsPos);
    list.sort((a, b) => {
      if (explorerSortKey === "overall") return a.overallRank - b.overallRank;
      const ra = a.positions[explorerPos]?.[explorerSortKey]?.rank ?? 99;
      const rb = b.positions[explorerPos]?.[explorerSortKey]?.rank ?? 99;
      return ra - rb;
    });
    return list;
  }, [payload, explorerPos, explorerSortKey]);

  if (loadError) {
    return (
      <section className="panel">
        <p style={{ color: "#b91c1c", fontSize: "13px" }}>
          Could not load Player Props data ({loadError}).
        </p>
      </section>
    );
  }

  if (!payload) {
    return (
      <section className="panel">
        <div className="pp-loading-box">Loading live NHL player props, hit rates & Defense vs Position...</div>
      </section>
    );
  }

  const sliderLeftPct = ((defRankMin - 1) / 31) * 100;
  const sliderRightPct = ((defRankMax - 1) / 31) * 100;

  return (
    <div className="pp-root">
      {/* Top Sub-Header: Mode Switcher + Date Pills */}
      <div className="pp-topbar">
        <div className="pp-subview-pills">
          <button
            type="button"
            className={`pp-subview-btn ${subView === "props" ? "active" : ""}`}
            onClick={() => setSubView("props")}
          >
            Player Props & Hit Rates
            <span className="pp-count-badge">{payload.totalProps.toLocaleString()}</span>
          </button>
          <button
            type="button"
            className={`pp-subview-btn ${subView === "defense" ? "active" : ""}`}
            onClick={() => setSubView("defense")}
          >
            Defense vs Position (32 Teams)
          </button>
        </div>

        <div className="pp-topbar-right">
          {subView === "props" && (
            <div className="pp-date-pills">
              {payload.dates.map((d, idx) => (
                <button
                  key={d}
                  type="button"
                  className={`pp-date-btn ${selectedDate === d ? "active" : ""}`}
                  onClick={() => {
                    setSelectedDate(d);
                    setSelectedGameId("all");
                    setVisibleCount(60);
                  }}
                >
                  {formatDateTab(d, idx)}
                </button>
              ))}
              <button
                type="button"
                className={`pp-date-btn ${selectedDate === "all" ? "active" : ""}`}
                onClick={() => {
                  setSelectedDate("all");
                  setSelectedGameId("all");
                  setVisibleCount(60);
                }}
              >
                All 3 Days
              </button>
            </div>
          )}
          <button
            id="btn-props-parlay-builder"
            type="button"
            className={`parlay-launch-btn ${parlayMode ? "active" : ""}`}
            onClick={onToggleParlayMode}
          >
            {parlayMode ? "Building Parlay" : "Parlay Builder"}
            {parlayCount > 0 && <span className="parlay-btn-badge">{parlayCount}</span>}
          </button>
          <button
            type="button"
            className="my-plays-launch-btn"
            onClick={onOpenMyPlays}
          >
            My Plays <span className="plays-count-badge">{trackedCount}</span>
          </button>
        </div>
      </div>

      {subView === "props" ? (
        <>
          {/* Filter Bar Panel */}
          <section className="panel pp-filter-panel">
            {/* Row 1: Search Bar + Games + Over/Under + Position + Odds Range */}
            <div className="pp-filter-row-1">
              <div className="pp-search-wrap">
                <span className="pp-search-icon" aria-hidden="true">⌕</span>
                <input
                  type="text"
                  className="pp-search-input"
                  placeholder="Search players, teams, matchups..."
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setVisibleCount(60);
                  }}
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="pp-search-clear"
                    onClick={() => setSearchQuery("")}
                    aria-label="Clear search"
                  >
                    ✕
                  </button>
                )}
              </div>

              <select
                className="pp-select"
                value={selectedGameId}
                onChange={(e) => {
                  setSelectedGameId(e.target.value);
                  setVisibleCount(60);
                }}
                aria-label="Filter by game"
              >
                <option value="all">All Games ({gamesForDate.length})</option>
                {gamesForDate.map((g) => (
                  <option key={g.gameId} value={String(g.gameId)}>
                    {g.matchup} ({formatBarDate(g.date)})
                  </option>
                ))}
              </select>

              <div className="pp-ou-toggle" role="group" aria-label="Over or Under">
                <button
                  type="button"
                  className={sideDir === "over" ? "active" : ""}
                  onClick={() => setSideDir("over")}
                >
                  Over
                </button>
                <button
                  type="button"
                  className={sideDir === "under" ? "active" : ""}
                  onClick={() => setSideDir("under")}
                >
                  Under
                </button>
              </div>

              <select
                className="pp-select pp-select-pos"
                value={positionFilter}
                onChange={(e) => setPositionFilter(e.target.value)}
                aria-label="Filter by position"
              >
                <option value="ALL">All Pos</option>
                <option value="C">C</option>
                <option value="LW">LW</option>
                <option value="RW">RW</option>
                <option value="D">D</option>
                <option value="G">G</option>
              </select>

              <div className="pp-odds-range-box">
                <span className="pp-mini-lbl">Odds</span>
                <input
                  type="text"
                  inputMode="numeric"
                  className="pp-odds-input"
                  value={oddsMinStr}
                  onChange={(e) => setOddsMinStr(e.target.value)}
                  placeholder="-350"
                  aria-label="Min American odds"
                />
                <span className="pp-mini-sep">to</span>
                <input
                  type="text"
                  inputMode="numeric"
                  className="pp-odds-input"
                  value={oddsMaxStr}
                  onChange={(e) => setOddsMaxStr(e.target.value)}
                  placeholder="+500"
                  aria-label="Max American odds"
                />
                {(oddsMinStr !== "" || oddsMaxStr !== "") && (
                  <button
                    type="button"
                    className="pp-odds-any-btn"
                    onClick={() => {
                      setOddsMinStr("");
                      setOddsMaxStr("");
                    }}
                    title="Clear odds bounds"
                  >
                    Any
                  </button>
                )}
              </div>

              <label className="pp-dk-check" title="Show only props with live DraftKings lines">
                <input
                  type="checkbox"
                  checked={effectiveDkOnly}
                  disabled={!dateHasDkOdds || selectedHasOnlyNonDkMarkets}
                  onChange={(e) => setDkOnly(e.target.checked)}
                />
                <span>DK Odds Only</span>
              </label>
            </div>

            {/* Row 2: Prop Market Multi-Select Pills (NO Power Play Points!) */}
            <div className="pp-filter-row-2">
              <span className="pp-row-lbl">PROPS</span>
              <div className="pp-mkt-pills-wrap">
                <button
                  type="button"
                  className={`pp-mkt-pill ${selectedMarkets.length === 0 ? "active" : ""}`}
                  onClick={() => {
                    setSelectedMarkets([]);
                    setDkOnly(false);
                    setVisibleCount(60);
                  }}
                >
                  All Markets
                </button>
                {ALL_MARKET_PILLS.map((m) => {
                  const active = selectedMarkets.includes(m.key);
                  return (
                    <button
                      key={m.key}
                      type="button"
                      className={`pp-mkt-pill ${active ? "active" : ""}`}
                      onClick={() => toggleMarket(m.key)}
                    >
                      {m.short}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Row 3: Opponent Defense Rank Dual Sliding Bar (#1 Elite .. #32 Weak) */}
            <div className="pp-filter-row-3">
              <div className="pp-slider-label-grp">
                <span className="pp-row-lbl">OPP DEF RANK</span>
                <span className="pp-slider-readout">
                  #{defRankMin} – #{defRankMax}
                </span>
                <span className="pp-slider-hint">(Higher # = weaker defense)</span>
              </div>

              <div className="pp-dual-slider-wrap">
                <div className="pp-dual-track-bg" />
                <div
                  className="pp-dual-track-fill"
                  style={{
                    left: `${sliderLeftPct}%`,
                    width: `${Math.max(0, sliderRightPct - sliderLeftPct)}%`,
                  }}
                />
                <input
                  type="range"
                  min={1}
                  max={32}
                  step={1}
                  value={defRankMin}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setDefRankMin(Math.min(v, defRankMax));
                  }}
                  className="pp-range-input pp-range-min"
                  aria-label="Minimum opponent defense rank"
                />
                <input
                  type="range"
                  min={1}
                  max={32}
                  step={1}
                  value={defRankMax}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setDefRankMax(Math.max(v, defRankMin));
                  }}
                  className="pp-range-input pp-range-max"
                  aria-label="Maximum opponent defense rank"
                />
                <div className="pp-slider-ticks">
                  <span>#1 Elite</span>
                  <span>#11 Mid</span>
                  <span>#21 Weak</span>
                  <span>#32</span>
                </div>
              </div>

              <div className="pp-def-presets">
                <button
                  type="button"
                  className={defRankMin === 1 && defRankMax === 32 ? "active" : ""}
                  onClick={() => {
                    setDefRankMin(1);
                    setDefRankMax(32);
                  }}
                >
                  All
                </button>
                <button
                  type="button"
                  className={defRankMin === 21 && defRankMax === 32 ? "active tone-weak" : "tone-weak"}
                  onClick={() => {
                    setDefRankMin(21);
                    setDefRankMax(32);
                  }}
                >
                  Weak #21–32
                </button>
                <button
                  type="button"
                  className={defRankMin === 11 && defRankMax === 32 ? "active tone-mid" : "tone-mid"}
                  onClick={() => {
                    setDefRankMin(11);
                    setDefRankMax(32);
                  }}
                >
                  Mid+ #11–32
                </button>
                <button
                  type="button"
                  className={defRankMin === 1 && defRankMax === 10 ? "active tone-elite" : "tone-elite"}
                  onClick={() => {
                    setDefRankMin(1);
                    setDefRankMax(10);
                  }}
                >
                  Elite #1–10
                </button>
              </div>
            </div>

            <SavedFilterBar
              scope="nhl_props"
              cloudSignedIn={cloudSignedIn}
              currentConfig={{
                selectedMarkets,
                sideDir,
                positionFilter,
                defRankMin,
                defRankMax,
                oddsMinStr,
                oddsMaxStr,
                dkOnly,
                sortCol,
              }}
              onApplyConfig={applyPropsFilterConfig}
              onResetDefaults={() => {
                setSelectedMarkets(["sog", "points"]);
                setSideDir("over");
                setPositionFilter("ALL");
                setDefRankMin(1);
                setDefRankMax(32);
                setOddsMinStr("-350");
                setOddsMaxStr("+500");
                setDkOnly(true);
                setSortCol("l10");
              }}
            />
          </section>

          {/* Status Count Strip */}
          <div className="pp-results-meta">
            <span>
              Showing <strong>{Math.min(visibleCount, filteredProps.length)}</strong> of{" "}
              <strong>{filteredProps.length.toLocaleString()}</strong> props
              {selectedDate !== "all" && !dateHasDkOdds && (
                <span className="pp-nodk-note">
                  {" "}
                  · Live DraftKings player lines typically post morning of game day (showing Model Fair odds + hit rates)
                </span>
              )}
            </span>
            <span className="pp-click-hint">Click any player row for Game-by-Game Chart, Alt Lines &amp; Defense vs Pos</span>
          </div>

          {/* Main Player Props Table (Screenshot 1) */}
          <section className="panel pp-table-panel">
            <div className="table-wrap">
              <table className="pp-table">
                <thead>
                  <tr>
                    <th className="pp-col-add" aria-label="Track Play" />
                    <th className="pp-col-player">
                      <button type="button" className="pp-sort-btn" onClick={() => handleSort("player")}>
                        PLAYER {sortCol === "player" ? (sortAsc ? "↑" : "↓") : "↕"}
                      </button>
                    </th>
                    <th className="pp-col-def">
                      <button type="button" className="pp-sort-btn" onClick={() => handleSort("defRank")}>
                        DEF {sortCol === "defRank" ? (sortAsc ? "↑" : "↓") : "↕"}
                      </button>
                    </th>
                    <th className="pp-col-chance">
                      <button type="button" className="pp-sort-btn" onClick={() => handleSort("chance")}>
                        CHANCE% {sortCol === "chance" ? (sortAsc ? "↑" : "↓") : "↕"}
                      </button>
                    </th>
                    <th className="pp-col-odds">
                      <button type="button" className="pp-sort-btn" onClick={() => handleSort("odds")}>
                        ODDS {sortCol === "odds" ? (sortAsc ? "↑" : "↓") : "↕"}
                      </button>
                    </th>
                    {(["l5", "l10", "l20", "h2h", "szn"] as const).map((col) => (
                      <th key={col} className="pp-col-heat">
                        <button type="button" className="pp-sort-btn" onClick={() => handleSort(col)}>
                          {col.toUpperCase()} {sortCol === col ? (sortAsc ? "↑" : "↓") : "↕"}
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filteredProps.length === 0 ? (
                    <tr>
                      <td colSpan={10} className="pp-empty-row">
                        No props match your current filters. Try widening the Opp Def Rank slider, Odds range, or unchecking DK Odds Only.
                      </td>
                    </tr>
                  ) : (
                    filteredProps.slice(0, visibleCount).map((row) => {
                      const chance = sideDir === "over" ? row.overChance : row.underChance;
                      const bookOdds = sideDir === "over" ? row.overOdds : row.underOdds;
                      const fairOdds = sideDir === "over" ? row.fairOverOdds : row.fairUnderOdds;
                      const edge = sideDir === "over" ? row.overEdge : row.underEdge;
                      const l5 = flipBucketForSide(row.l5, sideDir);
                      const l10 = flipBucketForSide(row.l10, sideDir);
                      const l20 = flipBucketForSide(row.l20, sideDir);
                      const h2h = flipBucketForSide(row.h2h, sideDir);
                      const szn = flipBucketForSide(row.szn, sideDir);

                      const trackId = `prop-${row.gameId}-${row.playerId}-${row.market}-${row.line}-${sideDir}`;
                      const tracked = isTracked(trackId);

                      const openDeepDive = () =>
                        setActiveModal({
                          playerKey: row.playerKey,
                          market: row.market,
                          line: row.line,
                        });

                      return (
                        <tr key={row.id} className="pp-row">
                          <td className="pp-col-add">
                            <button
                              type="button"
                              className={`pp-plus-btn ${tracked ? "tracked" : ""}`}
                              title={tracked ? "Remove from My Plays" : "Add to My Plays"}
                              onClick={() =>
                                onToggleTrack({
                                  id: trackId,
                                  gameId: row.gameId,
                                  date: row.date,
                                  matchup: row.matchup,
                                  market: "Player Prop",
                                  sideLabel: `${row.name} ${sideDir === "over" ? "O" : "U"} ${row.line} ${row.marketShort}`,
                                  odds: bookOdds,
                                  modelProb: chance,
                                  units: 1.0,
                                })
                              }
                            >
                              {tracked ? "✓" : "+"}
                            </button>
                          </td>

                          <td className="pp-col-player" onClick={openDeepDive}>
                            <div className="pp-player-cell">
                              <PlayerHeadshot
                                src={row.headshot}
                                name={row.name}
                                team={row.team}
                                size={38}
                              />
                              <div className="pp-player-meta">
                                <div className="pp-player-line1">
                                  <span className="pp-player-name">{row.name}</span>
                                  <span className="pp-pos-mini">{row.position}</span>
                                  <span className="pp-matchup-mini">({row.matchup})</span>
                                </div>
                                <div className="pp-player-line2">
                                  <span className="pp-prop-dir">
                                    {sideDir === "over" ? "Over" : "Under"} {row.line}
                                  </span>{" "}
                                  <span className="pp-prop-mkt">{row.marketLabel}</span>
                                </div>
                              </div>
                            </div>
                          </td>

                          <td className="pp-col-def" onClick={openDeepDive}>
                            <span className={`pp-def-pill tone-${defRankTone(row.oppDefRank)}`}>
                              <img
                                src={teamLogoUrl(row.opponent)}
                                alt={row.opponent}
                                className="pp-def-logo"
                                loading="lazy"
                              />
                              <span>Def #{row.oppDefRank}</span>
                            </span>
                          </td>

                          <td className="pp-col-chance" onClick={openDeepDive}>
                            <div className="pp-chance-wrap">
                              <span className={`pp-chance-pill tone-${chanceTone(chance)}`}>
                                {chance.toFixed(1)}%
                              </span>
                              {edge !== null && edge >= 2.0 && (
                                <span className="pp-edge-mini">+{edge.toFixed(1)}% edge</span>
                              )}
                            </div>
                          </td>

                          <td className="pp-col-odds" onClick={openDeepDive}>
                            {bookOdds !== null ? (
                              <div className="pp-odds-cell">
                                <span className="pp-dk-mini">DK</span>
                                <span className="pp-odds-num">{formatAmerican(bookOdds)}</span>
                              </div>
                            ) : (
                              <div className="pp-odds-cell fair">
                                <span className="pp-fair-tag">Fair</span>
                                <span className="pp-odds-num">{formatAmerican(fairOdds)}</span>
                              </div>
                            )}
                          </td>

                          {[l5, l10, l20, h2h, szn].map((bk, bIdx) => {
                            const tone = hitHeatTone(bk.pct, bk.total);
                            return (
                              <td
                                key={bIdx}
                                className={`pp-heat-td tone-${tone}`}
                                onClick={openDeepDive}
                              >
                                <div className="pp-heat-pct">
                                  {bk.pct !== null ? `${Math.round(bk.pct)}%` : "—"}
                                </div>
                                <div className="pp-heat-cnt">
                                  {bk.total > 0 ? `${bk.hit}/${bk.total}` : "—"}
                                </div>
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {filteredProps.length > visibleCount && (
              <div className="pp-load-more-row">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setVisibleCount((c) => c + 60)}
                >
                  Show More ({filteredProps.length - visibleCount} remaining)
                </button>
              </div>
            )}
          </section>
        </>
      ) : (
        /* Standalone 32-Team Defense vs Position Explorer (Screenshot 2) */
        <div className="dvp-explorer-grid">
          <section className="panel dvp-table-panel">
            <div className="dvp-explorer-hdr">
              <div>
                <h2 className="panel-title">NHL Defense vs Position Rankings (2026–27)</h2>
                <p className="panel-sub">
                  Avg allowed per game · Rank #1 = Elite Defense (fewest allowed), #32 = Weak Defense (most allowed)
                </p>
              </div>
              <div className="dvp-pos-tabs compact">
                {(["All", "C", "LW", "RW", "D", "G"] as DefPosTab[]).map((p) => (
                  <button
                    key={p}
                    type="button"
                    className={`dvp-pos-btn ${explorerPos === p ? "active" : ""}`}
                    onClick={() => {
                      setExplorerPos(p);
                      setExplorerSortKey("overall");
                    }}
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>

            <div className="table-wrap">
              <table className="dvp-matrix-table">
                <thead>
                  <tr>
                    <th>Team</th>
                    <th>
                      <button
                        type="button"
                        className="pp-sort-btn"
                        onClick={() => setExplorerSortKey("overall")}
                      >
                        OVR DEF
                      </button>
                    </th>
                    {explorerPos === "G" ? (
                      <>
                        <th>
                          <button type="button" className="pp-sort-btn" onClick={() => setExplorerSortKey("saves")}>
                            Saves
                          </button>
                        </th>
                        <th>
                          <button type="button" className="pp-sort-btn" onClick={() => setExplorerSortKey("shots")}>
                            Shots Faced
                          </button>
                        </th>
                        <th>
                          <button type="button" className="pp-sort-btn" onClick={() => setExplorerSortKey("goals")}>
                            GA
                          </button>
                        </th>
                      </>
                    ) : (
                      <>
                        {(
                          [
                            ["goals", "Goals"],
                            ["assists", "Assists"],
                            ["points", "Points"],
                            ["shots", "SOG"],
                            ["hits", "Hits"],
                            ["blockedShots", "Blocks"],
                          ] as const
                        ).map(([k, lbl]) => (
                          <th key={k}>
                            <button
                              type="button"
                              className="pp-sort-btn"
                              onClick={() => setExplorerSortKey(k)}
                            >
                              {lbl}
                            </button>
                          </th>
                        ))}
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {sortedDefTeams.map((td) => {
                    const pBlk = td.positions[explorerPos] || td.positions.All || {};
                    const cols =
                      explorerPos === "G"
                        ? ["saves", "shots", "goals"]
                        : ["goals", "assists", "points", "shots", "hits", "blockedShots"];
                    const isSel = explorerTeam === td.team;
                    return (
                      <tr
                        key={td.team}
                        className={`dvp-matrix-row ${isSel ? "selected" : ""}`}
                        onClick={() => setExplorerTeam(td.team)}
                      >
                        <td>
                          <div className="dvp-team-cell">
                            <img src={teamLogoUrl(td.team)} alt={td.team} className="dvp-mini-logo" />
                            <strong>{td.team}</strong>
                          </div>
                        </td>
                        <td>
                          <span className={`dvp-rank-box tone-${defRankTone(td.overallRank)}`}>
                            #{td.overallRank}
                          </span>
                        </td>
                        {cols.map((k) => {
                          const s = pBlk[k];
                          if (!s) return <td key={k}>—</td>;
                          return (
                            <td key={k}>
                              <div className="dvp-cell-pair">
                                <span className="dvp-cell-avg">{s.avg.toFixed(1)}</span>
                                <span className={`dvp-rank-mini tone-${defRankTone(s.rank)}`}>
                                  #{s.rank}
                                </span>
                              </div>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <aside className="dvp-side-card-wrap">
            {explorerTeam && payload.defenseVsPos[explorerTeam] && (
              <DefenseVsPosCard
                key={`${explorerTeam}-${explorerPos}`}
                teamDef={payload.defenseVsPos[explorerTeam]}
                defaultPos={explorerPos}
              />
            )}
          </aside>
        </div>
      )}

      {/* Player Prop Deep-Dive Modal */}
      {activeModal && payload.players[activeModal.playerKey] && (
        <PlayerDeepDiveModal
          player={payload.players[activeModal.playerKey]}
          initialMarket={activeModal.market}
          initialLine={activeModal.line}
          initialSide={sideDir}
          payload={payload}
          onClose={() => setActiveModal(null)}
          isTracked={isTracked}
          onToggleTrack={onToggleTrack}
          parlayMode={parlayMode}
        />
      )}
    </div>
  );
}
