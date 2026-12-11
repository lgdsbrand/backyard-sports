"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useMemo, useState } from "react";
import { BotSummaryCard, BotSummaryNeonButton } from "./BotSummaryCard";
import {
  CalibrationChart,
  CategoryAblationChart,
  ConfidenceTiersChart,
  CumulativeUnitsChart,
  SeasonLogLossChart,
  SelectionCurveChart,
} from "./Charts";
import { DailySnapshotModal } from "./PlayTrackerAndSnapshot";
import PlayerPropsTab from "./PlayerPropsTab";
import { SavedFilterBar } from "./SavedFilterBar";
import { buildNhlBotSummary } from "@/lib/botSummary";
import type { TrackedPlay } from "@/lib/canvasCards";
import { useSavedFiltersStore } from "@/lib/savedFilters";
import type {
  BacktestPayload,
  FeatureAnalysisPayload,
  GoalieSnapshot,
  HeadToHeadGame,
  PowerRankingsPayload,
  PowerRankingTeam,
  PredictedGame,
  PredictionsPayload,
  PropInjuryItem,
  SnapshotPayload,
  SuggestedPlayRules,
  TeamLast10Game,
} from "@/lib/types";

export type NhlTabId = "predictions" | "props" | "snapshot" | "backtest" | "features" | "rankings";
type DetailsSubTab = "h2h" | "away10" | "home10" | "btts_splits";
type RankSortKey =
  | "rank"
  | "elo"
  | "points"
  | "xgPct5v5"
  | "corsiPct5v5"
  | "hdXgPct"
  | "goalieGsax";

interface Props {
  predictions: PredictionsPayload;
  snapshot: SnapshotPayload;
  backtest: BacktestPayload;
  featureAnalysis: FeatureAnalysisPayload;
  powerRankings: PowerRankingsPayload;
  injuriesByGameId?: Record<number, { away: PropInjuryItem[]; home: PropInjuryItem[] }>;
  initialTab?: NhlTabId;
  unitSize: number | null;
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  trackedCount: number;
  onOpenMyPlays: () => void;
  parlayMode: boolean;
  parlayCount: number;
  onToggleParlayMode: () => void;
  cloudSignedIn?: boolean;
}

interface ComputedSuggestedPlay {
  id: string;
  gameId: number;
  date: string;
  matchup: string;
  market: "Moneyline" | "Over/Under";
  playLabel: string;
  odds: number;
  modelProb: number;
  vegasProb: number | null;
  edge: number;
  confidenceScore: number;
  grade: string;
  units: number;
  isCompleted: boolean;
  result?: "HIT" | "MISS" | "PUSH";
  actualUnits?: number;
}

function formatDateShort(dateStr: string): string {
  const parts = dateStr.split("-").map(Number);
  if (parts.length !== 3) return dateStr;
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  return dt.toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

function formatTableDate(dateStr: string): string {
  const parts = dateStr.split("-").map(Number);
  if (parts.length !== 3) return dateStr;
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const mon = dt.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
  const day = String(parts[2]).padStart(2, "0");
  const yr = String(parts[0]).slice(-2);
  return `${mon} ${day}, '${yr}`;
}

function formatGameTime(utcStr: string): string {
  if (!utcStr) return "Final";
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

function formatAmerican(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function calcToWin(stake: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  if (o > 0) return stake * (o / 100);
  return stake * (100 / Math.abs(o));
}

function formatMoney(v: number, signed = false): string {
  const abs = Math.abs(v).toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  });
  if (!signed) return `$${abs}`;
  return v >= 0 ? `+$${abs}` : `-$${abs}`;
}

function formatUnits(v: number): string {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}u`;
}

function formatGsax(v: number): string {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
}

function formatSvPct(v: number): string {
  return v.toFixed(3).replace(/^0/, "");
}

function svPctClass(v: number): string {
  if (v >= 0.901) return "sv-good";
  if (v < 0.895) return "sv-bad";
  return "sv-neutral";
}

function gradeClass(grade: string): string {
  if (grade.startsWith("A")) return "grade-pill grade-a";
  if (grade.startsWith("B")) return "grade-pill grade-b";
  return "grade-pill grade-c";
}

function edgeClass(edge: number | null | undefined): string {
  if (edge === null || edge === undefined) return "edge-badge edge-flat";
  if (edge >= 1.5) return "edge-badge edge-pos";
  if (edge <= -1.5) return "edge-badge edge-neg";
  return "edge-badge edge-flat";
}

function cleanCategoryLabel(cat: string): string {
  return cat.replace(/\s*\(2-Yr\)/gi, "");
}

function cleanFeatureLabel(label: string): string {
  return label
    .replace(/\s*\(2-Yr Blended\)/gi, "")
    .replace(/\s*\(2-Yr\)/gi, "");
}

function GoalieAvatar({ src, name }: { src: string; name: string }) {
  const [failed, setFailed] = useState(false);
  const initials = name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  if (!src || failed) {
    return (
      <div
        className="goalie-avatar"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: "11px",
          fontWeight: 700,
          color: "#334155",
        }}
      >
        {initials || "G"}
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={name}
      className="goalie-avatar"
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

function GoalieSideBlock({
  goalie,
  side,
}: {
  goalie: GoalieSnapshot;
  side: "away" | "home";
}) {
  return (
    <div className={`goalie-side ${side}`}>
      <GoalieAvatar src={goalie.headshot} name={goalie.name} />
      <div className="goalie-info">
        <div className="goalie-name-row">
          <span className="goalie-name" title={`${goalie.name} — ${goalie.projectionNote}`}>
            {goalie.name}
          </span>
          {goalie.isBackup && (
            <span className="bkp-badge" title={goalie.projectionNote}>
              BKP
            </span>
          )}
        </div>
        <div className="goalie-stats-line">
          <span className={svPctClass(goalie.savePct2Yr)}>
            {formatSvPct(goalie.savePct2Yr)} SV%
          </span>
          {" · "}
          <span className={goalie.gsax602Yr >= 0 ? "gsax-pos" : "gsax-neg"}>
            {formatGsax(goalie.gsax602Yr)}
          </span>
          <span style={{ color: "#64748b" }}> GSAx/60</span>
        </div>
      </div>
    </div>
  );
}

function Screenshot2BoxTable({
  rows,
}: {
  rows: Array<HeadToHeadGame | TeamLast10Game>;
}) {
  if (!rows.length) {
    return <p style={{ fontSize: "12px", color: "#64748b", textAlign: "center" }}>No recent games available.</p>;
  }
  return (
    <div className="table-wrap">
      <table className="s2-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Home</th>
            <th>Result</th>
            <th>ML</th>
            <th>O/U</th>
            <th>HSOG</th>
            <th>ASOG</th>
            <th>HPP</th>
            <th>APP</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const winScore = Math.max(r.homeGoals, r.awayGoals);
            const loseScore = Math.min(r.homeGoals, r.awayGoals);
            return (
              <tr key={`${r.gameId}-${r.date}`}>
                <td style={{ fontFamily: "var(--font-sans)", color: "#334155" }}>
                  {formatTableDate(r.date)}
                </td>
                <td style={{ fontWeight: 600 }}>{r.homeTeam}</td>
                <td>
                  <span className="s2-result-cell">
                    <img src={r.winnerLogo} alt={r.winner} loading="lazy" />
                    <span className="s2-score-link">
                      {winScore} - {loseScore}
                    </span>
                  </span>
                </td>
                <td>{r.mlDisplay}</td>
                <td>{r.ouDisplay}</td>
                <td>{r.hsog}</td>
                <td>{r.asog}</td>
                <td>{r.hpp}</td>
                <td>{r.app}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function GameCard({
  game,
  injuries,
  unitSize,
  trackedIds,
  onTogglePlay,
}: {
  game: PredictedGame;
  injuries?: { away: PropInjuryItem[]; home: PropInjuryItem[] };
  unitSize: number | null;
  trackedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
}) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [detailsTab, setDetailsTab] = useState<DetailsSubTab>("h2h");
  const [botOpen, setBotOpen] = useState(false);
  const botSummary = useMemo(() => buildNhlBotSummary(game, injuries), [game, injuries]);

  const homeFav = game.homeWinProb >= 50;
  const pickOdds = game.vegas
    ? homeFav
      ? game.vegas.homeML
      : game.vegas.awayML
    : null;
  const stakeDollars = unitSize !== null ? game.recommendedUnits * unitSize : null;
  const toWinDollars = stakeDollars !== null ? calcToWin(stakeDollars, pickOdds) : null;

  const ouPickOdds = game.vegas
    ? game.totals.pick === "OVER"
      ? game.vegas.overOdds
      : game.vegas.underOdds
    : -110;

  const h2hSum = game.details.h2hSummary;
  const h2hLeaderLogo =
    h2hSum.homeWins >= h2hSum.awayWins ? game.homeLogo : game.awayLogo;
  const h2hLeaderWins = Math.max(h2hSum.homeWins, h2hSum.awayWins);
  const h2hTrailerWins = Math.min(h2hSum.homeWins, h2hSum.awayWins);

  const awayL10Wins = game.details.awayLast10.filter((x) => x.won).length;
  const awayL10Losses = game.details.awayLast10.length - awayL10Wins;
  const homeL10Wins = game.details.homeLast10.filter((x) => x.won).length;
  const homeL10Losses = game.details.homeLast10.length - homeL10Wins;

  return (
    <article className="game-card">
      <div className="game-card-top">
        <div className="game-meta-left">
          <span className="mono" style={{ fontWeight: 600, color: "#0b192c" }}>
            {formatDateShort(game.date)} · {game.isCompleted ? "FINAL" : formatGameTime(game.startTimeUTC)}
          </span>
          {!game.isCompleted && game.venue && <span>· {game.venue}</span>}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <span className={gradeClass(game.confidenceGrade)} title="Confidence Rating (0-100)">
            {game.confidenceScore}/100 · {game.confidenceGrade}
          </span>
        </div>
      </div>

      <div className="game-card-body">
        {/* Completed Yesterday Outcome Banner */}
        {game.isCompleted && game.outcome && (
          <div className="outcome-banner">
            <span>
              FINAL: <strong>{game.awayTeam} {game.outcome.awayGoals}</strong> –{" "}
              <strong>{game.homeTeam} {game.outcome.homeGoals}</strong> (Tot {game.outcome.totalGoals})
            </span>
            <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
              <span className={game.outcome.mlResult === "HIT" ? "hit-badge" : "miss-badge"}>
                ML {game.outcome.mlResult} ({formatUnits(game.outcome.mlUnits)})
              </span>
              <span
                className={
                  game.outcome.ouResult === "HIT"
                    ? "hit-badge"
                    : game.outcome.ouResult === "MISS"
                      ? "miss-badge"
                      : "cat-badge"
                }
              >
                O/U {game.outcome.ouResult} ({formatUnits(game.outcome.ouUnits)})
              </span>
            </div>
          </div>
        )}

        {/* Screenshot 1 Style Matchup Row: Away | Big Bold @ + Centered OVR/A-H/L10 | Home */}
        <div className="matchup-row-centered">
          <div className="team-col">
            <img src={game.awayLogo} alt={game.awayTeam} className="team-logo-lg" loading="lazy" />
            <div className="team-col-name">
              <span>{game.awayTeamName}</span>
              {!homeFav && <span className="pick-tag">PICK</span>}
              {game.context.awayB2B && <span className="b2b-tag">B2B</span>}
            </div>
            <div className="team-col-meta">
              Elo {game.context.awayElo.toFixed(0)} · xG {game.context.awayXgPct.toFixed(1)}%
            </div>
          </div>

          <div className="center-records-col">
            <span className="at-symbol-lg">@</span>
            <div className="center-records-table">
              <div className="center-rec-row">
                <span className="center-rec-val-left">{game.awayRecord || "—"}</span>
                <span className="center-rec-lbl">OVR</span>
                <span className="center-rec-val-right">{game.homeRecord || "—"}</span>
              </div>
              <div className="center-rec-row">
                <span className="center-rec-val-left">{game.awaySplitRecord || "—"}</span>
                <span className="center-rec-lbl">A/H</span>
                <span className="center-rec-val-right">{game.homeSplitRecord || "—"}</span>
              </div>
              <div className="center-rec-row">
                <span className="center-rec-val-left">{game.awayL10 || "—"}</span>
                <span className="center-rec-lbl">L10</span>
                <span className="center-rec-val-right">{game.homeL10 || "—"}</span>
              </div>
            </div>
          </div>

          <div className="team-col">
            <img src={game.homeLogo} alt={game.homeTeam} className="team-logo-lg" loading="lazy" />
            <div className="team-col-name">
              {game.context.homeB2B && <span className="b2b-tag">B2B</span>}
              {homeFav && <span className="pick-tag">PICK</span>}
              <span>{game.homeTeamName}</span>
            </div>
            <div className="team-col-meta">
              Elo {game.context.homeElo.toFixed(0)} · xG {game.context.homeXgPct.toFixed(1)}%
            </div>
          </div>
        </div>

        {/* Probability Split Bar */}
        <div className="prob-block">
          <div className="prob-numbers">
            <div>
              <span className={`prob-pct ${!homeFav ? "fav" : "dog"}`}>
                {game.awayWinProb.toFixed(1)}%
              </span>
              <span className="odds-chip">Fair {game.awayFairOdds}</span>
            </div>
            <div>
              <span className="odds-chip">Fair {game.homeFairOdds}</span>
              <span className={`prob-pct ${homeFav ? "fav" : "dog"}`} style={{ marginLeft: 6 }}>
                {game.homeWinProb.toFixed(1)}%
              </span>
            </div>
          </div>
          <div className="prob-bar-track">
            <div
              className={`prob-bar-away ${!homeFav ? "fav" : ""}`}
              style={{ width: `${game.awayWinProb}%` }}
            />
            <div
              className={`prob-bar-home ${homeFav ? "fav" : ""}`}
              style={{ width: `${game.homeWinProb}%` }}
            />
          </div>
          <div className="submodel-row">
            <span>
              Sub-models (Home%): Sel-LR {game.subModels.logregSelected.toFixed(1)}% · All-56{" "}
              {game.subModels.logregAll56.toFixed(1)}% · LGBM {game.subModels.lgbm.toFixed(1)}%
            </span>
          </div>
        </div>

        {/* Vegas DraftKings vs Model Comparison Grid */}
        <div className="odds-compare-grid">
          <div className="odds-col">
            <span className="odds-col-lbl">
              {game.vegas ? `${game.vegas.provider} ML` : "Vegas ML"}
            </span>
            <span className="odds-col-val">
              {game.vegas
                ? `${game.awayTeam} ${formatAmerican(game.vegas.awayML)} / ${game.homeTeam} ${formatAmerican(game.vegas.homeML)}`
                : "Line Not Posted Yet"}
            </span>
            <span className="odds-col-sub">
              {game.mlEdge !== null && game.vegas ? (
                <>
                  Pick Edge:{" "}
                  <span className={edgeClass(game.mlEdge)}>
                    {game.mlEdge >= 0 ? "+" : ""}
                    {game.mlEdge.toFixed(1)}%
                  </span>
                </>
              ) : (
                `Model Pick: ${game.predictedWinner} (${game.confidence.toFixed(1)}%)`
              )}
            </span>
          </div>

          <div className="odds-col">
            <span className="odds-col-lbl">Over / Under ({game.totals.line})</span>
            <span className="odds-col-val">
              {game.totals.pick} {game.totals.line}{" "}
              <span style={{ color: "#475569", fontWeight: 500 }}>
                ({formatAmerican(ouPickOdds)})
              </span>
            </span>
            <span className="odds-col-sub">
              Proj <strong>{game.totals.projectedTotal.toFixed(2)}</strong> ·{" "}
              {game.totals.edge !== null ? (
                <span className={edgeClass(game.totals.edge)}>
                  {game.totals.edge >= 0 ? "+" : ""}
                  {game.totals.edge.toFixed(1)}%
                </span>
              ) : (
                `${(game.totals.pick === "OVER" ? game.totals.overProb : game.totals.underProb).toFixed(1)}%`
              )}
            </span>
          </div>

          <div className="odds-col">
            <span className="odds-col-lbl">Model Stake Sizing</span>
            <span className="odds-col-val">
              {game.predictedWinner} · {game.recommendedUnits.toFixed(1)}u
              {stakeDollars !== null ? ` (${formatMoney(stakeDollars)})` : ""}
            </span>
            <span className="odds-col-sub">
              {toWinDollars !== null && pickOdds !== null
                ? `To Win ${formatMoney(toWinDollars)} @ ${formatAmerican(pickOdds)}`
                : `Enter Unit $ above · PL ${game.vegas?.homeSpread ?? -1.5}`}
            </span>
          </div>
        </div>

        {/* Interactive + Quick-Add Play Buttons (ML, Spread, O/U) */}
        {(() => {
          const homeSpreadVal = game.vegas?.homeSpread ?? -1.5;
          const awaySpreadVal = game.vegas?.awaySpread ?? -homeSpreadVal;
          const fmtSp = (v: number) => (v > 0 ? `+${v}` : `${v}`);
          const matchupStr = `${game.awayTeam} @ ${game.homeTeam}`;

          const mkBtn = (
            id: string,
            market: TrackedPlay["market"],
            sideLabel: string,
            odds: number | null,
            modelProb: number | null,
            defaultUnits: number
          ) => {
            const added = trackedIds.has(id);
            return (
              <button
                key={id}
                id={`add-play-${id}`}
                type="button"
                className={`quick-bet-btn ${added ? "added" : ""}`}
                onClick={() =>
                  onTogglePlay({
                    id,
                    gameId: game.gameId,
                    date: game.date,
                    matchup: matchupStr,
                    market,
                    sideLabel,
                    odds,
                    modelProb,
                    units: defaultUnits,
                  })
                }
                title={added ? "Remove from My Plays" : `Add ${sideLabel} to My Plays`}
              >
                <span>
                  {sideLabel} <span style={{ color: "#64748b" }}>{formatAmerican(odds)}</span>
                </span>
                <span className="plus-icon">{added ? "✓" : "+"}</span>
              </button>
            );
          };

          return (
            <div className="quick-bet-grid">
              <div className="quick-bet-col">
                <span className="odds-col-lbl">Add Moneyline</span>
                {mkBtn(
                  `ml-away-${game.gameId}`,
                  "Moneyline",
                  `${game.awayTeam} ML`,
                  game.vegas?.awayML ?? null,
                  game.awayWinProb,
                  !homeFav ? game.recommendedUnits : 1.0
                )}
                {mkBtn(
                  `ml-home-${game.gameId}`,
                  "Moneyline",
                  `${game.homeTeam} ML`,
                  game.vegas?.homeML ?? null,
                  game.homeWinProb,
                  homeFav ? game.recommendedUnits : 1.0
                )}
              </div>

              <div className="quick-bet-col">
                <span className="odds-col-lbl">Add Spread</span>
                {mkBtn(
                  `sp-away-${game.gameId}`,
                  "Spread",
                  `${game.awayTeam} ${fmtSp(awaySpreadVal)}`,
                  game.vegas?.awaySpreadOdds ?? null,
                  null,
                  1.0
                )}
                {mkBtn(
                  `sp-home-${game.gameId}`,
                  "Spread",
                  `${game.homeTeam} ${fmtSp(homeSpreadVal)}`,
                  game.vegas?.homeSpreadOdds ?? null,
                  null,
                  1.0
                )}
              </div>

              <div className="quick-bet-col">
                <span className="odds-col-lbl">Add Over / Under</span>
                {mkBtn(
                  `ou-over-${game.gameId}`,
                  "Over/Under",
                  `OVER ${game.totals.line}`,
                  game.vegas?.overOdds ?? -110,
                  game.totals.overProb,
                  game.totals.pick === "OVER" ? game.totals.recommendedUnits : 1.0
                )}
                {mkBtn(
                  `ou-under-${game.gameId}`,
                  "Over/Under",
                  `UNDER ${game.totals.line}`,
                  game.vegas?.underOdds ?? -110,
                  game.totals.underProb,
                  game.totals.pick === "UNDER" ? game.totals.recommendedUnits : 1.0
                )}
              </div>
            </div>
          );
        })()}

        {/* Starting Goalies Strip (No "2-Yr" wording, Color-Coded Save%) */}
        <div className="goalie-strip">
          <GoalieSideBlock goalie={game.awayGoalie} side="away" />
          <div className="goalie-divider">GOALIES</div>
          <GoalieSideBlock goalie={game.homeGoalie} side="home" />
        </div>

        {/* Key Model Drivers */}
        {game.keyFactors.length > 0 && (
          <div className="factors-list">
            {game.keyFactors.map((f) => {
              const isHome = f.favors === game.homeTeam;
              return (
                <span key={f.feature} className="factor-chip">
                  <span className={`factor-dot ${isHome ? "home" : "away"}`} />
                  <strong>{f.favors}</strong> {cleanFeatureLabel(f.label)}
                </span>
              );
            })}
          </div>
        )}

        {/* Expandable Bot Summary & Matchup Details Controls */}
        <div className="details-toggle-row">
          <div className="btts-inline-ctrl">
            <span className="mono" style={{ fontSize: "11px", color: "#475569" }}>
              BTTS 2+:{" "}
              <strong style={{ color: game.btts2.prob >= 65 ? "#0d8a55" : "#0b192c" }}>
                {game.btts2.prob.toFixed(1)}%
              </strong>
            </span>
            {(() => {
              const bId = `btts-${game.gameId}`;
              const bAdded = trackedIds.has(bId);
              return (
                <button
                  id={`btts-card-add-${game.gameId}`}
                  type="button"
                  className={`mini-add-btn btts-card-plus ${bAdded ? "added" : ""}`}
                  title={
                    bAdded
                      ? "Remove BTTS 2+ from My Plays / Parlay"
                      : "Add BTTS 2+ to My Plays / Parlay Builder"
                  }
                  onClick={() =>
                    onTogglePlay({
                      id: bId,
                      sport: "NHL",
                      gameId: game.gameId,
                      date: game.date,
                      matchup: `${game.awayTeam} @ ${game.homeTeam}`,
                      market: "BTTS 2+",
                      sideLabel: `${game.awayTeam}/${game.homeTeam} Both 2+ Goals`,
                      odds: -155,
                      modelProb: game.btts2.prob,
                      units: 1.0,
                    })
                  }
                >
                  {bAdded ? "✓" : "+"}
                </button>
              );
            })()}
            <span className="mono" style={{ fontSize: "11px", color: "#475569" }}>
              · H2H: {game.awayTeam} {h2hSum.awayWins}–{h2hSum.homeWins} {game.homeTeam}
            </span>
          </div>
          <div className="card-action-btns">
            <BotSummaryNeonButton
              id={`bot-summary-btn-${game.gameId}`}
              open={botOpen}
              tone={botSummary.verdictTone}
              alertCount={botSummary.alerts.length}
              onClick={() => setBotOpen((v) => !v)}
            />
            <button
              id={`details-btn-${game.gameId}`}
              type="button"
              className={`details-btn ${detailsOpen ? "open" : ""}`}
              onClick={() => setDetailsOpen(!detailsOpen)}
            >
              {detailsOpen ? "Hide Matchup Details ▲" : "View Matchup Details ▾"}
            </button>
          </div>
        </div>

        {/* On-Demand Expandable Bot Summary Drawer */}
        {botOpen && <BotSummaryCard summary={botSummary} />}

        {/* Screenshot 2 Style Expandable Matchup Details Drawer */}
        {detailsOpen && (
          <div className="s2-details-wrap">
            <div className="s2-tabs">
              <button
                type="button"
                className={`s2-tab-btn ${detailsTab === "h2h" ? "active" : ""}`}
                onClick={() => setDetailsTab("h2h")}
              >
                HEAD-TO-HEAD
              </button>
              <button
                type="button"
                className={`s2-tab-btn ${detailsTab === "away10" ? "active" : ""}`}
                onClick={() => setDetailsTab("away10")}
              >
                <img src={game.awayLogo} alt={game.awayTeam} className="s2-tab-logo" />
                {game.awayTeamName}
              </button>
              <button
                type="button"
                className={`s2-tab-btn ${detailsTab === "home10" ? "active" : ""}`}
                onClick={() => setDetailsTab("home10")}
              >
                <img src={game.homeLogo} alt={game.homeTeam} className="s2-tab-logo" />
                {game.homeTeamName}
              </button>
              <button
                type="button"
                className={`s2-tab-btn ${detailsTab === "btts_splits" ? "active" : ""}`}
                onClick={() => setDetailsTab("btts_splits")}
              >
                BTTS 2+ &amp; SPLITS
              </button>
            </div>

            {detailsTab === "h2h" && (
              <>
                <div className="s2-heading">Head-To-Head • Last {h2hSum.games}</div>
                <div className="s2-summary-boxes">
                  <div className="s2-sky-box">
                    <span className="s2-sky-lbl">Win / Loss</span>
                    <span className="s2-sky-val">
                      {h2hLeaderWins}-{h2hTrailerWins}
                      <img src={h2hLeaderLogo} alt="Leader" />
                    </span>
                  </div>
                  <div className="s2-sky-box">
                    <span className="s2-sky-lbl">Over / Under</span>
                    <span className="s2-sky-val">
                      {h2hSum.overs6}-{h2hSum.unders6}-{h2hSum.pushes6}
                      <span className="s2-trend-icon">↗</span>
                    </span>
                  </div>
                  <div className="s2-sky-box">
                    <span className="s2-sky-lbl">Both Score 2+</span>
                    <span className="s2-sky-val">
                      {h2hSum.btts2Hits}-{Math.max(0, h2hSum.games - h2hSum.btts2Hits)}
                      <span style={{ fontSize: "12px", color: "#0284c7" }}>
                        ({game.btts2.prob.toFixed(0)}%)
                      </span>
                    </span>
                  </div>
                </div>
                <Screenshot2BoxTable rows={game.details.headToHead} />
              </>
            )}

            {detailsTab === "away10" && (
              <>
                <div className="s2-heading">{game.awayTeamName} • Last 10</div>
                <div className="s2-summary-boxes">
                  <div className="s2-sky-box">
                    <span className="s2-sky-lbl">Win / Loss (L10)</span>
                    <span className="s2-sky-val">
                      {awayL10Wins}-{awayL10Losses}
                      <img src={game.awayLogo} alt={game.awayTeam} />
                    </span>
                  </div>
                  {game.details.awayBettingSplits && (
                    <>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">Over / Under (L10)</span>
                        <span className="s2-sky-val">
                          {game.details.awayBettingSplits.ouL10}
                          <span className="s2-trend-icon">↗</span>
                        </span>
                      </div>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">ATS (L10)</span>
                        <span className="s2-sky-val">
                          {game.details.awayBettingSplits.atsL10}
                        </span>
                      </div>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">Scored 2+ (L10)</span>
                        <span className="s2-sky-val">
                          {game.btts2.awayScored2L10}/{game.btts2.awayL10Games}
                        </span>
                      </div>
                    </>
                  )}
                </div>
                <Screenshot2BoxTable rows={game.details.awayLast10} />
              </>
            )}

            {detailsTab === "home10" && (
              <>
                <div className="s2-heading">{game.homeTeamName} • Last 10</div>
                <div className="s2-summary-boxes">
                  <div className="s2-sky-box">
                    <span className="s2-sky-lbl">Win / Loss (L10)</span>
                    <span className="s2-sky-val">
                      {homeL10Wins}-{homeL10Losses}
                      <img src={game.homeLogo} alt={game.homeTeam} />
                    </span>
                  </div>
                  {game.details.homeBettingSplits && (
                    <>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">Over / Under (L10)</span>
                        <span className="s2-sky-val">
                          {game.details.homeBettingSplits.ouL10}
                          <span className="s2-trend-icon">↗</span>
                        </span>
                      </div>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">ATS (L10)</span>
                        <span className="s2-sky-val">
                          {game.details.homeBettingSplits.atsL10}
                        </span>
                      </div>
                      <div className="s2-sky-box">
                        <span className="s2-sky-lbl">Scored 2+ (L10)</span>
                        <span className="s2-sky-val">
                          {game.btts2.homeScored2L10}/{game.btts2.homeL10Games}
                        </span>
                      </div>
                    </>
                  )}
                </div>
                <Screenshot2BoxTable rows={game.details.homeLast10} />
              </>
            )}

            {detailsTab === "btts_splits" && (
              <>
                {/* Dedicated Both Teams to Score 2+ Goals Breakdown */}
                <div className="btts-detail-box">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                    <strong style={{ fontSize: "13px", color: "#0b192c" }}>
                      Both Teams to Score 2+ Goals (BTTS 2+)
                    </strong>
                    <span
                      className="btts-prob-pill"
                      style={{ background: game.btts2.prob >= 65 ? "#0d8a55" : "#475569" }}
                    >
                      Model Prob: {game.btts2.prob.toFixed(1)}%
                    </span>
                  </div>
                  <div className="btts-detail-grid">
                    <div className="btts-stat-tile">
                      <div className="split-box-title">{game.awayTeam} Last {game.btts2.awayL10Games}</div>
                      <div className="split-row">
                        <span>Scored 2+ Goals</span>
                        <strong>
                          {game.btts2.awayScored2L10}/{game.btts2.awayL10Games} (
                          {Math.round((game.btts2.awayScored2L10 / Math.max(game.btts2.awayL10Games, 1)) * 100)}%)
                        </strong>
                      </div>
                      <div className="split-row">
                        <span>Allowed 2+ Goals</span>
                        <strong>
                          {game.btts2.awayAllowed2L10}/{game.btts2.awayL10Games}
                        </strong>
                      </div>
                      <div className="split-row">
                        <span>Game BTTS 2+ Hit</span>
                        <strong>
                          {game.btts2.awayBtts2L10}/{game.btts2.awayL10Games} (
                          {Math.round((game.btts2.awayBtts2L10 / Math.max(game.btts2.awayL10Games, 1)) * 100)}%)
                        </strong>
                      </div>
                    </div>

                    <div className="btts-stat-tile">
                      <div className="split-box-title">{game.homeTeam} Last {game.btts2.homeL10Games}</div>
                      <div className="split-row">
                        <span>Scored 2+ Goals</span>
                        <strong>
                          {game.btts2.homeScored2L10}/{game.btts2.homeL10Games} (
                          {Math.round((game.btts2.homeScored2L10 / Math.max(game.btts2.homeL10Games, 1)) * 100)}%)
                        </strong>
                      </div>
                      <div className="split-row">
                        <span>Allowed 2+ Goals</span>
                        <strong>
                          {game.btts2.homeAllowed2L10}/{game.btts2.homeL10Games}
                        </strong>
                      </div>
                      <div className="split-row">
                        <span>Game BTTS 2+ Hit</span>
                        <strong>
                          {game.btts2.homeBtts2L10}/{game.btts2.homeL10Games} (
                          {Math.round((game.btts2.homeBtts2L10 / Math.max(game.btts2.homeL10Games, 1)) * 100)}%)
                        </strong>
                      </div>
                    </div>

                    <div className="btts-stat-tile">
                      <div className="split-box-title">Head-to-Head BTTS 2+</div>
                      <div className="split-row">
                        <span>Last {game.btts2.h2hGames} H2H Hit</span>
                        <strong>
                          {game.btts2.h2hBtts2Hits}/{game.btts2.h2hGames} (
                          {Math.round((game.btts2.h2hBtts2Hits / Math.max(game.btts2.h2hGames, 1)) * 100)}%)
                        </strong>
                      </div>
                      <div className="split-row">
                        <span>Avg H2H Total</span>
                        <strong>{h2hSum.avgTotal.toFixed(2)} goals</strong>
                      </div>
                      <div className="split-row">
                        <span>Status</span>
                        <strong style={{ color: game.btts2.prob >= 65 ? "#0d8a55" : "#64748b" }}>
                          {game.btts2.prob >= 65 ? "65%+ Highlight" : "Below 65%"}
                        </strong>
                      </div>
                    </div>
                  </div>
                </div>

                {/* ATS & O/U Betting Splits */}
                <div className="splits-compare">
                  <div className="split-box">
                    <div className="split-box-title">{game.awayTeam} Betting Splits</div>
                    {game.details.awayBettingSplits ? (
                      <>
                        <div className="split-row">
                          <span>ATS Overall (Puck Line)</span>
                          <strong>{game.details.awayBettingSplits.atsOverall}</strong>
                        </div>
                        <div className="split-row">
                          <span>ATS Road / Last 10</span>
                          <strong>
                            {game.details.awayBettingSplits.atsAway} · L10 {game.details.awayBettingSplits.atsL10}
                          </strong>
                        </div>
                        <div className="split-row">
                          <span>O/U Overall</span>
                          <strong>{game.details.awayBettingSplits.ouOverall}</strong>
                        </div>
                        <div className="split-row">
                          <span>O/U Road / Last 10</span>
                          <strong>
                            {game.details.awayBettingSplits.ouAway} · L10 {game.details.awayBettingSplits.ouL10}
                          </strong>
                        </div>
                      </>
                    ) : (
                      <div className="split-row">No split data yet</div>
                    )}
                  </div>

                  <div className="split-box">
                    <div className="split-box-title">{game.homeTeam} Betting Splits</div>
                    {game.details.homeBettingSplits ? (
                      <>
                        <div className="split-row">
                          <span>ATS Overall (Puck Line)</span>
                          <strong>{game.details.homeBettingSplits.atsOverall}</strong>
                        </div>
                        <div className="split-row">
                          <span>ATS Home / Last 10</span>
                          <strong>
                            {game.details.homeBettingSplits.atsHome} · L10 {game.details.homeBettingSplits.atsL10}
                          </strong>
                        </div>
                        <div className="split-row">
                          <span>O/U Overall</span>
                          <strong>{game.details.homeBettingSplits.ouOverall}</strong>
                        </div>
                        <div className="split-row">
                          <span>O/U Home / Last 10</span>
                          <strong>
                            {game.details.homeBettingSplits.ouHome} · L10 {game.details.homeBettingSplits.ouL10}
                          </strong>
                        </div>
                      </>
                    ) : (
                      <div className="split-row">No split data yet</div>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

export default function DashboardClient({
  predictions,
  snapshot,
  backtest,
  featureAnalysis,
  powerRankings,
  injuriesByGameId = {},
  initialTab = "predictions",
  unitSize,
  activeCheckedIds,
  onTogglePlay,
  trackedCount,
  onOpenMyPlays,
  parlayMode,
  parlayCount,
  onToggleParlayMode,
  cloudSignedIn = false,
}: Props) {
  const [activeTab, setActiveTab] = useState<NhlTabId>(initialTab);
  const [snapshotModalOpen, setSnapshotModalOpen] = useState(false);

  const handleTogglePlay = (play: Omit<TrackedPlay, "addedAt" | "status">) => {
    onTogglePlay({ ...play, sport: "NHL" });
  };

  // Interactive Suggested Play Filter Rules (auto-restored from Saved Filters)
  const defaultNhlRules: SuggestedPlayRules = predictions.defaultRules ?? {
    minConfidence: 68,
    minEdge: 2.5,
    minOdds: -220,
    maxOdds: 165,
  };
  const [rules, setRules] = useState<SuggestedPlayRules>(defaultNhlRules);
  const [includeMLPlays, setIncludeMLPlays] = useState<boolean>(true);
  const [includeOUPlays, setIncludeOUPlays] = useState<boolean>(true);
  const [showRulesBar, setShowRulesBar] = useState<boolean>(true);
  const [selectedTier, setSelectedTier] = useState<string>("ALL");

  const savedStore = useSavedFiltersStore();
  const savedNhlDefault = savedStore.defaults["nhl_slate"];
  const savedNhlKey = savedNhlDefault ? JSON.stringify(savedNhlDefault) : "";
  const [appliedNhlFilterKey, setAppliedNhlFilterKey] = useState<string>("");

  const applyNhlFilterConfig = (cfg: Record<string, unknown>) => {
    setRules((prev) => ({
      minConfidence:
        typeof cfg.minConfidence === "number" ? cfg.minConfidence : prev.minConfidence,
      minEdge: typeof cfg.minEdge === "number" ? cfg.minEdge : prev.minEdge,
      minOdds: typeof cfg.minOdds === "number" ? cfg.minOdds : prev.minOdds,
      maxOdds: typeof cfg.maxOdds === "number" ? cfg.maxOdds : prev.maxOdds,
    }));
    if (typeof cfg.includeMLPlays === "boolean") setIncludeMLPlays(cfg.includeMLPlays);
    if (typeof cfg.includeOUPlays === "boolean") setIncludeOUPlays(cfg.includeOUPlays);
    if (typeof cfg.selectedTier === "string") setSelectedTier(cfg.selectedTier);
  };

  if (savedNhlKey && savedNhlKey !== appliedNhlFilterKey) {
    setAppliedNhlFilterKey(savedNhlKey);
    applyNhlFilterConfig(savedNhlDefault);
  }

  // 4-Day Schedule Dates
  const scheduleDates = useMemo(() => {
    const counts = new Map<string, { count: number; isYesterday: boolean; isToday: boolean }>();
    for (const g of predictions.games) {
      const prev = counts.get(g.date);
      counts.set(g.date, {
        count: (prev?.count || 0) + 1,
        isYesterday: g.date === predictions.yesterdayDate,
        isToday: g.date === predictions.slateDate,
      });
    }
    return Array.from(counts.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [predictions.games, predictions.yesterdayDate, predictions.slateDate]);

  const [selectedDate, setSelectedDate] = useState<string>(
    predictions.slateDate || scheduleDates[0]?.[0] || "ALL"
  );
  const [gameSearch, setGameSearch] = useState<string>("");

  // Features tab filters
  const [featureCat, setFeatureCat] = useState<string>("ALL");
  const [featureSearch, setFeatureSearch] = useState<string>("");
  const [onlySelectedFeatures, setOnlySelectedFeatures] = useState<boolean>(false);

  // Power Rankings tab filters
  const [confFilter, setConfFilter] = useState<string>("ALL");
  const [rankSort, setRankSort] = useState<RankSortKey>("rank");
  const [rankAsc, setRankAsc] = useState<boolean>(true);

  const dateFilteredGames = useMemo(() => {
    return predictions.games.filter((g) =>
      selectedDate === "ALL" ? true : g.date === selectedDate
    );
  }, [predictions.games, selectedDate]);

  const filteredGames = useMemo(() => {
    const q = gameSearch.trim().toLowerCase();
    return dateFilteredGames.filter((g) => {
      if (selectedTier !== "ALL" && g.confidenceTier !== selectedTier) return false;
      if (q) {
        const hay = `${g.awayTeam} ${g.homeTeam} ${g.awayTeamName} ${g.homeTeamName} ${g.awayGoalie.name} ${g.homeGoalie.name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [dateFilteredGames, selectedTier, gameSearch]);

  // High-Probability (65%+) Both Teams to Score 2+ Goals section for the selected date
  const btts2Highlights = useMemo(() => {
    return dateFilteredGames
      .filter((g) => g.btts2 && g.btts2.prob >= 65.0)
      .sort((a, b) => b.btts2.prob - a.btts2.prob);
  }, [dateFilteredGames]);

  // Compute Suggested Plays dynamically for the selected date
  const suggestedPlaysForDate = useMemo<ComputedSuggestedPlay[]>(() => {
    const plays: ComputedSuggestedPlay[] = [];
    for (const g of dateFilteredGames) {
      if (!g.vegas) continue;
      const homeFav = g.homeWinProb >= 50;

      if (includeMLPlays) {
        const mlOdds = homeFav ? g.vegas.homeML : g.vegas.awayML;
        const vegasProb = homeFav ? g.vegas.homeNoVigProb : g.vegas.awayNoVigProb;
        if (
          mlOdds !== null &&
          g.mlEdge !== null &&
          g.confidenceScore >= rules.minConfidence &&
          g.mlEdge >= rules.minEdge &&
          mlOdds >= rules.minOdds &&
          mlOdds <= rules.maxOdds
        ) {
          plays.push({
            id: `${homeFav ? "ml-home" : "ml-away"}-${g.gameId}`,
            gameId: g.gameId,
            date: g.date,
            matchup: `${g.awayTeam} @ ${g.homeTeam}`,
            market: "Moneyline",
            playLabel: `${g.predictedWinner} ML ${formatAmerican(mlOdds)}`,
            odds: mlOdds,
            modelProb: g.confidence,
            vegasProb,
            edge: g.mlEdge,
            confidenceScore: g.confidenceScore,
            grade: g.confidenceGrade,
            units: g.recommendedUnits,
            isCompleted: g.isCompleted,
            result: g.outcome?.mlResult,
            actualUnits: g.outcome
              ? g.outcome.mlResult === "HIT"
                ? calcToWin(g.recommendedUnits, mlOdds)
                : -g.recommendedUnits
              : undefined,
          });
        }
      }

      if (includeOUPlays && g.vegas.overUnder !== null) {
        const pickOver = g.totals.pick === "OVER";
        const ouOdds = pickOver ? g.vegas.overOdds : g.vegas.underOdds;
        const vegasProb = pickOver ? g.vegas.overNoVigProb : g.vegas.underNoVigProb;
        const ouModelProb = pickOver ? g.totals.overProb : g.totals.underProb;
        if (
          ouOdds !== null &&
          g.totals.edge !== null &&
          g.totals.confidenceScore >= rules.minConfidence &&
          g.totals.edge >= rules.minEdge &&
          ouOdds >= rules.minOdds &&
          ouOdds <= rules.maxOdds
        ) {
          plays.push({
            id: `${pickOver ? "ou-over" : "ou-under"}-${g.gameId}`,
            gameId: g.gameId,
            date: g.date,
            matchup: `${g.awayTeam} @ ${g.homeTeam}`,
            market: "Over/Under",
            playLabel: `${g.totals.pick} ${g.totals.line} (${formatAmerican(ouOdds)})`,
            odds: ouOdds,
            modelProb: ouModelProb,
            vegasProb,
            edge: g.totals.edge,
            confidenceScore: g.totals.confidenceScore,
            grade: g.totals.grade,
            units: g.totals.recommendedUnits,
            isCompleted: g.isCompleted,
            result: g.outcome?.ouResult,
            actualUnits: g.outcome
              ? g.outcome.ouResult === "PUSH"
                ? 0
                : g.outcome.ouResult === "HIT"
                  ? calcToWin(g.totals.recommendedUnits, ouOdds)
                  : -g.totals.recommendedUnits
              : undefined,
          });
        }
      }
    }
    return plays.sort((a, b) => b.confidenceScore + b.edge * 2 - (a.confidenceScore + a.edge * 2));
  }, [dateFilteredGames, rules, includeMLPlays, includeOUPlays]);

  const categories = useMemo(
    () => Array.from(new Set(featureAnalysis.featureRankings.map((f) => f.category))),
    [featureAnalysis.featureRankings]
  );

  const filteredFeatures = useMemo(() => {
    const q = featureSearch.trim().toLowerCase();
    return featureAnalysis.featureRankings.filter((f) => {
      if (featureCat !== "ALL" && f.category !== featureCat) return false;
      if (onlySelectedFeatures && !f.selected) return false;
      if (q) {
        const hay = `${f.label} ${f.category} ${f.description}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [featureAnalysis.featureRankings, featureCat, featureSearch, onlySelectedFeatures]);

  const sortedTeams = useMemo(() => {
    const list = powerRankings.teams.filter((t) =>
      confFilter === "ALL" ? true : t.conference === confFilter
    );
    const valOf = (t: PowerRankingTeam, k: RankSortKey): number => {
      if (k === "rank") return t.rank;
      if (k === "elo") return t.elo;
      if (k === "points") return t.points;
      if (k === "xgPct5v5") return t.xgPct5v5;
      if (k === "corsiPct5v5") return t.corsiPct5v5;
      if (k === "hdXgPct") return t.hdXgPct;
      return t.primaryGoalie.gsax602Yr;
    };
    return [...list].sort((a, b) => {
      const diff = valOf(a, rankSort) - valOf(b, rankSort);
      return rankAsc ? diff : -diff;
    });
  }, [powerRankings.teams, confFilter, rankSort, rankAsc]);

  const handleSort = (key: RankSortKey) => {
    if (rankSort === key) {
      setRankAsc(!rankAsc);
    } else {
      setRankSort(key);
      setRankAsc(key === "rank");
    }
  };

  const ensModel = backtest.models.find((m) => m.id === "ensemble") ?? backtest.models[0];
  const baseModel = backtest.models.find((m) => m.id === "baseline") ?? backtest.models[0];
  const goalieCat = featureAnalysis.categoryAblation.find((c) =>
    c.category.includes("Starting Goalie")
  );
  const teamGoalieCat = featureAnalysis.categoryAblation.find((c) =>
    c.category.includes("Team Goaltending")
  );

  const recentHits = powerRankings.recentGamesLog.filter((g) => g.correct).length;
  const recentTotal = powerRankings.recentGamesLog.length;

  return (
    <div className="nhl-hub-root">
      {/* NHL Section Sub-Navigation Bar */}
      <div className="soc-subnav-bar" style={{ marginBottom: "14px" }}>
        <div className="pp-subview-pills">
          <button
            id="tab-predictions"
            type="button"
            className={`pp-subview-btn ${activeTab === "predictions" ? "active" : ""}`}
            onClick={() => setActiveTab("predictions")}
          >
            Slate &amp; Suggested Plays
          </button>
          <button
            id="tab-props"
            type="button"
            className={`pp-subview-btn ${activeTab === "props" ? "active" : ""}`}
            onClick={() => setActiveTab("props")}
          >
            Player Props
          </button>
          <button
            id="tab-snapshot"
            type="button"
            className={`pp-subview-btn ${activeTab === "snapshot" ? "active" : ""}`}
            onClick={() => setActiveTab("snapshot")}
          >
            Snapshot (W-L &amp; Units)
          </button>
          <button
            id="tab-backtest"
            type="button"
            className={`pp-subview-btn ${activeTab === "backtest" ? "active" : ""}`}
            onClick={() => setActiveTab("backtest")}
          >
            5-Year Backtest
          </button>
          <button
            id="tab-features"
            type="button"
            className={`pp-subview-btn ${activeTab === "features" ? "active" : ""}`}
            onClick={() => setActiveTab("features")}
          >
            Stat Selection &amp; Goalies
          </button>
          <button
            id="tab-rankings"
            type="button"
            className={`pp-subview-btn ${activeTab === "rankings" ? "active" : ""}`}
            onClick={() => setActiveTab("rankings")}
          >
            Power Rankings &amp; Log
          </button>
        </div>
      </div>

      <div>
        {/* ================= TAB: PLAYER PROPS & DEFENSE VS POS ================= */}
        {activeTab === "props" && (
          <PlayerPropsTab
            isTracked={(id) => activeCheckedIds.has(id)}
            onToggleTrack={handleTogglePlay}
            trackedCount={trackedCount}
            onOpenMyPlays={onOpenMyPlays}
            parlayMode={parlayMode}
            parlayCount={parlayCount}
            onToggleParlayMode={onToggleParlayMode}
            cloudSignedIn={cloudSignedIn}
          />
        )}

        {/* ================= TAB 1: SLATE & SUGGESTED PLAYS ================= */}
        {activeTab === "predictions" && (
          <section>
            {/* 4-Day Schedule Bar: Yesterday (Outcomes) + Today + Tomorrow + 2 Days Ahead */}
            <div className="toolbar">
              <div className="filter-pills">
                {scheduleDates.map(([d, meta]) => {
                  let prefix = "";
                  if (meta.isYesterday) {
                    prefix = `Yesterday (${snapshot.yesterdayRecap.mlWins}-${snapshot.yesterdayRecap.mlLosses} ML) · `;
                  } else if (meta.isToday) {
                    prefix = "Today · ";
                  }
                  return (
                    <button
                      key={d}
                      id={`date-tab-${d}`}
                      type="button"
                      className={`pill-btn ${selectedDate === d ? "active" : ""}`}
                      onClick={() => setSelectedDate(d)}
                    >
                      {prefix}
                      {formatDateShort(d)} ({meta.count})
                    </button>
                  );
                })}
                <button
                  type="button"
                  className={`pill-btn ${selectedDate === "ALL" ? "active" : ""}`}
                  onClick={() => setSelectedDate("ALL")}
                >
                  All 4 Days ({predictions.games.length})
                </button>
              </div>

              <div className="slate-action-btns">
                <button
                  id="btn-open-daily-snapshot"
                  type="button"
                  className="snapshot-launch-btn"
                  onClick={() => setSnapshotModalOpen(true)}
                >
                  📷 Daily Snapshot
                </button>
                <button
                  id="btn-parlay-builder"
                  type="button"
                  className={`parlay-launch-btn ${parlayMode ? "active" : ""}`}
                  onClick={onToggleParlayMode}
                >
                  {parlayMode ? "Building Parlay" : "Parlay Builder"}
                  {parlayCount > 0 && (
                    <span className="parlay-btn-badge">{parlayCount}</span>
                  )}
                </button>
                <button
                  id="btn-open-my-plays"
                  type="button"
                  className="my-plays-launch-btn"
                  onClick={onOpenMyPlays}
                >
                  My Plays <span className="plays-count-badge">{trackedCount}</span>
                </button>
                <input
                  id="search-games"
                  type="search"
                  className="search-input"
                  placeholder="Filter team or goalie..."
                  value={gameSearch}
                  onChange={(e) => setGameSearch(e.target.value)}
                />
              </div>
            </div>

            {/* Suggested Plays Section ABOVE the Games */}
            <div className="suggested-panel">
              <div className="suggested-head">
                <div>
                  <h2 className="panel-title">
                    Suggested Plays —{" "}
                    {selectedDate === "ALL"
                      ? "All 4 Days"
                      : selectedDate === predictions.yesterdayDate
                        ? `Yesterday (${formatDateShort(selectedDate)} · Graded)`
                        : formatDateShort(selectedDate)}
                    {" "}({suggestedPlaysForDate.length})
                  </h2>
                  <p className="panel-sub">
                    Filtered automatically by Confidence Rating, Model Edge vs DraftKings, and Odds Range
                  </p>
                </div>
                <button
                  type="button"
                  className="details-btn"
                  onClick={() => setShowRulesBar(!showRulesBar)}
                >
                  {showRulesBar ? "Hide Filter Rules" : "Edit Filter Rules"}
                </button>
              </div>

              {showRulesBar && (
                <div className="rules-bar">
                  <label className="rule-field">
                    Min Confidence
                    <input
                      id="rule-min-conf"
                      type="number"
                      min={35}
                      max={95}
                      className="rule-input"
                      value={rules.minConfidence}
                      onChange={(e) =>
                        setRules({ ...rules, minConfidence: Number(e.target.value) || 0 })
                      }
                    />
                  </label>
                  <label className="rule-field">
                    Min Edge (%)
                    <input
                      id="rule-min-edge"
                      type="number"
                      step={0.5}
                      min={-10}
                      max={25}
                      className="rule-input"
                      value={rules.minEdge}
                      onChange={(e) =>
                        setRules({ ...rules, minEdge: Number(e.target.value) || 0 })
                      }
                    />
                  </label>
                  <label className="rule-field">
                    Min Odds
                    <input
                      id="rule-min-odds"
                      type="number"
                      step={10}
                      className="rule-input"
                      value={rules.minOdds}
                      onChange={(e) =>
                        setRules({ ...rules, minOdds: Number(e.target.value) || -500 })
                      }
                    />
                  </label>
                  <label className="rule-field">
                    Max Odds
                    <input
                      id="rule-max-odds"
                      type="number"
                      step={10}
                      className="rule-input"
                      value={rules.maxOdds}
                      onChange={(e) =>
                        setRules({ ...rules, maxOdds: Number(e.target.value) || 500 })
                      }
                    />
                  </label>
                  <button
                    type="button"
                    className={`pill-btn ${includeMLPlays ? "active" : ""}`}
                    onClick={() => setIncludeMLPlays(!includeMLPlays)}
                  >
                    Moneyline
                  </button>
                  <button
                    type="button"
                    className={`pill-btn ${includeOUPlays ? "active" : ""}`}
                    onClick={() => setIncludeOUPlays(!includeOUPlays)}
                  >
                    Over/Under
                  </button>
                  <SavedFilterBar
                    scope="nhl_slate"
                    cloudSignedIn={cloudSignedIn}
                    currentConfig={{
                      minConfidence: rules.minConfidence,
                      minEdge: rules.minEdge,
                      minOdds: rules.minOdds,
                      maxOdds: rules.maxOdds,
                      includeMLPlays,
                      includeOUPlays,
                      selectedTier,
                    }}
                    onApplyConfig={applyNhlFilterConfig}
                    onResetDefaults={() => {
                      setRules(defaultNhlRules);
                      setIncludeMLPlays(true);
                      setIncludeOUPlays(true);
                      setSelectedTier("ALL");
                    }}
                  />
                </div>
              )}

              {suggestedPlaysForDate.length === 0 ? (
                <div style={{ fontSize: "13px", color: "#64748b", padding: "8px 2px" }}>
                  No plays on this date meet all active filter rules (Confidence ≥ {rules.minConfidence}, Edge ≥{" "}
                  {rules.minEdge}%, Odds {formatAmerican(rules.minOdds)} to {formatAmerican(rules.maxOdds)}).
                </div>
              ) : (
                <div className="suggested-grid">
                  {suggestedPlaysForDate.map((p) => {
                    const stake = unitSize !== null ? p.units * unitSize : null;
                    const toWin = stake !== null ? calcToWin(stake, p.odds) : null;
                    const playTrackId = p.id;
                    const isAdded = activeCheckedIds.has(playTrackId);
                    return (
                      <div key={p.id} className="suggested-card">
                        <div className="suggested-top">
                          <span className="suggested-market">{p.market}</span>
                          <div style={{ display: "flex", gap: "5px", alignItems: "center" }}>
                            {p.isCompleted && p.result && (
                              <span
                                className={
                                  p.result === "HIT"
                                    ? "hit-badge"
                                    : p.result === "MISS"
                                      ? "miss-badge"
                                      : "cat-badge"
                                }
                              >
                                {p.result}
                              </span>
                            )}
                            <span className={gradeClass(p.grade)}>
                              {p.confidenceScore} · {p.grade}
                            </span>
                            <button
                              type="button"
                              className={`mini-add-btn ${isAdded ? "added" : ""}`}
                              title={isAdded ? "Remove from My Plays" : "Add to My Plays"}
                              onClick={() =>
                                handleTogglePlay({
                                  id: playTrackId,
                                  gameId: p.gameId,
                                  date: p.date,
                                  matchup: p.matchup,
                                  market: p.market,
                                  sideLabel: p.playLabel
                                    .replace(/\s*\([^)]*\)$/, "")
                                    .replace(/\s+[+-]\d+$/, ""),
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
                          <div className="suggested-play">{p.playLabel}</div>
                          <div className="suggested-matchup">
                            {p.matchup} · Model <strong>{p.modelProb.toFixed(1)}%</strong> vs Vegas{" "}
                            {p.vegasProb !== null ? `${p.vegasProb.toFixed(1)}%` : "—"}
                          </div>
                        </div>
                        <div className="suggested-metrics">
                          <span className="edge-badge edge-pos">+{p.edge.toFixed(1)}% Edge</span>
                          <span className="stake-pill">
                            {p.units.toFixed(1)}u{stake !== null ? ` · ${formatMoney(stake)}` : ""}
                          </span>
                          <span style={{ color: "#0d8a55", fontWeight: 600 }}>
                            {p.isCompleted && p.actualUnits !== undefined
                              ? unitSize !== null
                                ? formatMoney(p.actualUnits * unitSize, true)
                                : formatUnits(p.actualUnits)
                              : toWin !== null
                                ? `Win ${formatMoney(toWin)}`
                                : `Win ${calcToWin(p.units, p.odds).toFixed(2)}u`}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Dedicated Section: Both Teams to Score 2+ Goals (65%+ Probability) */}
            {btts2Highlights.length > 0 && (
              <div className="btts-panel" id="btts2-highlights-section">
                <div className="suggested-head" style={{ marginBottom: 4 }}>
                  <div>
                    <h2 className="panel-title">
                      Both Teams to Score 2+ Goals — 65%+ Plays ({btts2Highlights.length})
                    </h2>
                    <p className="panel-sub">
                      Matchups projecting ≥ 65% probability for both clubs to score at least 2 goals, with Last-10 hit rates
                    </p>
                  </div>
                </div>
                <div className="btts-grid">
                  {btts2Highlights.map((g) => {
                    const bId = `btts-${g.gameId}`;
                    const bAdded = activeCheckedIds.has(bId);
                    return (
                      <div key={bId} className="btts-card">
                        <div className="suggested-top">
                          <span style={{ fontWeight: 700, fontSize: "14px", color: "#0b192c" }}>
                            {g.awayTeam} @ {g.homeTeam}
                          </span>
                          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                            {g.isCompleted && g.outcome && (
                              <span className={g.outcome.btts2Actual ? "hit-badge" : "miss-badge"}>
                                {g.outcome.btts2Actual ? "HIT" : "MISS"}
                              </span>
                            )}
                            <span className="btts-prob-pill">{g.btts2.prob.toFixed(1)}%</span>
                            <button
                              type="button"
                              className={`mini-add-btn ${bAdded ? "added" : ""}`}
                              title={bAdded ? "Remove from My Plays" : "Add BTTS 2+ to My Plays"}
                              onClick={() =>
                                handleTogglePlay({
                                  id: bId,
                                  gameId: g.gameId,
                                  date: g.date,
                                  matchup: `${g.awayTeam} @ ${g.homeTeam}`,
                                  market: "BTTS 2+",
                                  sideLabel: `${g.awayTeam}/${g.homeTeam} Both 2+ Goals`,
                                  odds: -155,
                                  modelProb: g.btts2.prob,
                                  units: 1.0,
                                })
                              }
                            >
                              {bAdded ? "✓" : "+"}
                            </button>
                          </div>
                        </div>
                        <div className="mono" style={{ fontSize: "11.5px", color: "#334155" }}>
                          {g.awayTeam} L10: Scored 2+ <strong>{g.btts2.awayScored2L10}/{g.btts2.awayL10Games}</strong> · BTTS{" "}
                          <strong>{g.btts2.awayBtts2L10}/{g.btts2.awayL10Games}</strong>
                        </div>
                        <div className="mono" style={{ fontSize: "11.5px", color: "#334155" }}>
                          {g.homeTeam} L10: Scored 2+ <strong>{g.btts2.homeScored2L10}/{g.btts2.homeL10Games}</strong> · BTTS{" "}
                          <strong>{g.btts2.homeBtts2L10}/{g.btts2.homeL10Games}</strong>
                        </div>
                        <div className="mono" style={{ fontSize: "11px", color: "#0d8a55", fontWeight: 600 }}>
                          H2H BTTS 2+: {g.btts2.h2hBtts2Hits}/{g.btts2.h2hGames} · Proj Total {g.totals.projectedTotal.toFixed(2)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Game Matchups Section */}
            <div className="section-head" style={{ marginBottom: "14px" }}>
              <div>
                <h2 className="section-title">
                  {selectedDate === predictions.yesterdayDate
                    ? `Yesterday's Graded Slate (${formatDateShort(selectedDate)})`
                    : selectedDate === "ALL"
                      ? "All 4-Day Games"
                      : `Game Matchups — ${formatDateShort(selectedDate)}`}
                </h2>
                <p className="section-desc">
                  Click any <strong>+</strong> button to add ML, Spread, or O/U sides to <strong>My Plays</strong>, or open <strong>View Matchup Details ▾</strong>.
                </p>
              </div>
              <div className="filter-pills">
                {["ALL", "High Conviction", "Strong", "Lean"].map((tier) => (
                  <button
                    key={tier}
                    type="button"
                    className={`pill-btn ${selectedTier === tier ? "active" : ""}`}
                    onClick={() => setSelectedTier(tier)}
                  >
                    {tier === "ALL" ? "All Tiers" : tier}
                  </button>
                ))}
              </div>
            </div>

            {filteredGames.length === 0 ? (
              <div className="panel" style={{ textAlign: "center", padding: "36px" }}>
                <p style={{ color: "#475569" }}>No games match your current filter.</p>
              </div>
            ) : (
              <div className="games-grid">
                {filteredGames.map((g) => (
                  <GameCard
                    key={g.gameId}
                    game={g}
                    injuries={injuriesByGameId[g.gameId]}
                    unitSize={unitSize}
                    trackedIds={activeCheckedIds}
                    onTogglePlay={handleTogglePlay}
                  />
                ))}
              </div>
            )}
          </section>
        )}

        {/* ================= TAB 2: SNAPSHOT (W-L & UNITS RECORDS + MOVED HEADER STATS) ================= */}
        {activeTab === "snapshot" && (
          <section>
            <div className="section-head">
              <div>
                <h2 className="section-title">{snapshot.season} Model Performance Snapshot</h2>
                <p className="section-desc">
                  Out-of-sample pre-game picks graded against actual closing {snapshot.oddsProvider} lines
                  {unitSize !== null ? (
                    <>
                      {" "}· Scaled to your <strong className="mono">{formatMoney(unitSize)}/u</strong> unit size
                    </>
                  ) : (
                    " · Enter your Unit Size ($) in the top-right header to view dollar P&L"
                  )}
                </p>
              </div>
            </div>

            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">YTD Moneyline Record</div>
                <div className="kpi-value">
                  {snapshot.moneyline.wins}-{snapshot.moneyline.losses}
                </div>
                <div className={`kpi-sub ${snapshot.moneyline.netUnits >= 0 ? "positive" : ""}`}>
                  {snapshot.moneyline.winPct.toFixed(1)}% Win · {formatUnits(snapshot.moneyline.netUnits)}
                  {unitSize !== null ? ` (${formatMoney(snapshot.moneyline.netUnits * unitSize, true)})` : ""} ·{" "}
                  {snapshot.moneyline.roiPct >= 0 ? "+" : ""}
                  {snapshot.moneyline.roiPct.toFixed(1)}% ROI
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">YTD Over / Under Record</div>
                <div className="kpi-value">
                  {snapshot.overUnder.wins}-{snapshot.overUnder.losses}
                  {snapshot.overUnder.pushes > 0 ? `-${snapshot.overUnder.pushes}` : ""}
                </div>
                <div className={`kpi-sub ${snapshot.overUnder.netUnits >= 0 ? "positive" : ""}`}>
                  {snapshot.overUnder.winPct.toFixed(1)}% Win · {formatUnits(snapshot.overUnder.netUnits)}
                  {unitSize !== null ? ` (${formatMoney(snapshot.overUnder.netUnits * unitSize, true)})` : ""} ·{" "}
                  {snapshot.overUnder.roiPct >= 0 ? "+" : ""}
                  {snapshot.overUnder.roiPct.toFixed(1)}% ROI
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">YTD Suggested Plays</div>
                <div className="kpi-value">
                  {snapshot.suggestedPlays.wins}-{snapshot.suggestedPlays.losses}
                  {snapshot.suggestedPlays.pushes > 0 ? `-${snapshot.suggestedPlays.pushes}` : ""}
                </div>
                <div className={`kpi-sub ${snapshot.suggestedPlays.netUnits >= 0 ? "positive" : ""}`}>
                  {snapshot.suggestedPlays.winPct.toFixed(1)}% Win · {formatUnits(snapshot.suggestedPlays.netUnits)}
                  {unitSize !== null ? ` (${formatMoney(snapshot.suggestedPlays.netUnits * unitSize, true)})` : ""} ·{" "}
                  {snapshot.suggestedPlays.roiPct >= 0 ? "+" : ""}
                  {snapshot.suggestedPlays.roiPct.toFixed(1)}% ROI
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">Yesterday ({formatDateShort(snapshot.yesterdayRecap.date)})</div>
                <div className="kpi-value">
                  {snapshot.yesterdayRecap.mlWins}-{snapshot.yesterdayRecap.mlLosses} ML
                </div>
                <div className="kpi-sub">
                  O/U {snapshot.yesterdayRecap.ouWins}-{snapshot.yesterdayRecap.ouLosses}
                  {snapshot.yesterdayRecap.ouPushes > 0 ? `-${snapshot.yesterdayRecap.ouPushes}` : ""} · Suggested{" "}
                  {snapshot.yesterdayRecap.suggestedWins}-{snapshot.yesterdayRecap.suggestedLosses} (
                  {formatUnits(snapshot.yesterdayRecap.suggestedNetUnits)})
                </div>
              </div>
            </div>

            {/* Secondary Model Health Strip (Moved from Header Top-Right + BTTS 2+ 65%+) */}
            <div className="kpi-grid" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }}>
              <div className="kpi-card">
                <div className="kpi-label">5-Yr Walk-Forward Log-Loss</div>
                <div className="kpi-value">{ensModel.logLoss5yr.toFixed(5)}</div>
                <div className="kpi-sub">
                  {ensModel.accuracy5yr.toFixed(2)}% Acc · {ensModel.auc5yr.toFixed(4)} ROC-AUC
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">BTTS 2+ Goals (65%+ Plays YTD)</div>
                <div className="kpi-value">
                  {snapshot.btts2HighConf
                    ? `${snapshot.btts2HighConf.wins}-${snapshot.btts2HighConf.losses}`
                    : "—"}
                </div>
                <div className="kpi-sub positive">
                  {snapshot.btts2HighConf
                    ? `${snapshot.btts2HighConf.winPct.toFixed(1)}% Hit Rate across ${snapshot.btts2HighConf.games} games`
                    : "Tracking active"}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Historical Starter Coverage</div>
                <div className="kpi-value">100.0%</div>
                <div className="kpi-sub">
                  {predictions.historicalTeamGamesMatched.toLocaleString()} team-games matched ({predictions.totalHistoricalGames.toLocaleString()} NHL games)
                </div>
              </div>
            </div>

            <div className="two-col">
              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Cumulative Net Units Curve ({snapshot.season} YTD)</h3>
                    <p className="panel-sub">
                      Daily cumulative profit across Suggested Plays (weighted sizing), All Moneyline (1u), and All O/U (1u)
                    </p>
                  </div>
                </div>
                <CumulativeUnitsChart data={snapshot.cumulativeUnitsCurve} />
              </div>

              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Market Breakdown ({snapshot.season} YTD)</h3>
                    <p className="panel-sub">
                      Default Suggested Rules: Conf ≥ {snapshot.defaultRules.minConfidence}, Edge ≥ +{snapshot.defaultRules.minEdge}%, Odds{" "}
                      {formatAmerican(snapshot.defaultRules.minOdds)} to {formatAmerican(snapshot.defaultRules.maxOdds)}
                    </p>
                  </div>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Market</th>
                        <th className="num">Record</th>
                        <th className="num">Win%</th>
                        <th className="num">Net Units</th>
                        {unitSize !== null && <th className="num">P&amp;L (@ ${unitSize}/u)</th>}
                        <th className="num">ROI</th>
                      </tr>
                    </thead>
                    <tbody>
                      {snapshot.marketBreakdown.map((m) => (
                        <tr
                          key={m.market}
                          className={m.market.startsWith("Suggested") ? "highlight-row" : ""}
                        >
                          <td style={{ fontWeight: m.market.startsWith("Suggested") ? 700 : 500 }}>
                            {m.market}
                          </td>
                          <td className="num">
                            {m.wins}-{m.losses}
                            {m.pushes > 0 ? `-${m.pushes}` : ""}
                          </td>
                          <td className="num">{m.winPct.toFixed(1)}%</td>
                          <td
                            className="num"
                            style={{
                              color: m.netUnits >= 0 ? "#0d8a55" : "#c81e3a",
                              fontWeight: 700,
                            }}
                          >
                            {formatUnits(m.netUnits)}
                          </td>
                          {unitSize !== null && (
                            <td
                              className="num"
                              style={{
                                color: m.netUnits >= 0 ? "#0d8a55" : "#c81e3a",
                                fontWeight: 600,
                              }}
                            >
                              {formatMoney(m.netUnits * unitSize, true)}
                            </td>
                          )}
                          <td className="num">
                            {m.roiPct >= 0 ? "+" : ""}
                            {m.roiPct.toFixed(1)}%
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <div>
                  <h3 className="panel-title">Recent Graded Suggested Plays Ledger</h3>
                  <p className="panel-sub">
                    Last {snapshot.recentSuggestedLedger.length} qualifying plays graded against closing DraftKings odds
                  </p>
                </div>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Matchup (Final)</th>
                      <th>Market</th>
                      <th>Play</th>
                      <th className="num">DK Odds</th>
                      <th className="num">Edge</th>
                      <th className="num">Conf</th>
                      <th className="num">Risk</th>
                      <th>Result</th>
                      <th className="num">Net P&amp;L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {snapshot.recentSuggestedLedger.map((r, idx) => (
                      <tr key={`${r.gameId}-${r.market}-${idx}`}>
                        <td className="mono" style={{ fontSize: "12px", whiteSpace: "nowrap" }}>
                          {r.date}
                        </td>
                        <td>
                          <strong>{r.matchup}</strong>{" "}
                          <span className="mono" style={{ color: "#64748b", fontSize: "12px" }}>
                            ({r.score})
                          </span>
                        </td>
                        <td>
                          <span className="cat-badge">{r.market}</span>
                        </td>
                        <td style={{ fontWeight: 600 }}>{r.play}</td>
                        <td className="num">{r.odds}</td>
                        <td className="num" style={{ color: "#0d8a55", fontWeight: 600 }}>
                          {r.edge !== null ? `+${r.edge.toFixed(1)}%` : "—"}
                        </td>
                        <td className="num">
                          {r.confidenceScore} ({r.grade})
                        </td>
                        <td className="num">
                          {r.units.toFixed(1)}u
                          {unitSize !== null ? ` (${formatMoney(r.units * unitSize)})` : ""}
                        </td>
                        <td>
                          <span
                            className={
                              r.result === "WIN"
                                ? "hit-badge"
                                : r.result === "LOSS"
                                  ? "miss-badge"
                                  : "cat-badge"
                            }
                          >
                            {r.result}
                          </span>
                        </td>
                        <td
                          className="num"
                          style={{
                            color: r.netUnits > 0 ? "#0d8a55" : r.netUnits < 0 ? "#c81e3a" : "#64748b",
                            fontWeight: 700,
                          }}
                        >
                          {formatUnits(r.netUnits)}
                          {unitSize !== null ? ` (${formatMoney(r.netUnits * unitSize, true)})` : ""}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {/* ================= TAB 3: 5-YEAR BACKTEST ================= */}
        {activeTab === "backtest" && (
          <section>
            <div className="section-head">
              <div>
                <h2 className="section-title">5-Year Strict Walk-Forward Backtest</h2>
                <p className="section-desc">
                  Zero lookahead bias: each season ({backtest.evalSeasons5yr.join(", ")}) is predicted strictly from prior seasons; {backtest.currentSeason} YTD is a pristine out-of-sample holdout.
                  {backtest.totalsMae5yr ? ` · Totals Model MAE: ${backtest.totalsMae5yr} goals (5-Yr) / ${backtest.totalsMae2026} goals (26–27).` : ""}
                </p>
              </div>
            </div>

            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">5-Yr Ensemble Log-Loss</div>
                <div className="kpi-value">{ensModel.logLoss5yr.toFixed(5)}</div>
                <div className="kpi-sub positive">
                  +{((baseModel.logLoss5yr - ensModel.logLoss5yr) * 1000).toFixed(2)} milli-nats vs baseline
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">5-Yr Accuracy &amp; AUC</div>
                <div className="kpi-value">{ensModel.accuracy5yr.toFixed(2)}%</div>
                <div className="kpi-sub">
                  {ensModel.auc5yr.toFixed(4)} ROC-AUC across {ensModel.games5yr.toLocaleString()} games
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">{backtest.currentSeason} Holdout LL</div>
                <div className="kpi-value">{ensModel.logLoss2026.toFixed(5)}</div>
                <div className="kpi-sub positive">
                  +{((baseModel.logLoss2026 - ensModel.logLoss2026) * 1000).toFixed(2)} milli-nats vs baseline
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">{backtest.currentSeason} Holdout Acc</div>
                <div className="kpi-value">{ensModel.accuracy2026.toFixed(2)}%</div>
                <div className="kpi-sub">
                  {ensModel.auc2026.toFixed(4)} AUC across {ensModel.games2026} YTD games
                </div>
              </div>
            </div>

            <div className="two-col">
              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Season-by-Season Log-Loss</h3>
                    <p className="panel-sub">Lower Log-Loss indicates sharper, better-calibrated win probabilities (* = YTD holdout)</p>
                  </div>
                </div>
                <SeasonLogLossChart data={backtest.seasonBreakdown} />
              </div>

              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Probability Calibration Curve</h3>
                    <p className="panel-sub">Predicted Home Win% vs Observed Actual Win% (circle size = sample count)</p>
                  </div>
                </div>
                <CalibrationChart bins={backtest.calibrationBins} />
              </div>
            </div>

            <div className="two-col">
              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Confidence Tier Hit Rates</h3>
                    <p className="panel-sub">Actual win rate vs average model confidence across all walk-forward games</p>
                  </div>
                </div>
                <ConfidenceTiersChart tiers={backtest.confidenceTiers} />
              </div>

              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Model Architecture Comparison</h3>
                    <p className="panel-sub">5-Year Walk-Forward vs {backtest.currentSeason} Out-of-Sample Holdout</p>
                  </div>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Model</th>
                        <th className="num">5-Yr LL</th>
                        <th className="num">5-Yr Acc</th>
                        <th className="num">5-Yr AUC</th>
                        <th className="num">26–27 LL</th>
                        <th className="num">26–27 Acc</th>
                      </tr>
                    </thead>
                    <tbody>
                      {backtest.models.map((m) => (
                        <tr key={m.id} className={m.id === "ensemble" ? "highlight-row" : ""}>
                          <td style={{ fontWeight: m.id === "ensemble" ? 700 : 500 }}>{m.name}</td>
                          <td className="num">{m.logLoss5yr.toFixed(5)}</td>
                          <td className="num">{m.accuracy5yr.toFixed(2)}%</td>
                          <td className="num">{m.auc5yr.toFixed(4)}</td>
                          <td className="num">{m.logLoss2026.toFixed(5)}</td>
                          <td className="num">{m.accuracy2026.toFixed(2)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <div>
                  <h3 className="panel-title">Season-by-Season Breakdown</h3>
                  <p className="panel-sub">Every individual NHL season evaluated out-of-sample</p>
                </div>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Season</th>
                      <th className="num">Games</th>
                      <th className="num">Home Win%</th>
                      <th className="num">Ensemble LL</th>
                      <th className="num">Gain vs Base</th>
                      <th className="num">Accuracy</th>
                      <th className="num">ROC-AUC</th>
                      <th className="num">Brier</th>
                    </tr>
                  </thead>
                  <tbody>
                    {backtest.seasonBreakdown.map((s) => (
                      <tr key={s.season} className={s.isCurrentYTD ? "highlight-row" : ""}>
                        <td style={{ fontWeight: 600 }}>
                          {s.season} {s.isCurrentYTD ? "(YTD Holdout)" : ""}
                        </td>
                        <td className="num">{s.games.toLocaleString()}</td>
                        <td className="num">{s.homeWinRate.toFixed(1)}%</td>
                        <td className="num" style={{ fontWeight: 600 }}>
                          {s.ensembleLogLoss.toFixed(5)}
                        </td>
                        <td className="num" style={{ color: "#0d8a55", fontWeight: 600 }}>
                          +{s.gainVsBaselineMn.toFixed(2)} mn
                        </td>
                        <td className="num">{s.ensembleAccuracy.toFixed(2)}%</td>
                        <td className="num">{s.ensembleAuc.toFixed(4)}</td>
                        <td className="num">{s.ensembleBrier.toFixed(5)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {/* ================= TAB 4: STAT SELECTION & GOALIE IMPACT ================= */}
        {activeTab === "features" && (
          <section>
            <div className="section-head">
              <div>
                <h2 className="section-title">Stat Predictive Power &amp; Starting Goalie Impact</h2>
                <p className="section-desc">
                  Walk-forward evaluation of all {featureAnalysis.totalFeatures} engineered features across 9 hockey analytics categories ({featureAnalysis.selectedCount} selected by greedy walk-forward Log-Loss optimization).
                </p>
              </div>
            </div>

            {goalieCat && (
              <div className="spotlight-banner">
                <div>
                  <h3 className="spotlight-title">
                    Individual Starting Goalie Analytics
                  </h3>
                  <p className="spotlight-copy">
                    Every historical game matches the exact starting goalie from official NHL per-game logs, attributing pre-game xGoalsAgainst strictly prior to puck drop and applying Empirical Bayes shrinkage for rookies and small samples.
                  </p>
                </div>
                <div className="spotlight-metrics">
                  <div className="spotlight-stat">
                    <div className="spotlight-stat-lbl">26–27 Standalone</div>
                    <div className="spotlight-stat-val">
                      {goalieCat.standaloneGain2026 >= 0 ? "+" : ""}
                      {goalieCat.standaloneGain2026.toFixed(2)} mn
                    </div>
                  </div>
                  <div className="spotlight-stat">
                    <div className="spotlight-stat-lbl">26–27 Unique Lift</div>
                    <div className="spotlight-stat-val">
                      {goalieCat.uniqueGain2026 >= 0 ? "+" : ""}
                      {goalieCat.uniqueGain2026.toFixed(2)} mn
                    </div>
                  </div>
                  <div className="spotlight-stat">
                    <div className="spotlight-stat-lbl">vs Team Goaltending</div>
                    <div className="spotlight-stat-val">
                      {teamGoalieCat
                        ? `${(
                            goalieCat.standaloneGain2026 /
                            Math.max(Math.abs(teamGoalieCat.standaloneGain2026), 0.1)
                          ).toFixed(1)}×`
                        : "Stronger"}
                    </div>
                  </div>
                </div>
              </div>
            )}

            <div className="two-col">
              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Category Ablation Study</h3>
                    <p className="panel-sub">
                      Standalone predictive power &amp; unique drop-one Log-Loss lift (milli-nats)
                    </p>
                  </div>
                </div>
                <CategoryAblationChart
                  rows={featureAnalysis.categoryAblation.map((r) => ({
                    ...r,
                    category: cleanCategoryLabel(r.category),
                  }))}
                />
              </div>

              <div className="panel">
                <div className="panel-header">
                  <div>
                    <h3 className="panel-title">Walk-Forward Feature Selection Curve</h3>
                    <p className="panel-sub">
                      5-year Log-Loss reduction as features are greedily added (green nodes = Goalie features)
                    </p>
                  </div>
                </div>
                <SelectionCurveChart curve={featureAnalysis.selectionCurve} />
                <div style={{ marginTop: "14px", display: "flex", flexWrap: "wrap", gap: "6px" }}>
                  {featureAnalysis.selectionCurve.slice(1).map((pt) => (
                    <span
                      key={pt.feature}
                      className={`cat-badge ${pt.category.includes("Goalie") ? "goalie" : ""}`}
                    >
                      #{pt.step} {cleanFeatureLabel(pt.label)}
                    </span>
                  ))}
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <div>
                  <h3 className="panel-title">All {featureAnalysis.totalFeatures} Feature Predictive Power Rankings</h3>
                  <p className="panel-sub">
                    Univariate walk-forward Log-Loss gain vs home-ice baseline (milli-nats; higher is stronger)
                  </p>
                </div>
                <div className="filter-pills">
                  <button
                    type="button"
                    className={`pill-btn ${onlySelectedFeatures ? "active" : ""}`}
                    onClick={() => setOnlySelectedFeatures(!onlySelectedFeatures)}
                  >
                    Selected Only ({featureAnalysis.selectedCount})
                  </button>
                  <input
                    id="search-features"
                    type="search"
                    className="search-input"
                    placeholder="Search stat..."
                    value={featureSearch}
                    onChange={(e) => setFeatureSearch(e.target.value)}
                  />
                </div>
              </div>

              <div className="filter-pills" style={{ marginBottom: "14px" }}>
                <button
                  type="button"
                  className={`pill-btn ${featureCat === "ALL" ? "active" : ""}`}
                  onClick={() => setFeatureCat("ALL")}
                >
                  All Categories
                </button>
                {categories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className={`pill-btn ${featureCat === cat ? "active" : ""}`}
                    onClick={() => setFeatureCat(cat)}
                  >
                    {cleanCategoryLabel(cat)}
                  </button>
                ))}
              </div>

              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Stat</th>
                      <th>Category</th>
                      <th className="num">5-Yr Gain (mn)</th>
                      <th className="num">26–27 Gain (mn)</th>
                      <th className="num">5-Yr AUC</th>
                      <th className="num">Seasons +</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredFeatures.map((f) => {
                      const isGoalie = f.category.includes("Starting Goalie");
                      return (
                        <tr key={f.feature} className={isGoalie ? "highlight-row" : ""}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{cleanFeatureLabel(f.label)}</div>
                            <div style={{ fontSize: "11.5px", color: "#64748b" }}>{f.description}</div>
                          </td>
                          <td>
                            <span className={`cat-badge ${isGoalie ? "goalie" : ""}`}>
                              {cleanCategoryLabel(f.category)}
                            </span>
                          </td>
                          <td
                            className="num"
                            style={{
                              color: f.logLossGain5yr > 0 ? "#0d8a55" : "#c81e3a",
                              fontWeight: 600,
                            }}
                          >
                            {f.logLossGain5yr >= 0 ? "+" : ""}
                            {f.logLossGain5yr.toFixed(2)}
                          </td>
                          <td
                            className="num"
                            style={{
                              color: f.logLossGain2026 > 0 ? "#0d8a55" : "#c81e3a",
                              fontWeight: 600,
                            }}
                          >
                            {f.logLossGain2026 >= 0 ? "+" : ""}
                            {f.logLossGain2026.toFixed(2)}
                          </td>
                          <td className="num">{f.auc5yr.toFixed(4)}</td>
                          <td className="num">
                            {f.seasonsPositive}/{f.totalSeasons}
                          </td>
                          <td>
                            {f.selected ? (
                              <span className="sel-badge">Selected #{f.selectionOrder}</span>
                            ) : (
                              <span style={{ fontSize: "11.5px", color: "#94a3b8" }}>All-56</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {/* ================= TAB 5: POWER RANKINGS & LOG ================= */}
        {activeTab === "rankings" && (
          <section>
            <div className="section-head">
              <div>
                <h2 className="section-title">32-Team Power Rankings &amp; Recent Game Log</h2>
                <p className="section-desc">
                  Composite NHLML ratings with Home/Road records, ATS &amp; O/U betting splits, 5v5 xG%, and #1 Starting Goalie GSAx/60.
                </p>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <div>
                  <h3 className="panel-title">{powerRankings.season} NHLML Power Rankings</h3>
                  <p className="panel-sub">Click any numeric column header to sort</p>
                </div>
                <div className="filter-pills">
                  {["ALL", "Eastern", "Western"].map((c) => (
                    <button
                      key={c}
                      type="button"
                      className={`pill-btn ${confFilter === c ? "active" : ""}`}
                      onClick={() => setConfFilter(c)}
                    >
                      {c === "ALL" ? "All 32 Teams" : `${c} Conference`}
                    </button>
                  ))}
                </div>
              </div>

              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th className="sortable" onClick={() => handleSort("rank")}>
                        # {rankSort === "rank" ? (rankAsc ? "▲" : "▼") : ""}
                      </th>
                      <th>Team</th>
                      <th>Record (Home / Road / L10)</th>
                      <th className="num">ATS · O/U</th>
                      <th className="num sortable" onClick={() => handleSort("points")}>
                        PTS {rankSort === "points" ? (rankAsc ? "▲" : "▼") : ""}
                      </th>
                      <th className="num sortable" onClick={() => handleSort("elo")}>
                        Elo {rankSort === "elo" ? (rankAsc ? "▲" : "▼") : ""}
                      </th>
                      <th className="num sortable" onClick={() => handleSort("xgPct5v5")}>
                        5v5 xG% {rankSort === "xgPct5v5" ? (rankAsc ? "▲" : "▼") : ""}
                      </th>
                      <th>#1 Starting Goalie</th>
                      <th className="num sortable" onClick={() => handleSort("goalieGsax")}>
                        GSAx/60 {rankSort === "goalieGsax" ? (rankAsc ? "▲" : "▼") : ""}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedTeams.map((t) => (
                      <tr key={t.team}>
                        <td className="mono" style={{ fontWeight: 700, color: "#64748b" }}>
                          {t.rank}
                        </td>
                        <td>
                          <div className="team-cell">
                            <img src={t.teamLogo} alt={t.team} loading="lazy" />
                            <div>
                              <div style={{ fontWeight: 600 }}>{t.teamName}</div>
                              <div style={{ fontSize: "11px", color: "#64748b" }}>{t.division}</div>
                            </div>
                          </div>
                        </td>
                        <td className="mono" style={{ fontSize: "11.5px" }}>
                          <strong>{t.record}</strong>
                          <div style={{ color: "#64748b", fontSize: "10.5px" }}>
                            H {t.homeRecord || "—"} · A {t.roadRecord || "—"} · L10 {t.l10}
                          </div>
                        </td>
                        <td className="num" style={{ fontSize: "11.5px" }}>
                          <div>ATS {t.atsOverall || "—"}</div>
                          <div style={{ color: "#64748b", fontSize: "10.5px" }}>O/U {t.ouOverall || "—"}</div>
                        </td>
                        <td className="num" style={{ fontWeight: 600 }}>
                          {t.points}
                        </td>
                        <td className="num" style={{ fontWeight: 600 }}>
                          {t.elo.toFixed(1)}
                        </td>
                        <td
                          className="num"
                          style={{ color: t.xgPct5v5 >= 50 ? "#0d8a55" : "#c81e3a", fontWeight: 600 }}
                        >
                          {t.xgPct5v5.toFixed(1)}%
                        </td>
                        <td>
                          <div className="goalie-cell">
                            <img
                              src={t.primaryGoalie.headshot}
                              alt={t.primaryGoalie.name}
                              loading="lazy"
                              onError={(e) => {
                                (e.currentTarget as HTMLImageElement).style.display = "none";
                              }}
                            />
                            <div>
                              <div style={{ fontWeight: 600, fontSize: "12.5px" }}>
                                {t.primaryGoalie.name}
                              </div>
                              <div className="mono" style={{ fontSize: "11px" }}>
                                <span className={svPctClass(t.primaryGoalie.savePct2Yr)}>
                                  {formatSvPct(t.primaryGoalie.savePct2Yr)} SV%
                                </span>
                                <span style={{ color: "#64748b" }}> · {t.primaryGoalie.starts} GS</span>
                              </div>
                            </div>
                          </div>
                        </td>
                        <td
                          className="num"
                          style={{
                            color: t.primaryGoalie.gsax602Yr >= 0 ? "#0d8a55" : "#c81e3a",
                            fontWeight: 700,
                          }}
                        >
                          {formatGsax(t.primaryGoalie.gsax602Yr)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <div>
                  <h3 className="panel-title">Recent Completed Games Prediction Log ({powerRankings.season})</h3>
                  <p className="panel-sub">
                    Out-of-sample pre-game probabilities &amp; actual starting goalies · Last {recentTotal} games:{" "}
                    <strong className="mono">
                      {recentHits}-{recentTotal - recentHits} (
                      {recentTotal > 0 ? ((recentHits / recentTotal) * 100).toFixed(1) : "0.0"}%)
                    </strong>
                  </p>
                </div>
              </div>

              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Matchup &amp; Actual Starting Goalies</th>
                      <th className="num">Final</th>
                      <th className="num">Model Pick</th>
                      <th>Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {powerRankings.recentGamesLog.map((g) => (
                      <tr key={g.gameId}>
                        <td className="mono" style={{ fontSize: "12px", whiteSpace: "nowrap" }}>
                          {g.date}
                        </td>
                        <td>
                          <span style={{ fontWeight: 600 }}>{g.awayTeam}</span>{" "}
                          <span style={{ color: "#475569", fontSize: "12px" }}>
                            ({g.awayGoalie}
                            {g.awayGoalieBackup ? " · BKP" : ""})
                          </span>{" "}
                          <span style={{ color: "#94a3b8" }}>@</span>{" "}
                          <span style={{ fontWeight: 600 }}>{g.homeTeam}</span>{" "}
                          <span style={{ color: "#475569", fontSize: "12px" }}>
                            ({g.homeGoalie}
                            {g.homeGoalieBackup ? " · BKP" : ""})
                          </span>
                        </td>
                        <td className="num" style={{ fontWeight: 600 }}>
                          {g.awayGoals}–{g.homeGoals}
                        </td>
                        <td className="num">
                          <strong>{g.predictedWinner}</strong> {g.confidence.toFixed(1)}%
                        </td>
                        <td>
                          {g.correct ? (
                            <span className="hit-badge">HIT</span>
                          ) : (
                            <span className="miss-badge">MISS</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}
      </div>

      <DailySnapshotModal
        open={snapshotModalOpen}
        onClose={() => setSnapshotModalOpen(false)}
        games={dateFilteredGames}
        dateLabel={
          selectedDate === "ALL"
            ? "4-Day NHL Slate"
            : formatDateShort(selectedDate)
        }
        fileDate={selectedDate === "ALL" ? predictions.slateDate : selectedDate}
      />
    </div>
  );
}
