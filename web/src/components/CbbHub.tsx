"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useMemo, useState } from "react";
import { BotSummaryCard } from "./BotSummaryCard";
import { SavedFilterBar } from "./SavedFilterBar";
import { buildCbbBotSummary } from "@/lib/botSummary";
import type { SinglePlayMarket, TrackedPlay } from "@/lib/canvasCards";
import type {
  CbbBacktestPayload,
  CbbFeatureAnalysisPayload,
  CbbGame,
  CbbMarketBacktest,
  CbbPlayerCard,
  CbbPredictionsPayload,
  CbbSnapshotPayload,
  CbbTier,
} from "@/lib/cbbTypes";
import { useSavedFiltersStore } from "@/lib/savedFilters";

type CbbSubTab = "slate" | "snapshot" | "backtest" | "stats";

interface CbbHubProps {
  predictions: CbbPredictionsPayload;
  backtest: CbbBacktestPayload;
  featureAnalysis: CbbFeatureAnalysisPayload;
  snapshot: CbbSnapshotPayload;
  unitSize: number;
  activeCheckedIds: Set<string>;
  parlayMode: boolean;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  cloudSignedIn?: boolean;
}

const POWER_CONFS = new Set(["SEC", "Big Ten", "Big 12", "ACC", "Big East"]);

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined || !Number.isFinite(odds)) return "—";
  const r = Math.round(odds);
  return r > 0 ? `+${r}` : `${r}`;
}

function porpagTone(val: number): string {
  if (val >= 3.5) return "elite";
  if (val >= 1.8) return "good";
  if (val >= 0.5) return "mid";
  return "low";
}

function tierClass(tier: CbbTier): string {
  if (tier === "BEST ANGLE") return "best";
  if (tier === "LEAN") return "lean";
  return "watch";
}

function tierIcon(tier: CbbTier): string {
  if (tier === "BEST ANGLE") return "★";
  if (tier === "LEAN") return "↗";
  return "○";
}

export default function CbbHub({
  predictions,
  backtest,
  featureAnalysis,
  snapshot,
  unitSize,
  activeCheckedIds,
  parlayMode,
  onTogglePlay,
  cloudSignedIn = false,
}: CbbHubProps) {
  const [subTab, setSubTab] = useState<CbbSubTab>("slate");
  const [selectedDate, setSelectedDate] = useState<string>(predictions.todayDate || predictions.dates[0]?.date || "");
  const [search, setSearch] = useState<string>("");
  const [confFilter, setConfFilter] = useState<string>("all");
  const [globalPeriod, setGlobalPeriod] = useState<"fg" | "h1">("fg");
  const [cardPeriods, setCardPeriods] = useState<Record<number, "fg" | "h1">>({});
  const [expandedDetails, setExpandedDetails] = useState<Record<number, boolean>>({});
  const [expandedBots, setExpandedBots] = useState<Record<number, boolean>>({});
  const [detailTabByGame, setDetailTabByGame] = useState<Record<number, "lineups" | "last10" | "h2h" | "stats">>({});
  const [showRules, setShowRules] = useState<boolean>(true);
  const [activeArenaKey, setActiveArenaKey] = useState<keyof CbbBacktestPayload["markets"]>("fg_ml");
  const [statCatFilter, setStatCatFilter] = useState<string>("All");

  // Suggested Plays / Filter Rules (saved via SavedFilterBar scope="cbb")
  const [minConfidence, setMinConfidence] = useState<number>(64);
  const [minEdge, setMinEdge] = useState<number>(2.5);
  const [minOdds, setMinOdds] = useState<number>(-260);
  const [maxOdds, setMaxOdds] = useState<number>(220);
  const [incML, setIncML] = useState<boolean>(true);
  const [incSpread, setIncSpread] = useState<boolean>(true);
  const [incTotal, setIncTotal] = useState<boolean>(true);
  const [inc1H, setInc1H] = useState<boolean>(true);

  const savedStore = useSavedFiltersStore();
  const savedDefault = savedStore.defaults["cbb"];
  const savedKey = savedDefault ? JSON.stringify(savedDefault) : "";
  const [appliedKey, setAppliedKey] = useState<string>("");

  const applyCbbFilterConfig = (cfg: Record<string, unknown>) => {
    if (typeof cfg.minConfidence === "number") setMinConfidence(cfg.minConfidence);
    if (typeof cfg.minEdge === "number") setMinEdge(cfg.minEdge);
    if (typeof cfg.minOdds === "number") setMinOdds(cfg.minOdds);
    if (typeof cfg.maxOdds === "number") setMaxOdds(cfg.maxOdds);
    if (typeof cfg.incML === "boolean") setIncML(cfg.incML);
    if (typeof cfg.incSpread === "boolean") setIncSpread(cfg.incSpread);
    if (typeof cfg.incTotal === "boolean") setIncTotal(cfg.incTotal);
    if (typeof cfg.inc1H === "boolean") setInc1H(cfg.inc1H);
    if (typeof cfg.confFilter === "string") setConfFilter(cfg.confFilter);
  };

  if (savedKey && savedKey !== appliedKey) {
    setAppliedKey(savedKey);
    applyCbbFilterConfig(savedDefault);
  }

  const resetRules = () => {
    setMinConfidence(64);
    setMinEdge(2.5);
    setMinOdds(-260);
    setMaxOdds(220);
    setIncML(true);
    setIncSpread(true);
    setIncTotal(true);
    setInc1H(true);
    setConfFilter("all");
  };

  const dayGames = useMemo(() => {
    const q = search.trim().toLowerCase();
    return predictions.games.filter((g) => {
      if (selectedDate !== "ALL" && g.date !== selectedDate) return false;
      if (confFilter === "top25" && !g.homeTeam.apRank && !g.awayTeam.apRank) return false;
      if (confFilter === "power" && !POWER_CONFS.has(g.homeTeam.conference) && !POWER_CONFS.has(g.awayTeam.conference)) {
        return false;
      }
      if (
        confFilter !== "all" &&
        confFilter !== "top25" &&
        confFilter !== "power" &&
        g.homeTeam.conference !== confFilter &&
        g.awayTeam.conference !== confFilter
      ) {
        return false;
      }
      if (q) {
        const hay = `${g.awayTeam.name} ${g.awayTeam.abbrev} ${g.homeTeam.name} ${g.homeTeam.abbrev} ${g.awayTeam.conference} ${g.homeTeam.conference} ${g.lineups.away.map((p) => p.name).join(" ")} ${g.lineups.home.map((p) => p.name).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [predictions.games, selectedDate, confFilter, search]);

  // Build Suggested Best Angles list matching active Filter Rules
  const suggestedPlays = useMemo(() => {
    const out: Array<{
      id: string;
      game: CbbGame;
      market: SinglePlayMarket;
      badge: string;
      pickLabel: string;
      modelProb: number;
      edgePct: number;
      odds: number;
      confidence: number;
      grade: string;
      units: number;
      subDetail: string;
    }> = [];

    for (const g of dayGames) {
      if (!g.hasBookOdds) continue;
      const fg = g.fullGame;
      const h1 = g.firstHalf;

      if (incML) {
        const ml = fg.moneyline;
        if (
          (ml.confidence ?? 60) >= minConfidence &&
          ml.edgePct >= minEdge &&
          ml.pickOdds >= minOdds &&
          ml.pickOdds <= maxOdds
        ) {
          out.push({
            id: `cbb-fg-ml-${g.gameId}`,
            game: g,
            market: "Moneyline",
            badge: "MONEYLINE",
            pickLabel: `${ml.pickLabel} (${fmtOdds(ml.pickOdds)})`,
            modelProb: ml.pickProb,
            edgePct: ml.edgePct,
            odds: ml.pickOdds,
            confidence: ml.confidence ?? 65,
            grade: ml.grade ?? "B+",
            units: ml.units ?? 1.0,
            subDetail: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev} · Model ${ml.pickProb.toFixed(1)}% vs Mkt ${ml.marketProb.toFixed(1)}%`,
          });
        }
      }

      if (incSpread && fg.spread.bookHomeSpread !== null && fg.spread.bookHomeSpread !== undefined) {
        const sp = fg.spread;
        if (
          (sp.confidence ?? 60) >= minConfidence &&
          sp.edgePct >= minEdge &&
          -110 >= minOdds &&
          -110 <= maxOdds
        ) {
          out.push({
            id: `cbb-fg-sp-${g.gameId}`,
            game: g,
            market: "Spread",
            badge: "SPREAD",
            pickLabel: `${sp.pickLabel} (-110)`,
            modelProb: sp.pickProb,
            edgePct: sp.edgePct,
            odds: -110,
            confidence: sp.confidence ?? 65,
            grade: sp.grade ?? "B+",
            units: sp.units ?? 1.0,
            subDetail: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev} · Proj ${fg.projAwayScore.toFixed(1)}–${fg.projHomeScore.toFixed(1)} (+${sp.edgePts.toFixed(1)} pts)`,
          });
        }
      }

      if (incTotal && fg.total.bookTotal !== null && fg.total.bookTotal !== undefined) {
        const tot = fg.total;
        if (
          (tot.confidence ?? 60) >= minConfidence &&
          tot.edgePct >= minEdge &&
          -110 >= minOdds &&
          -110 <= maxOdds
        ) {
          out.push({
            id: `cbb-fg-tot-${g.gameId}`,
            game: g,
            market: "Over/Under",
            badge: "TOTAL",
            pickLabel: `${tot.pickLabel} (-110)`,
            modelProb: tot.pickProb,
            edgePct: tot.edgePct,
            odds: -110,
            confidence: tot.confidence ?? 65,
            grade: tot.grade ?? "B+",
            units: tot.units ?? 1.0,
            subDetail: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev} · Proj Total ${fg.projTotal.toFixed(1)} (${tot.edgePts.toFixed(1)} pt gap)`,
          });
        }
      }

      if (inc1H && fg.spread.bookHomeSpread !== null && fg.spread.bookHomeSpread !== undefined) {
        if (h1.spread.edgePct >= Math.max(minEdge, 3.0) && h1.spread.pickProb >= 56.5) {
          out.push({
            id: `cbb-h1-sp-${g.gameId}`,
            game: g,
            market: "1H Spread",
            badge: "1ST HALF SPREAD",
            pickLabel: `${h1.spread.pickLabel} (-110)`,
            modelProb: h1.spread.pickProb,
            edgePct: h1.spread.edgePct,
            odds: -110,
            confidence: Math.min(92, Math.round(h1.spread.pickProb + h1.spread.edgePct * 2.2)),
            grade: h1.spread.edgePct >= 5.0 ? "A-" : "B+",
            units: h1.spread.edgePct >= 5.0 ? 1.5 : 1.0,
            subDetail: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev} · 1H Proj ${h1.projAwayScore.toFixed(1)}–${h1.projHomeScore.toFixed(1)}`,
          });
        }
        if (h1.total.edgePct >= Math.max(minEdge, 3.0) && h1.total.pickProb >= 56.5) {
          out.push({
            id: `cbb-h1-tot-${g.gameId}`,
            game: g,
            market: "1H Total",
            badge: "1ST HALF TOTAL",
            pickLabel: `${h1.total.pickLabel} (-110)`,
            modelProb: h1.total.pickProb,
            edgePct: h1.total.edgePct,
            odds: -110,
            confidence: Math.min(92, Math.round(h1.total.pickProb + h1.total.edgePct * 2.2)),
            grade: h1.total.edgePct >= 5.0 ? "A-" : "B+",
            units: h1.total.edgePct >= 5.0 ? 1.5 : 1.0,
            subDetail: `${g.awayTeam.abbrev} @ ${g.homeTeam.abbrev} · 1H Proj Total ${h1.projTotal.toFixed(1)}`,
          });
        }
      }
    }

    out.sort((a, b) => b.edgePct - a.edgePct || b.confidence - a.confidence);
    return out.slice(0, 12);
  }, [dayGames, incML, incSpread, incTotal, inc1H, minConfidence, minEdge, minOdds, maxOdds]);

  const makeToggleHandler = (
    id: string,
    game: CbbGame,
    market: SinglePlayMarket,
    sideLabel: string,
    odds: number | null,
    modelProb: number,
    units: number
  ) => {
    onTogglePlay({
      id,
      sport: "CBB",
      gameId: game.gameId,
      date: game.date,
      matchup: `${game.awayTeam.abbrev} @ ${game.homeTeam.abbrev}`,
      market,
      sideLabel,
      odds,
      modelProb: modelProb > 1 ? modelProb / 100 : modelProb,
      units,
    });
  };

  const activeArena: CbbMarketBacktest = backtest.markets[activeArenaKey];
  const statCategories = useMemo(
    () => ["All", ...featureAnalysis.categoryAblation.map((c) => c.category)],
    [featureAnalysis.categoryAblation]
  );
  const filteredStats = useMemo(
    () =>
      statCatFilter === "All"
        ? featureAnalysis.featureRankings
        : featureAnalysis.featureRankings.filter((r) => r.category === statCatFilter),
    [featureAnalysis.featureRankings, statCatFilter]
  );

  return (
    <div className="cbb-hub">
      {/* Sub-navigation tabs matching NHL */}
      <div className="subtab-bar">
        {(
          [
            { id: "slate", label: "Slate & Best Angles" },
            { id: "snapshot", label: "Snapshot (W-L & Units)" },
            { id: "backtest", label: "5-Year Backtest & Models" },
            { id: "stats", label: "Stat Selection & PORPAGATU" },
          ] as Array<{ id: CbbSubTab; label: string }>
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            id={`cbb-subtab-${t.id}`}
            className={`subtab-btn ${subTab === t.id ? "active" : ""}`}
            onClick={() => setSubTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ======================== TAB 1: SLATE & BEST ANGLES ======================== */}
      {subTab === "slate" && (
        <>
          {/* Date Selector + Conference + Search + Period Switch */}
          <div className="card cbb-controls-card">
            <div className="date-pills-row">
              {predictions.dates.map((d) => (
                <button
                  key={d.date}
                  type="button"
                  className={`date-pill ${selectedDate === d.date ? "active" : ""}`}
                  onClick={() => setSelectedDate(d.date)}
                >
                  {d.label} ({d.count})
                </button>
              ))}
              <button
                type="button"
                className={`date-pill ${selectedDate === "ALL" ? "active" : ""}`}
                onClick={() => setSelectedDate("ALL")}
              >
                All {predictions.dates.length} Days ({predictions.games.length})
              </button>
            </div>

            <div className="cbb-filter-strip">
              <div className="cbb-period-switch" role="group" aria-label="Full Game or 1st Half">
                <button
                  type="button"
                  className={`cbb-period-btn ${globalPeriod === "fg" ? "active" : ""}`}
                  onClick={() => {
                    setGlobalPeriod("fg");
                    setCardPeriods({});
                  }}
                >
                  Full Game
                </button>
                <button
                  type="button"
                  className={`cbb-period-btn ${globalPeriod === "h1" ? "active" : ""}`}
                  onClick={() => {
                    setGlobalPeriod("h1");
                    setCardPeriods({});
                  }}
                >
                  1st Half (1H)
                </button>
              </div>

              <select
                className="cbb-conf-select"
                value={confFilter}
                onChange={(e) => setConfFilter(e.target.value)}
                aria-label="Filter conference"
              >
                <option value="all">All D1 Matchups</option>
                <option value="top25">AP Top 25 Ranked</option>
                <option value="power">Power 5 Conferences</option>
                <option value="SEC">SEC</option>
                <option value="Big Ten">Big Ten</option>
                <option value="Big 12">Big 12</option>
                <option value="ACC">ACC</option>
                <option value="Big East">Big East</option>
                <option value="Mountain West">Mountain West</option>
                <option value="A-10">Atlantic 10</option>
                <option value="WCC">WCC</option>
              </select>

              <input
                type="text"
                className="search-input cbb-search-input"
                placeholder="Search team, conference, or player..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>

          {/* Suggested Plays / Best Angles + SavedFilterBar */}
          <div className="card cbb-suggested-panel">
            <div className="cbb-suggested-head">
              <div>
                <h2 className="section-title">
                  Suggested CBB Plays — {selectedDate === "ALL" ? "All Days" : selectedDate} ({suggestedPlays.length})
                </h2>
                <p className="section-sub">
                  Lineup PORPAGATU-weighted 6-market engine (Full Game + 1st Half · ML, Spread &amp; Totals)
                </p>
              </div>
              <button
                type="button"
                className="btn-outline"
                onClick={() => setShowRules((v) => !v)}
              >
                {showRules ? "Hide Filter Rules" : "Show Filter Rules"}
              </button>
            </div>

            {showRules && (
              <div className="rules-bar">
                <div className="rules-grid">
                  <label className="rule-field">
                    <span>Min Confidence</span>
                    <input
                      type="number"
                      className="rule-input"
                      value={minConfidence}
                      min={40}
                      max={95}
                      onChange={(e) => setMinConfidence(Number(e.target.value) || 0)}
                    />
                  </label>
                  <label className="rule-field">
                    <span>Min Edge (%)</span>
                    <input
                      type="number"
                      step="0.5"
                      className="rule-input"
                      value={minEdge}
                      onChange={(e) => setMinEdge(Number(e.target.value) || 0)}
                    />
                  </label>
                  <label className="rule-field">
                    <span>Min Odds</span>
                    <input
                      type="number"
                      className="rule-input"
                      value={minOdds}
                      onChange={(e) => setMinOdds(Number(e.target.value) || -400)}
                    />
                  </label>
                  <label className="rule-field">
                    <span>Max Odds</span>
                    <input
                      type="number"
                      className="rule-input"
                      value={maxOdds}
                      onChange={(e) => setMaxOdds(Number(e.target.value) || 400)}
                    />
                  </label>

                  <div className="rule-toggles">
                    <button
                      type="button"
                      className={`rule-toggle ${incML ? "active" : ""}`}
                      onClick={() => setIncML((v) => !v)}
                    >
                      Moneyline
                    </button>
                    <button
                      type="button"
                      className={`rule-toggle ${incSpread ? "active" : ""}`}
                      onClick={() => setIncSpread((v) => !v)}
                    >
                      Spread
                    </button>
                    <button
                      type="button"
                      className={`rule-toggle ${incTotal ? "active" : ""}`}
                      onClick={() => setIncTotal((v) => !v)}
                    >
                      Totals
                    </button>
                    <button
                      type="button"
                      className={`rule-toggle ${inc1H ? "active" : ""}`}
                      onClick={() => setInc1H((v) => !v)}
                    >
                      1st Half
                    </button>
                  </div>
                </div>

                <SavedFilterBar
                  scope="cbb"
                  currentConfig={{
                    minConfidence,
                    minEdge,
                    minOdds,
                    maxOdds,
                    incML,
                    incSpread,
                    incTotal,
                    inc1H,
                    confFilter,
                  }}
                  onApplyConfig={applyCbbFilterConfig}
                  onResetDefaults={resetRules}
                  cloudSignedIn={cloudSignedIn}
                />
              </div>
            )}

            {suggestedPlays.length > 0 ? (
              <div className="cbb-suggested-grid">
                {suggestedPlays.map((sp) => {
                  const checked = activeCheckedIds.has(sp.id);
                  const stake = unitSize > 0 ? Math.round(sp.units * unitSize) : null;
                  return (
                    <div key={sp.id} className="cbb-sug-tile">
                      <div className="cbb-sug-top">
                        <span className="cbb-sug-mkt">{sp.badge}</span>
                        <div className="cbb-sug-right">
                          <span className="cbb-grade-pill">
                            {sp.confidence} · {sp.grade}
                          </span>
                          <button
                            type="button"
                            className={`add-play-btn ${checked ? "added" : ""}`}
                            title={parlayMode ? "Add leg to Parlay Builder" : "Track play in My Plays"}
                            onClick={() =>
                              makeToggleHandler(
                                sp.id,
                                sp.game,
                                sp.market,
                                sp.pickLabel,
                                sp.odds,
                                sp.modelProb,
                                sp.units
                              )
                            }
                          >
                            {checked ? "✓" : "+"}
                          </button>
                        </div>
                      </div>
                      <div className="cbb-sug-pick">{sp.pickLabel}</div>
                      <div className="cbb-sug-sub">{sp.subDetail}</div>
                      <div className="cbb-sug-foot">
                        <span className="cbb-edge-pill">+{sp.edgePct.toFixed(1)}% Edge</span>
                        <span className="cbb-units-pill">
                          {sp.units.toFixed(1)}u{stake ? ` · $${stake}` : ""}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="cbb-empty-sug">
                No games on this date pass the current Confidence / Edge / Odds thresholds — loosen filters above or check Saturday&apos;s slate.
              </div>
            )}
          </div>

          {/* ======================== ODDSPHERE-STYLE CBB GAME CARDS ======================== */}
          <div className="cbb-games-grid">
            {dayGames.map((g) => {
              const period = cardPeriods[g.gameId] ?? globalPeriod;
              const isH1 = period === "h1";
              const away = g.awayTeam;
              const home = g.homeTeam;
              const fg = g.fullGame;
              const h1 = g.firstHalf;
              const activeSet = isH1 ? h1 : fg;
              const isDetailsOpen = Boolean(expandedDetails[g.gameId]);
              const isBotOpen = Boolean(expandedBots[g.gameId]);
              const activeDetTab = detailTabByGame[g.gameId] || "lineups";

              const mlId = `cbb-${period}-ml-${g.gameId}`;
              const totId = `cbb-${period}-tot-${g.gameId}`;
              const spId = `cbb-${period}-sp-${g.gameId}`;

              const botSummary = isBotOpen ? buildCbbBotSummary(g) : null;

              return (
                <article key={g.gameId} className="cbb-os-card" id={`cbb-card-${g.gameId}`}>
                  {/* Top Matchup Row (OddsSphere Header) */}
                  <div className="cbb-os-head">
                    <div className="cbb-os-team">
                      {away.logo ? (
                        <img
                          src={away.logo}
                          alt={away.abbrev}
                          className="cbb-os-logo"
                          onError={(e) => {
                            (e.currentTarget as HTMLImageElement).style.display = "none";
                          }}
                        />
                      ) : (
                        <span className="cbb-os-logo-fallback">{away.abbrev}</span>
                      )}
                      <div className="cbb-os-team-text">
                        <div className="cbb-os-abbrev-row">
                          {away.apRank && <span className="cbb-rank-tag">#{away.apRank}</span>}
                          <span className="cbb-os-abbrev">{away.abbrev}</span>
                          {away.record.adjEmRank && (
                            <span className="cbb-em-rank">T#{away.record.adjEmRank}</span>
                          )}
                        </div>
                        <div className="cbb-os-name">{away.name}</div>
                        <div className="cbb-os-rec-mini">
                          {away.record.overall} · {away.record.splitLabel} {away.record.split} · L10 {away.record.last10}
                        </div>
                      </div>
                    </div>

                    <div className="cbb-os-at-col">
                      <span className="cbb-os-at">@</span>
                      {g.actual ? (
                        <div className="cbb-final-pill">
                          FINAL {g.actual.awayScore}–{g.actual.homeScore}
                          {g.actual.h1AwayScore !== null && g.actual.h1HomeScore !== null && (
                            <span> (1H: {g.actual.h1AwayScore}–{g.actual.h1HomeScore})</span>
                          )}
                        </div>
                      ) : (
                        <div className="cbb-time-chip">
                          {g.startTimeEt}
                          {g.neutralSite ? " · Neutral" : ""}
                        </div>
                      )}
                    </div>

                    <div className="cbb-os-team cbb-os-team-right">
                      <div className="cbb-os-team-text cbb-os-team-text-right">
                        <div className="cbb-os-abbrev-row cbb-os-abbrev-row-right">
                          {home.record.adjEmRank && (
                            <span className="cbb-em-rank">T#{home.record.adjEmRank}</span>
                          )}
                          <span className="cbb-os-abbrev">{home.abbrev}</span>
                          {home.apRank && <span className="cbb-rank-tag">#{home.apRank}</span>}
                        </div>
                        <div className="cbb-os-name">{home.name}</div>
                        <div className="cbb-os-rec-mini">
                          {home.record.overall} · {home.record.splitLabel} {home.record.split} · L10 {home.record.last10}
                        </div>
                      </div>
                      {home.logo ? (
                        <img
                          src={home.logo}
                          alt={home.abbrev}
                          className="cbb-os-logo"
                          onError={(e) => {
                            (e.currentTarget as HTMLImageElement).style.display = "none";
                          }}
                        />
                      ) : (
                        <span className="cbb-os-logo-fallback">{home.abbrev}</span>
                      )}
                    </div>
                  </div>

                  {/* Period Toggle + MODEL READS label row */}
                  <div className="cbb-os-subbar">
                    <div className="cbb-card-period-pills">
                      <button
                        type="button"
                        className={`cbb-mini-pill ${!isH1 ? "active" : ""}`}
                        onClick={() => setCardPeriods((p) => ({ ...p, [g.gameId]: "fg" }))}
                      >
                        Full Game
                      </button>
                      <button
                        type="button"
                        className={`cbb-mini-pill ${isH1 ? "active" : ""}`}
                        onClick={() => setCardPeriods((p) => ({ ...p, [g.gameId]: "h1" }))}
                      >
                        1st Half (1H)
                      </button>
                    </div>
                    <span className="cbb-os-reads-label">
                      {isH1 ? "1ST HALF MODEL READS" : "MODEL READS"}
                    </span>
                  </div>

                  {/* 3 Side-by-Side Model Read Tiles (MONEYLINE | TOTAL | SPREAD) */}
                  <div className="cbb-os-reads-grid">
                    {/* Tile 1: MONEYLINE */}
                    <div className={`cbb-read-tile tier-${tierClass(activeSet.moneyline.tier)}`}>
                      <div className="cbb-read-top">
                        <span className="cbb-read-mkt">{isH1 ? "1H MONEYLINE" : "MONEYLINE"}</span>
                        <button
                          type="button"
                          className={`cbb-plus-btn ${activeCheckedIds.has(mlId) ? "added" : ""}`}
                          title={parlayMode ? "Add ML to Parlay" : "Add ML to My Plays"}
                          onClick={() =>
                            makeToggleHandler(
                              mlId,
                              g,
                              isH1 ? "1H Moneyline" : "Moneyline",
                              `${activeSet.moneyline.pickLabel} (${fmtOdds(activeSet.moneyline.pickOdds)})`,
                              activeSet.moneyline.pickOdds,
                              activeSet.moneyline.pickProb,
                              activeSet.moneyline.units ?? 1.0
                            )
                          }
                        >
                          {activeCheckedIds.has(mlId) ? "✓" : "+"}
                        </button>
                      </div>
                      <div className="cbb-read-pick">{activeSet.moneyline.pickLabel}</div>
                      <div className="cbb-read-prob">
                        {activeSet.moneyline.pickProb.toFixed(1)}% model probability
                      </div>
                      <div className={`cbb-tier-pill tier-${tierClass(activeSet.moneyline.tier)}`}>
                        {tierIcon(activeSet.moneyline.tier)} {activeSet.moneyline.tier}
                        {g.actual && (isH1 ? g.actual.h1MlHit !== null : true) && (
                          <span className={`cbb-hit-dot ${(isH1 ? g.actual.h1MlHit : g.actual.fgMlHit) ? "win" : "loss"}`}>
                            {(isH1 ? g.actual.h1MlHit : g.actual.fgMlHit) ? "WIN" : "LOSS"}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Tile 2: TOTAL */}
                    <div className={`cbb-read-tile tier-${tierClass(activeSet.total.tier)}`}>
                      <div className="cbb-read-top">
                        <span className="cbb-read-mkt">{isH1 ? "1H TOTAL" : "TOTAL"}</span>
                        <button
                          type="button"
                          className={`cbb-plus-btn ${activeCheckedIds.has(totId) ? "added" : ""}`}
                          title={parlayMode ? "Add Total to Parlay" : "Add Total to My Plays"}
                          onClick={() =>
                            makeToggleHandler(
                              totId,
                              g,
                              isH1 ? "1H Total" : "Over/Under",
                              `${activeSet.total.pickLabel} (-110)`,
                              -110,
                              activeSet.total.pickProb,
                              activeSet.total.units ?? 1.0
                            )
                          }
                        >
                          {activeCheckedIds.has(totId) ? "✓" : "+"}
                        </button>
                      </div>
                      <div className="cbb-read-pick">{activeSet.total.pickLabel}</div>
                      <div className="cbb-read-prob">
                        {activeSet.total.pickProb.toFixed(1)}% model probability
                      </div>
                      <div className={`cbb-tier-pill tier-${tierClass(activeSet.total.tier)}`}>
                        {tierIcon(activeSet.total.tier)} {activeSet.total.tier}
                        {g.actual && (isH1 ? g.actual.h1TotalHit !== null : g.actual.fgTotalHit !== null) && (
                          <span className={`cbb-hit-dot ${(isH1 ? g.actual.h1TotalHit : g.actual.fgTotalHit) ? "win" : "loss"}`}>
                            {(isH1 ? g.actual.h1TotalHit : g.actual.fgTotalHit) ? "WIN" : "LOSS"}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Tile 3: SPREAD */}
                    <div className={`cbb-read-tile tier-${tierClass(activeSet.spread.tier)}`}>
                      <div className="cbb-read-top">
                        <span className="cbb-read-mkt">{isH1 ? "1H SPREAD" : "SPREAD"}</span>
                        <button
                          type="button"
                          className={`cbb-plus-btn ${activeCheckedIds.has(spId) ? "added" : ""}`}
                          title={parlayMode ? "Add Spread to Parlay" : "Add Spread to My Plays"}
                          onClick={() =>
                            makeToggleHandler(
                              spId,
                              g,
                              isH1 ? "1H Spread" : "Spread",
                              `${activeSet.spread.pickLabel} (-110)`,
                              -110,
                              activeSet.spread.pickProb,
                              activeSet.spread.units ?? 1.0
                            )
                          }
                        >
                          {activeCheckedIds.has(spId) ? "✓" : "+"}
                        </button>
                      </div>
                      <div className="cbb-read-pick">{activeSet.spread.pickLabel}</div>
                      <div className="cbb-read-prob">
                        {activeSet.spread.pickProb.toFixed(1)}% model probability
                      </div>
                      <div className={`cbb-tier-pill tier-${tierClass(activeSet.spread.tier)}`}>
                        {tierIcon(activeSet.spread.tier)} {activeSet.spread.tier}
                        {g.actual && (isH1 ? g.actual.h1SpreadHit !== null : g.actual.fgSpreadHit !== null) && (
                          <span className={`cbb-hit-dot ${(isH1 ? g.actual.h1SpreadHit : g.actual.fgSpreadHit) ? "win" : "loss"}`}>
                            {(isH1 ? g.actual.h1SpreadHit : g.actual.fgSpreadHit) ? "WIN" : "LOSS"}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* BEST ANGLE + PROJECTED SCORE + GRADE EVALUATED AT Banner (OddsSphere Signature!) */}
                  <div className="cbb-os-angle-banner">
                    <div className="cbb-os-angle-left">
                      <div className="cbb-os-angle-kicker">
                        BEST ANGLE · {g.bestAngle.title}
                      </div>
                      <div className="cbb-os-proj-score">
                        <span>{away.abbrev} {activeSet.projAwayScore.toFixed(1)}</span>
                        <span className="cbb-os-dash">—</span>
                        <span>{activeSet.projHomeScore.toFixed(1)} {home.abbrev}</span>
                      </div>
                      <div className="cbb-os-alt-proj">
                        {isH1
                          ? `Full Game Proj: ${away.abbrev} ${fg.projAwayScore.toFixed(1)} – ${fg.projHomeScore.toFixed(1)} ${home.abbrev}`
                          : `1st Half Proj: ${away.abbrev} ${h1.projAwayScore.toFixed(1)} – ${h1.projHomeScore.toFixed(1)} ${home.abbrev}`}
                      </div>
                    </div>
                    <div className="cbb-os-angle-right">
                      <div className="cbb-os-eval-kicker">GRADE EVALUATED AT</div>
                      <div className="cbb-os-eval-line">
                        {g.bestAngle.pickLabel} {fmtOdds(g.bestAngle.odds)} · {g.provider}
                      </div>
                      <div className="cbb-os-eval-gap">
                        Market {g.bestAngle.marketProb.toFixed(1)}% · Model gap{" "}
                        <strong className={g.bestAngle.edgePct >= 0 ? "pos" : "neg"}>
                          {g.bestAngle.edgePct >= 0 ? "+" : ""}
                          {g.bestAngle.edgePct.toFixed(1)} pp
                        </strong>
                      </div>
                    </div>
                  </div>

                  {/* EVIDENCE · LINEUP PORPAGATU & EFFICIENCY TABLE (OddsSphere Style!) */}
                  <div className="cbb-os-evidence">
                    <div className="cbb-os-ev-head">
                      <span>EVIDENCE · LINEUP PORPAGATU &amp; KEY METRICS</span>
                      <div className="cbb-os-ev-cols">
                        <span>{away.abbrev}</span>
                        <span>{home.abbrev}</span>
                      </div>
                    </div>
                    <div className="cbb-os-ev-rows">
                      {g.evidenceStats.slice(0, 5).map((ev) => (
                        <div key={ev.label} className="cbb-os-ev-row">
                          <span className={`cbb-os-ev-label ${ev.isCore ? "core" : ""}`}>
                            {ev.label}
                          </span>
                          <span className={`cbb-os-ev-val ${ev.advantage === "away" ? "adv" : ""}`}>
                            {ev.awayDisplay}
                          </span>
                          <span className={`cbb-os-ev-val ${ev.advantage === "home" ? "adv" : ""}`}>
                            {ev.homeDisplay}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* MARKET & PRICE Strip */}
                  <div className="cbb-os-market-strip">
                    <div className="cbb-os-market-kicker">MARKET &amp; PRICE</div>
                    <div className="cbb-os-market-text">{g.lineMovementText}</div>
                    {(away.missingPorpag > 0 || home.missingPorpag > 0) && (
                      <div className="cbb-os-inj-note">
                        🚑 Lineup Alert:{" "}
                        {away.missingPorpag > 0 && `${away.abbrev} missing -${away.missingPorpag.toFixed(1)} PORPAGATU `}
                        {home.missingPorpag > 0 && `${home.abbrev} missing -${home.missingPorpag.toFixed(1)} PORPAGATU`}
                      </div>
                    )}
                  </div>

                  {/* Action Footer: View Matchup Details + Neon Bot Summary Button */}
                  <div className="card-footer-actions">
                    <button
                      type="button"
                      className="details-toggle-btn"
                      onClick={() =>
                        setExpandedDetails((prev) => ({ ...prev, [g.gameId]: !prev[g.gameId] }))
                      }
                    >
                      {isDetailsOpen ? "Hide Matchup Details ▴" : "View Matchup Details (Lineups, L10 & H2H) ▾"}
                    </button>

                    <button
                      type="button"
                      className={`bot-neon-btn ${isBotOpen ? "open" : ""}`}
                      onClick={() =>
                        setExpandedBots((prev) => ({ ...prev, [g.gameId]: !prev[g.gameId] }))
                      }
                    >
                      <span className="bot-neon-inner">
                        <span className="bot-neon-spark">✦</span>
                        {isBotOpen ? "Hide Bot Summary" : "Bot Summary"}
                      </span>
                    </button>
                  </div>

                  {/* Expanded Neon Bot Summary */}
                  {isBotOpen && botSummary && (
                    <div className="cbb-bot-wrap">
                      <BotSummaryCard summary={botSummary} />
                    </div>
                  )}

                  {/* Expandable NHL-Style Matchup Details (Lineups w/ PORPAGATU, L10, H2H, Full Stats) */}
                  {isDetailsOpen && (
                    <div className="cbb-details-drawer">
                      {/* Records & Betting Splits Strip */}
                      <div className="cbb-splits-grid">
                        {[
                          { label: `${away.abbrev} (${away.conference || "D1"})`, rec: away.record },
                          { label: `${home.abbrev} (${home.conference || "D1"})`, rec: home.record },
                        ].map((side) => (
                          <div key={side.label} className="cbb-split-box">
                            <div className="cbb-split-title">{side.label}</div>
                            <div className="cbb-split-pills">
                              <span>OVR <b>{side.rec.overall}</b></span>
                              <span>{side.rec.splitLabel.toUpperCase()} <b>{side.rec.split}</b></span>
                              <span>L10 <b>{side.rec.last10}</b></span>
                              <span>ATS <b>{side.rec.ats}</b></span>
                              <span>O/U <b>{side.rec.ou}</b></span>
                            </div>
                          </div>
                        ))}
                      </div>

                      {/* Inner Details Tab Switcher */}
                      <div className="cbb-det-tabs">
                        {(
                          [
                            { id: "lineups", label: "Lineups & PORPAGATU" },
                            { id: "last10", label: "Last 10 Games" },
                            { id: "h2h", label: `Head-to-Head (${g.h2h.length})` },
                            { id: "stats", label: "Full Stats Comparison" },
                          ] as const
                        ).map((dt) => (
                          <button
                            key={dt.id}
                            type="button"
                            className={`cbb-det-tab ${activeDetTab === dt.id ? "active" : ""}`}
                            onClick={() =>
                              setDetailTabByGame((prev) => ({ ...prev, [g.gameId]: dt.id }))
                            }
                          >
                            {dt.label}
                          </button>
                        ))}
                      </div>

                      {/* SUB-VIEW A: Projected Starting 5 & Top-8 Rotation w/ PORPAGATU */}
                      {activeDetTab === "lineups" && (
                        <div className="cbb-lineups-grid">
                          {(
                            [
                              { team: away, players: g.lineups.away },
                              { team: home, players: g.lineups.home },
                            ] as Array<{ team: CbbGame["awayTeam"]; players: CbbPlayerCard[] }>
                          ).map(({ team, players }) => (
                            <div key={team.id} className="cbb-lineup-col">
                              <div className="cbb-lineup-col-head">
                                <span>{team.abbrev} Rotation</span>
                                <span className="cbb-lineup-prpg-total">
                                  S5: <b>{team.s5Porpag.toFixed(2)}</b> · Top-8: <b>{team.top8Porpag.toFixed(2)}</b> PRPG
                                </span>
                              </div>
                              <div className="cbb-player-list">
                                {players.length === 0 ? (
                                  <div className="cbb-empty-small">Lineup stats syncing...</div>
                                ) : (
                                  players.map((pl) => (
                                    <div
                                      key={pl.athleteId}
                                      className={`cbb-player-row ${pl.injuryStatus === "OUT" ? "is-out" : ""}`}
                                    >
                                      <div className="cbb-pl-left">
                                        {pl.headshot ? (
                                          <img
                                            src={pl.headshot}
                                            alt={pl.name}
                                            className="cbb-pl-img"
                                            onError={(e) => {
                                              (e.currentTarget as HTMLImageElement).style.display = "none";
                                            }}
                                          />
                                        ) : null}
                                        <div>
                                          <div className="cbb-pl-name-row">
                                            {pl.starter && <span className="cbb-s5-tag">S5</span>}
                                            <span className="cbb-pl-name">{pl.name}</span>
                                            <span className="cbb-pl-pos">{pl.position}</span>
                                            {pl.injuryStatus && (
                                              <span className={`cbb-inj-badge ${pl.injuryStatus.toLowerCase()}`}>
                                                {pl.injuryStatus}
                                              </span>
                                            )}
                                          </div>
                                          <div className="cbb-pl-meta">
                                            {pl.ppg.toFixed(1)} PPG · {pl.rpg.toFixed(1)} REB · {pl.apg.toFixed(1)} AST ·{" "}
                                            {pl.minPg.toFixed(0)}m · USG {pl.usage.toFixed(0)}% · ORtg {pl.ortg.toFixed(0)}
                                          </div>
                                        </div>
                                      </div>
                                      <div className="cbb-pl-right">
                                        <span className={`cbb-prpg-badge ${porpagTone(pl.porpag)}`}>
                                          {pl.porpag.toFixed(1)} PRPG
                                        </span>
                                        <span className="cbb-dprpg-sub">D {pl.dPorpag.toFixed(1)}</span>
                                      </div>
                                    </div>
                                  ))
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* SUB-VIEW B: Last 10 Games Overall */}
                      {activeDetTab === "last10" && (
                        <div className="cbb-l10-grid">
                          {[
                            { team: away, logs: g.awayLast10 },
                            { team: home, logs: g.homeLast10 },
                          ].map(({ team, logs }) => (
                            <div key={team.id} className="cbb-l10-col">
                              <div className="cbb-lineup-col-head">
                                <span>{team.name} — Last {logs.length}</span>
                                <span>ATS {team.record.ats} · O/U {team.record.ou}</span>
                              </div>
                              <table className="cbb-mini-table">
                                <thead>
                                  <tr>
                                    <th>Date</th>
                                    <th>Opp</th>
                                    <th>Score</th>
                                    <th>1H</th>
                                    <th>ATS</th>
                                    <th>O/U</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {logs.map((lg, i) => (
                                    <tr key={`${lg.date}-${i}`}>
                                      <td>{lg.date.slice(5)}</td>
                                      <td>
                                        {lg.isHome ? "vs " : "@ "}
                                        {lg.opponent}
                                      </td>
                                      <td className={lg.won ? "pos" : "neg"}>
                                        {lg.won ? "W" : "L"} {lg.myPts}-{lg.oppPts}
                                      </td>
                                      <td>{lg.h1 || "—"}</td>
                                      <td className={lg.ats === "W" ? "pos" : lg.ats === "L" ? "neg" : ""}>
                                        {lg.ats || "—"}
                                      </td>
                                      <td>{lg.ou || "—"}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* SUB-VIEW C: Head-to-Head History */}
                      {activeDetTab === "h2h" && (
                        <div className="cbb-h2h-wrap">
                          {g.h2h.length === 0 ? (
                            <div className="cbb-empty-small">
                              No prior head-to-head meetings in the 5-year (2022–2027) database.
                            </div>
                          ) : (
                            <table className="cbb-mini-table">
                              <thead>
                                <tr>
                                  <th>Date</th>
                                  <th>Season</th>
                                  <th>Matchup</th>
                                  <th>Final</th>
                                  <th>1st Half</th>
                                </tr>
                              </thead>
                              <tbody>
                                {g.h2h.map((m, idx) => (
                                  <tr key={`${m.date}-${idx}`}>
                                    <td>{m.date}</td>
                                    <td>{m.season}</td>
                                    <td>
                                      {m.awayTeam} @ {m.homeTeam}
                                      {m.neutralSite ? " (N)" : ""}
                                    </td>
                                    <td>
                                      <b>
                                        {m.awayPoints}–{m.homePoints}
                                      </b>{" "}
                                      ({m.homePoints > m.awayPoints ? m.homeTeam : m.awayTeam})
                                    </td>
                                    <td>{m.h1Score || "—"}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      )}

                      {/* SUB-VIEW D: Full 10-Metric Stats Comparison */}
                      {activeDetTab === "stats" && (
                        <div className="cbb-os-ev-rows cbb-full-stats-list">
                          <div className="cbb-os-ev-head">
                            <span>ALL TEAM &amp; LINEUP METRICS</span>
                            <div className="cbb-os-ev-cols">
                              <span>{away.abbrev}</span>
                              <span>{home.abbrev}</span>
                            </div>
                          </div>
                          {g.evidenceStats.map((ev) => (
                            <div key={ev.label} className="cbb-os-ev-row">
                              <span className={`cbb-os-ev-label ${ev.isCore ? "core" : ""}`}>
                                {ev.label}
                              </span>
                              <span className={`cbb-os-ev-val ${ev.advantage === "away" ? "adv" : ""}`}>
                                {ev.awayDisplay}
                              </span>
                              <span className={`cbb-os-ev-val ${ev.advantage === "home" ? "adv" : ""}`}>
                                {ev.homeDisplay}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </>
      )}

      {/* ======================== TAB 2: SNAPSHOT (W-L & UNITS) ======================== */}
      {subTab === "snapshot" && (
        <div className="cbb-analytics-stack">
          <div className="card">
            <h2 className="section-title">Yesterday&apos;s Graded CBB Results ({snapshot.yesterdayDate})</h2>
            <p className="section-sub">
              Strictly pre-game predictions graded across {snapshot.yesterday.games} completed D1 games (Full Game + 1st Half).
            </p>
            <div className="cbb-kpi-grid">
              {[
                { label: "Full Game ML", d: snapshot.yesterday.fgMl },
                { label: "Full Game Spread", d: snapshot.yesterday.fgSpread },
                { label: "Full Game Totals", d: snapshot.yesterday.fgTotal },
                { label: "1st Half ML", d: snapshot.yesterday.h1Ml },
                { label: "1st Half Spread", d: snapshot.yesterday.h1Spread },
                { label: "1st Half Totals", d: snapshot.yesterday.h1Total },
              ].map((item) => (
                <div key={item.label} className="cbb-kpi-box">
                  <div className="cbb-kpi-lbl">{item.label}</div>
                  <div className="cbb-kpi-val">
                    {item.d.wins}-{item.d.losses}
                  </div>
                  <div className={`cbb-kpi-sub ${item.d.winPct >= 52.4 ? "pos" : ""}`}>
                    {item.d.winPct.toFixed(1)}% hit rate
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <h2 className="section-title">5-Year Walk-Forward Out-of-Sample Summary ({backtest.testSeasons.join(", ")})</h2>
            <p className="section-sub">
              Separate winning architecture trained strictly out-of-sample across {backtest.totalGamesDataset.toLocaleString()} D1 games.
            </p>
            <div className="cbb-kpi-grid">
              {(Object.values(backtest.markets) as CbbMarketBacktest[]).map((mk) => (
                <div key={mk.marketKey} className="cbb-kpi-box">
                  <div className="cbb-kpi-lbl">{mk.marketLabel}</div>
                  <div className="cbb-kpi-val">
                    {mk.task === "classification"
                      ? `${mk.winner.accuracy?.toFixed(1)}% Acc`
                      : `${mk.winner.mae?.toFixed(2)} MAE`}
                  </div>
                  <div className="cbb-kpi-sub">
                    Winner: <b>{mk.winner.name}</b>
                  </div>
                  {mk.winner.betting && (
                    <div className={`cbb-kpi-sub ${mk.winner.betting.strong.roiPct > 0 ? "pos" : ""}`}>
                      Strong ({mk.winner.betting.strongThreshold}): {mk.winner.betting.strong.wins}-
                      {mk.winner.betting.strong.losses} ({mk.winner.betting.strong.winPct.toFixed(1)}%)
                    </div>
                  )}
                  {mk.winner.roi && (
                    <div className={`cbb-kpi-sub ${mk.winner.roi.roiPct > 0 ? "pos" : ""}`}>
                      +3% Edge ML: {mk.winner.roi.wins}-{mk.winner.roi.losses} (ROI {mk.winner.roi.roiPct >= 0 ? "+" : ""}
                      {mk.winner.roi.roiPct.toFixed(1)}%)
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ======================== TAB 3: 5-YEAR BACKTEST & MODEL ARENA ======================== */}
      {subTab === "backtest" && (
        <div className="cbb-analytics-stack">
          <div className="card">
            <h2 className="section-title">6-Market Model Arena — Best Model Architecture Per Market</h2>
            <p className="section-sub">
              We tested separate model families independently for Moneyline, Spread, and Totals across both Full Game and 1st Half ({backtest.totalGamesDataset.toLocaleString()} D1 games, zero lookahead).
            </p>
            <div className="cbb-arena-pills">
              {(Object.keys(backtest.markets) as Array<keyof CbbBacktestPayload["markets"]>).map((k) => (
                <button
                  key={k}
                  type="button"
                  className={`date-pill ${activeArenaKey === k ? "active" : ""}`}
                  onClick={() => setActiveArenaKey(k)}
                >
                  {backtest.markets[k].marketLabel}
                </button>
              ))}
            </div>

            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Model Family</th>
                    {activeArena.task === "classification" ? (
                      <>
                        <th>Log-Loss</th>
                        <th>Brier</th>
                        <th>Accuracy</th>
                        <th>ROC AUC</th>
                        <th>+3% Edge ML ROI</th>
                      </>
                    ) : (
                      <>
                        <th>MAE (pts)</th>
                        <th>RMSE (pts)</th>
                        <th>All Games ATS/OU</th>
                        <th>Strong Edge ATS/OU</th>
                        <th>Strong ROI</th>
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {activeArena.arena.map((m, idx) => (
                    <tr key={m.key} className={idx === 0 ? "cbb-winner-row" : ""}>
                      <td>{idx === 0 ? "🏆 #1" : `#${idx + 1}`}</td>
                      <td>
                        <b>{m.name}</b>
                      </td>
                      {activeArena.task === "classification" ? (
                        <>
                          <td>{m.logLoss?.toFixed(5)}</td>
                          <td>{m.brier?.toFixed(5)}</td>
                          <td>{m.accuracy?.toFixed(2)}%</td>
                          <td>{m.auc?.toFixed(4)}</td>
                          <td className={(m.roi?.roiPct ?? 0) > 0 ? "pos" : ""}>
                            {m.roi
                              ? `${m.roi.wins}-${m.roi.losses} (${m.roi.roiPct >= 0 ? "+" : ""}${m.roi.roiPct.toFixed(1)}%)`
                              : "—"}
                          </td>
                        </>
                      ) : (
                        <>
                          <td>{m.mae?.toFixed(3)}</td>
                          <td>{m.rmse?.toFixed(3)}</td>
                          <td>
                            {m.betting
                              ? `${m.betting.all.winPct.toFixed(1)}% (${m.betting.all.wins}-${m.betting.all.losses})`
                              : "—"}
                          </td>
                          <td>
                            {m.betting
                              ? `${m.betting.strong.winPct.toFixed(1)}% (${m.betting.strong.wins}-${m.betting.strong.losses})`
                              : "—"}
                          </td>
                          <td className={(m.betting?.strong.roiPct ?? 0) > 0 ? "pos" : ""}>
                            {m.betting
                              ? `${m.betting.strong.roiPct >= 0 ? "+" : ""}${m.betting.strong.roiPct.toFixed(1)}%`
                              : "—"}
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <h3 className="cbb-sub-heading">Season-by-Season Walk-Forward Breakdown ({activeArena.winner.name})</h3>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Season</th>
                    <th>Games</th>
                    {activeArena.task === "classification" ? (
                      <>
                        <th>Log-Loss</th>
                        <th>Accuracy</th>
                        <th>AUC</th>
                      </>
                    ) : (
                      <>
                        <th>MAE (pts)</th>
                        <th>RMSE (pts)</th>
                        <th>Strong Edge Hit %</th>
                        <th>Strong Units</th>
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {activeArena.bySeason.map((s) => (
                    <tr key={s.season}>
                      <td><b>{s.season}</b></td>
                      <td>{s.games.toLocaleString()}</td>
                      {activeArena.task === "classification" ? (
                        <>
                          <td>{s.logLoss?.toFixed(5)}</td>
                          <td>{s.accuracy?.toFixed(2)}%</td>
                          <td>{s.auc?.toFixed(4)}</td>
                        </>
                      ) : (
                        <>
                          <td>{s.mae?.toFixed(3)}</td>
                          <td>{s.rmse?.toFixed(3)}</td>
                          <td>
                            {s.betting
                              ? `${s.betting.strong.winPct.toFixed(1)}% (${s.betting.strong.wins}-${s.betting.strong.losses})`
                              : "—"}
                          </td>
                          <td className={(s.betting?.strong.units ?? 0) > 0 ? "pos" : "neg"}>
                            {s.betting
                              ? `${s.betting.strong.units >= 0 ? "+" : ""}${s.betting.strong.units.toFixed(1)}u`
                              : "—"}
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ======================== TAB 4: STAT SELECTION & PORPAGATU ======================== */}
      {subTab === "stats" && (
        <div className="cbb-analytics-stack">
          <div className="card">
            <h2 className="section-title">Category Ablation — Which Stat Groups Matter Most?</h2>
            <p className="section-sub">
              Evaluated across {featureAnalysis.gamesEvaluated.toLocaleString()} out-of-sample D1 games ({featureAnalysis.testSeasons.join(", ")}). Higher ML Gain (milli-nats) &amp; MAE Gain (pts) = stronger predictive signal.
            </p>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Category</th>
                    <th>Stats</th>
                    <th>Standalone ML Gain</th>
                    <th>ML AUC</th>
                    <th>Unique ML Gain</th>
                    <th>Spread MAE Gain</th>
                    <th>Total MAE Gain</th>
                  </tr>
                </thead>
                <tbody>
                  {featureAnalysis.categoryAblation.map((c) => (
                    <tr
                      key={c.category}
                      className={c.category === "Lineup & Player PORPAGATU" ? "cbb-winner-row" : ""}
                    >
                      <td>
                        <b>{c.category}</b>
                        {c.category === "Lineup & Player PORPAGATU" && (
                          <span className="cbb-core-chip">CORE</span>
                        )}
                      </td>
                      <td>{c.featureCount}</td>
                      <td className="pos">+{c.standaloneMlGainMN.toFixed(1)} mN</td>
                      <td>{c.standaloneAuc.toFixed(4)}</td>
                      <td className={c.uniqueMlGainMN > 0 ? "pos" : ""}>
                        {c.uniqueMlGainMN >= 0 ? "+" : ""}
                        {c.uniqueMlGainMN.toFixed(2)} mN
                      </td>
                      <td className="pos">+{c.standaloneSpreadMaeGain.toFixed(3)} pts</td>
                      <td className="pos">+{c.standaloneTotalMaeGain.toFixed(3)} pts</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="cbb-suggested-head">
              <div>
                <h2 className="section-title">Individual Stat Rankings ({filteredStats.length} Metrics)</h2>
                <p className="section-sub">
                  Lineup PORPAGATU, Opponent-Adjusted Efficiency, Four Factors, 1H Splits, and Form ranked by 5-year out-of-sample gain.
                </p>
              </div>
              <div className="cbb-arena-pills">
                {statCategories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className={`date-pill ${statCatFilter === cat ? "active" : ""}`}
                    onClick={() => setStatCatFilter(cat)}
                  >
                    {cat}
                  </button>
                ))}
              </div>
            </div>

            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Stat / Metric</th>
                    <th>Category</th>
                    <th>Primary Market</th>
                    <th>ML Gain</th>
                    <th>Spread Gain</th>
                    <th>Total Gain</th>
                    <th>LGBM Share</th>
                    <th>Pos. Seasons</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredStats.map((r) => (
                    <tr key={r.feature} className={r.lineupCore ? "cbb-porpag-row" : ""}>
                      <td>#{r.rank}</td>
                      <td>
                        <b>{r.label}</b>
                        {r.lineupCore && <span className="cbb-core-chip">PORPAGATU</span>}
                      </td>
                      <td>{r.category}</td>
                      <td>{r.primaryMarket}</td>
                      <td className={r.mlGainMN > 0 ? "pos" : ""}>
                        {r.mlGainMN >= 0 ? "+" : ""}
                        {r.mlGainMN.toFixed(1)} mN
                      </td>
                      <td className={r.spreadMaeGain > 0 ? "pos" : ""}>
                        {r.spreadMaeGain >= 0 ? "+" : ""}
                        {r.spreadMaeGain.toFixed(3)}
                      </td>
                      <td className={r.totalMaeGain > 0 ? "pos" : ""}>
                        {r.totalMaeGain >= 0 ? "+" : ""}
                        {r.totalMaeGain.toFixed(3)}
                      </td>
                      <td>{r.lgbImportancePct.toFixed(1)}%</td>
                      <td>
                        {r.seasonsPositive}/{r.totalSeasons}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
