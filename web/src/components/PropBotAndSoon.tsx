"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useMemo, useState } from "react";
import { NbaPropBot } from "./NbaPropBot";
import { SavedFilterBar } from "./SavedFilterBar";
import type { TrackedPlay } from "@/lib/canvasCards";
import type { NbaPropsPayload } from "@/lib/nbaPropsTypes";
import { useSavedFiltersStore } from "@/lib/savedFilters";
import type { PlayerPropRow, PlayerPropsPayload } from "@/lib/types";

export type UpcomingSportKey =
  | "nfl"
  | "nba"
  | "mlb"
  | "cfb"
  | "cbb"
  | "golf"
  | "ufc"
  | "tennis";

interface SportRoadmap {
  key: UpcomingSportKey;
  badge: string;
  title: string;
  subtitle: string;
  accent: string;
  markets: string[];
  models: string[];
  dataSources: string[];
}

const SPORT_ROADMAPS: Record<UpcomingSportKey, SportRoadmap> = {
  nfl: {
    key: "nfl",
    badge: "NFL",
    title: "NFL Analytics & Player Props",
    subtitle: "EPA/play, weather-adjusted totals, QB/WR matchup projections & Sunday slate edge finder",
    accent: "#1d4ed8",
    markets: ["Moneyline & Spread", "Over/Under Totals", "Passing / Rushing / Receiving Props", "Anytime TD Scorer", "Team Totals"],
    models: ["Walk-Forward EPA/Play + DVOA Elo Ensemble", "Pace & Weather-Adjusted Totals Model", "Target-Share & Air-Yards Prop Model"],
    dataSources: ["nflverse Play-by-Play", "ESPN DraftKings Live Odds & Injuries", "Weather & Stadium Roof Feed"],
  },
  nba: {
    key: "nba",
    badge: "NBA",
    title: "NBA Analytics & Player Props",
    subtitle: "Rest/B2B adjusted net rating, pace-driven totals, Defense vs Position & Points/Rebounds/Assists props",
    accent: "#ea580c",
    markets: ["Moneyline & Spread", "Game Totals", "Points / Rebounds / Assists / 3PM", "PRA Combos", "Double-Double"],
    models: ["Pace & Four-Factors Walk-Forward Ensemble", "Usage-Boost Injury Redistribution Engine", "Opponent DvP Positional Prop Projector"],
    dataSources: ["Official NBA Stats Game Logs", "ESPN DraftKings Live Lines & Lineups", "Daily Injury & Rest Tracker"],
  },
  mlb: {
    key: "mlb",
    badge: "MLB",
    title: "MLB Analytics & Pitcher / Batter Props",
    subtitle: "Starting pitcher Stuff+/FIP matchups, bullpen fatigue, park factors, Strikeouts & Total Bases props",
    accent: "#0d8a55",
    markets: ["Moneyline & Run Line (-1.5)", "First 5 Innings (F5)", "Over/Under Totals", "Pitcher Strikeouts (Ks)", "Hits / Total Bases / HR"],
    models: ["SP FIP + xwOBA Lineup Matchup Model", "Ballpark & Wind-Adjusted Totals Model", "Pitcher K-Rate vs Lineup Whiff% Engine"],
    dataSources: ["MLB Stats API & Statcast", "ESPN DraftKings Odds & Weather", "Confirmed Lineups & Bullpen Usage"],
  },
  cfb: {
    key: "cfb",
    badge: "CFB",
    title: "College Football (CFB) Analytics",
    subtitle: "SP+/EPA tempo models, conference strength adjustments, Saturday slate spreads & totals",
    accent: "#b45309",
    markets: ["Spread & Moneyline", "Over/Under Totals", "First Half Lines", "Conference Championship Futures"],
    models: ["Opponent-Adjusted EPA & Success Rate Model", "Home-Field & Altitude Adjustment Engine", "Tempo-Driven Totals Projector"],
    dataSources: ["CollegeFootballData (CFBD) API", "ESPN DraftKings Live Odds", "Depth Chart & Portal Tracker"],
  },
  cbb: {
    key: "cbb",
    badge: "CBB",
    title: "College Basketball (CBB) Analytics",
    subtitle: "Adjusted tempo & offensive/defensive efficiency (AdjO/AdjD), conference tournament & March Madness projections",
    accent: "#0369a1",
    markets: ["Spread & Moneyline", "Over/Under Totals", "First Half Spreads", "Tournament Bracket Odds"],
    models: ["Opponent-Adjusted Efficiency Margin Ensemble", "3PT Variance & Free-Throw Rate Totals Model", "Neutral-Site Tournament Simulator"],
    dataSources: ["BartTorvik / NCAA Box Scores", "ESPN DraftKings Live Odds", "Conference Standings & Travel Splits"],
  },
  golf: {
    key: "golf",
    badge: "GOLF",
    title: "PGA Tour & Major Golf Analytics",
    subtitle: "Strokes Gained (SG:OTT, SG:APP, SG:ARG, SG:Putt), course-fit weights, Top 10/20 & Head-to-Head matchups",
    accent: "#15803d",
    markets: ["Outright Winner", "Top 5 / Top 10 / Top 20", "Make / Miss Cut", "72-Hole & Round Matchups", "First Round Leader"],
    models: ["Course-History + Strokes Gained Simulator", "10,000-Trial Monte Carlo Tournament Engine", "Weather Wave Tee-Time Edge Model"],
    dataSources: ["PGA Tour / DataGolf-Style SG Feeds", "Course Fit & Yardage Profiles", "Live Tournament Odds & Leaderboards"],
  },
  ufc: {
    key: "ufc",
    badge: "UFC",
    title: "UFC & MMA Fight Analytics",
    subtitle: "Striking differentials, takedown accuracy/defense, reach/age curves, Method of Victory & Round Totals",
    accent: "#b91c1c",
    markets: ["Fight Moneyline", "Method of Victory (KO/Sub/Dec)", "Over/Under Rounds", "Fight Goes to Decision"],
    models: ["Walk-Forward Fighter Elo + Style Matchup Model", "Finish-Rate Hazard Survival Model", "Significant Strikes & Takedown Prop Projector"],
    dataSources: ["UFCStats Round-by-Round Data", "ESPN DraftKings Fight Night Odds", "Weigh-In & Camp Intel"],
  },
  tennis: {
    key: "tennis",
    badge: "TENNIS",
    title: "ATP & WTA Tour Tennis Analytics",
    subtitle: "Surface-adjusted Elo (Hard / Clay / Grass), hold & break-point efficiency, Aces & Total Games spreads",
    accent: "#65a30d",
    markets: ["Match Moneyline", "Game & Set Spreads", "Over/Under Total Games", "Player Aces & Break Props", "Tournament Outrights"],
    models: ["Surface-Specific Walk-Forward Elo Engine", "Serve-Hold vs Return-Break Markov Match Simulator", "Fatigue & Court-Speed Totals Model"],
    dataSources: ["ATP & WTA Match Charting Logs", "ESPN DraftKings Live Match Odds", "Court Speed & Outdoor Wind Feed"],
  },
};

export function SportComingSoonView({
  sportKey,
  onJumpToSport,
}: {
  sportKey: UpcomingSportKey;
  onJumpToSport: (target: "hub" | "nhl" | "soccer" | "propbot") => void;
}) {
  const cfg = SPORT_ROADMAPS[sportKey];
  return (
    <div className="soon-root">
      <section className="panel soon-hero-card">
        <div className="soon-hero-top">
          <span
            className="soon-sport-badge"
            style={{ background: cfg.accent }}
          >
            {cfg.badge}
          </span>
          <span className="soon-status-pill">Module Ready · Pipeline Next</span>
        </div>

        <h2 className="soon-title">{cfg.title}</h2>
        <p className="soon-subtitle">{cfg.subtitle}</p>

        <div className="soon-grid">
          <div className="soon-box">
            <h4>Target Markets</h4>
            <ul>
              {cfg.markets.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </div>
          <div className="soon-box">
            <h4>Planned ML Models</h4>
            <ul>
              {cfg.models.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </div>
          <div className="soon-box">
            <h4>Live Data &amp; Odds Feeds</h4>
            <ul>
              {cfg.dataSources.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          </div>
        </div>

        <div className="soon-footer">
          <span className="soon-note">
            Plug-in ready for Backyard Sports&apos; unified <strong>My Plays</strong>, <strong>Cross-Sport Parlay Builder</strong>, and <strong>Auto-Grading</strong> engine.
          </span>
          <div className="soon-actions">
            <button
              type="button"
              className="action-btn-primary"
              onClick={() => onJumpToSport("nhl")}
            >
              Explore Live NHL
            </button>
            <button
              type="button"
              className="action-btn-secondary"
              onClick={() => onJumpToSport("soccer")}
            >
              Explore Live Soccer
            </button>
            <button
              type="button"
              className="action-btn-secondary"
              onClick={() => onJumpToSport("propbot")}
            >
              Open PropBot
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

/* ============================================================================
   LIVE PROPBOT — Automated Cross-Sport Prop Scanner & Instant Parlay Loader
   ============================================================================ */
type BotPreset = "locks" | "value" | "weak_def" | "sog_machine";

function formatAm(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function defTone(rank: number): "weak" | "mid" | "elite" {
  if (rank >= 21) return "weak";
  if (rank >= 11) return "mid";
  return "elite";
}

export function PropBotHub({
  activeCheckedIds,
  onTogglePlay,
  onLoadParlayLegs,
  parlayMode = false,
  cloudSignedIn = false,
  nbaProps = null,
}: {
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  onLoadParlayLegs: (legs: Array<Omit<TrackedPlay, "addedAt" | "status">>) => void;
  parlayMode?: boolean;
  cloudSignedIn?: boolean;
  nbaProps?: NbaPropsPayload | null;
}) {
  const [botSport, setBotSport] = useState<"nba" | "nhl">(nbaProps ? "nba" : "nhl");
  const [payload, setPayload] = useState<PlayerPropsPayload | null>(null);
  const [error, setError] = useState<string>("");

  const [preset, setPreset] = useState<BotPreset>("locks");
  const [minL10, setMinL10] = useState<number>(80);
  const [minChance, setMinChance] = useState<number>(62);
  const [minDefRank, setMinDefRank] = useState<number>(1);
  const [minOdds, setMinOdds] = useState<number>(-350);
  const [parlaySize, setParlaySize] = useState<number>(3);
  const [search, setSearch] = useState<string>("");

  const savedStore = useSavedFiltersStore();
  const savedBotDefault = savedStore.defaults["propbot"];
  const savedBotKey = savedBotDefault ? JSON.stringify(savedBotDefault) : "";
  const [appliedBotKey, setAppliedBotKey] = useState<string>("");

  const applyBotFilterConfig = (cfg: Record<string, unknown>) => {
    if (typeof cfg.preset === "string") setPreset(cfg.preset as BotPreset);
    if (typeof cfg.minL10 === "number") setMinL10(cfg.minL10);
    if (typeof cfg.minChance === "number") setMinChance(cfg.minChance);
    if (typeof cfg.minDefRank === "number") setMinDefRank(cfg.minDefRank);
    if (typeof cfg.minOdds === "number") setMinOdds(cfg.minOdds);
    if (typeof cfg.parlaySize === "number") setParlaySize(cfg.parlaySize);
  };

  if (savedBotKey && savedBotKey !== appliedBotKey) {
    setAppliedBotKey(savedBotKey);
    applyBotFilterConfig(savedBotDefault);
  }

  useEffect(() => {
    if (botSport !== "nhl" || payload) return;
    let alive = true;
    fetch("/data/nhl/player_props.json")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<PlayerPropsPayload>;
      })
      .then((d) => {
        if (alive) setPayload(d);
      })
      .catch((e) => {
        if (alive) setError(e instanceof Error ? e.message : "Failed to load PropBot feed.");
      });
    return () => {
      alive = false;
    };
  }, [botSport, payload]);

  const applyPreset = (p: BotPreset) => {
    setPreset(p);
    if (p === "locks") {
      setMinL10(80);
      setMinChance(62);
      setMinDefRank(1);
      setMinOdds(-350);
    } else if (p === "value") {
      setMinL10(60);
      setMinChance(52);
      setMinDefRank(1);
      setMinOdds(-220);
    } else if (p === "weak_def") {
      setMinL10(70);
      setMinChance(55);
      setMinDefRank(21);
      setMinOdds(-350);
    } else if (p === "sog_machine") {
      setMinL10(75);
      setMinChance(60);
      setMinDefRank(11);
      setMinOdds(-350);
    }
  };

  const botPicks = useMemo(() => {
    if (!payload) return [];
    const today = payload.dates[0];
    const q = search.trim().toLowerCase();

    const rows = payload.props.filter((r) => {
      if (r.date !== today) return false;
      if (!r.hasBookOdds || r.overOdds === null) return false;
      if (r.overOdds < minOdds) return false;
      if ((r.l10.pct ?? 0) < minL10) return false;
      if (r.overChance < minChance) return false;
      if (r.oppDefRank < minDefRank) return false;
      if (preset === "value" && (r.overEdge ?? -99) < 3.0) return false;
      if (preset === "sog_machine" && r.market !== "sog") return false;
      if (q && !`${r.name} ${r.team} ${r.opponent} ${r.marketLabel}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });

    // Rank by composite PropBot Score
    const scoreRow = (r: PlayerPropRow) => {
      const l10 = r.l10.pct ?? 50;
      const szn = r.szn.pct ?? 50;
      const edge = r.overEdge ?? 0;
      const defBonus = r.oppDefRank >= 21 ? 8 : r.oppDefRank >= 11 ? 3 : 0;
      if (preset === "value") return edge * 4 + r.overChance * 0.4 + l10 * 0.25;
      return l10 * 0.45 + r.overChance * 0.35 + szn * 0.15 + edge * 1.4 + defBonus;
    };

    rows.sort((a, b) => scoreRow(b) - scoreRow(a));

    // Keep best 1 prop per player so results aren't cluttered with duplicate alt lines
    const seenPlayers = new Set<number>();
    const deduped: Array<PlayerPropRow & { botScore: number }> = [];
    for (const r of rows) {
      if (seenPlayers.has(r.playerId)) continue;
      seenPlayers.add(r.playerId);
      deduped.push({ ...r, botScore: Math.round(scoreRow(r)) });
      if (deduped.length >= 36) break;
    }
    return deduped;
  }, [payload, preset, minL10, minChance, minDefRank, minOdds, search]);

  const toTrackedPayload = (r: PlayerPropRow): Omit<TrackedPlay, "addedAt" | "status"> => ({
    id: `prop-${r.gameId}-${r.playerId}-${r.market}-${r.line}-over`,
    sport: "NHL",
    gameId: r.gameId,
    date: r.date,
    matchup: r.matchup,
    market: "Player Prop",
    sideLabel: `${r.name} O ${r.line} ${r.marketShort}`,
    odds: r.overOdds,
    modelProb: r.overChance,
    units: 1.0,
  });

  const handleBuildBotParlay = () => {
    const picks = botPicks.slice(0, parlaySize).map(toTrackedPayload);
    if (picks.length >= 2) {
      onLoadParlayLegs(picks);
    }
  };

  const sportSwitcher = (
    <div className="propbot-sport-switcher" role="tablist" aria-label="PropBot Sport">
      <button
        id="propbot-switch-nba"
        type="button"
        role="tab"
        aria-selected={botSport === "nba"}
        className={`propbot-sport-btn ${botSport === "nba" ? "active" : ""}`}
        onClick={() => setBotSport("nba")}
      >
        <span>🏀 NBA PropBot &amp; Cheat Sheet</span>
        {nbaProps && (
          <span className="propbot-sport-badge">
            {nbaProps.props.length} Props · {nbaProps.games.length} Games
          </span>
        )}
      </button>
      <button
        id="propbot-switch-nhl"
        type="button"
        role="tab"
        aria-selected={botSport === "nhl"}
        className={`propbot-sport-btn ${botSport === "nhl" ? "active" : ""}`}
        onClick={() => setBotSport("nhl")}
      >
        <span>🏒 NHL PropBot Scanner</span>
        {payload && (
          <span className="propbot-sport-badge">{payload.totalWithBookOdds} DK Lines</span>
        )}
      </button>
    </div>
  );

  if (botSport === "nba") {
    return (
      <div className="propbot-root">
        {sportSwitcher}
        {nbaProps ? (
          <NbaPropBot
            payload={nbaProps}
            activeCheckedIds={activeCheckedIds}
            parlayMode={parlayMode}
            onTogglePlay={onTogglePlay}
            onLoadParlayLegs={onLoadParlayLegs}
            cloudSignedIn={cloudSignedIn}
          />
        ) : (
          <section className="panel">
            <div className="pp-loading-box">
              NBA PropBot feed is generating. Check back in a moment or switch to NHL PropBot.
            </div>
          </section>
        )}
      </div>
    );
  }

  if (error) {
    return (
      <div className="propbot-root">
        {sportSwitcher}
        <section className="panel">
          <p style={{ color: "#b91c1c", fontSize: "13px" }}>PropBot feed error: {error}</p>
        </section>
      </div>
    );
  }

  if (!payload) {
    return (
      <div className="propbot-root">
        {sportSwitcher}
        <section className="panel">
          <div className="pp-loading-box">Booting NHL PropBot live scanner...</div>
        </section>
      </div>
    );
  }

  return (
    <div className="propbot-root">
      {sportSwitcher}
      {/* PropBot Command Header */}
      <section className="panel propbot-hero">
        <div className="propbot-hero-top">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <span className="propbot-pill">PROPBOT AI</span>
              <span className="sport-tag-pill sport-nhl">NHL LIVE ({payload.totalWithBookOdds} DK Lines)</span>
              <span className="hub-soon-pill">NBA LIVE · NFL &amp; MLB Plug-In Ready</span>
            </div>
            <h2 className="propbot-title">Automated Player Prop Scanner &amp; Parlay Generator</h2>
            <p className="panel-sub">
              Scans today&apos;s live DraftKings lines against L10 hit rates, Model Chance%, EV edge, and Opponent Defense vs Position ranks.
            </p>
          </div>

          <div className="propbot-auto-parlay">
            <select
              className="pp-select"
              value={parlaySize}
              onChange={(e) => setParlaySize(Number(e.target.value))}
              aria-label="Parlay leg count"
            >
              <option value={2}>2-Leg Parlay</option>
              <option value={3}>3-Leg Parlay</option>
              <option value={4}>4-Leg Parlay</option>
            </select>
            <button
              id="btn-propbot-build-parlay"
              type="button"
              className="action-btn-primary"
              disabled={botPicks.length < 2}
              onClick={handleBuildBotParlay}
            >
              ⚡ Load Top {Math.min(parlaySize, botPicks.length)} into Parlay Builder
            </button>
          </div>
        </div>

        {/* Presets */}
        <div className="propbot-presets">
          {(
            [
              ["locks", "🔥 High Hit-Rate Locks (80%+ L10)"],
              ["value", "💎 +EV Value Scanner (+3%+ Edge)"],
              ["weak_def", "🎯 Weak Defense Targets (Def #21–32)"],
              ["sog_machine", "🏒 SOG Volume Machines"],
            ] as const
          ).map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              className={`pp-mkt-pill ${preset === k ? "active" : ""}`}
              onClick={() => applyPreset(k)}
            >
              {lbl}
            </button>
          ))}
        </div>

        {/* Interactive Bot Sliders */}
        <div className="propbot-sliders">
          <label className="propbot-slider-box">
            <span>Min L10 Hit Rate: <strong>{minL10}%</strong></span>
            <input
              type="range"
              min={40}
              max={100}
              step={5}
              value={minL10}
              onChange={(e) => setMinL10(Number(e.target.value))}
            />
          </label>
          <label className="propbot-slider-box">
            <span>Min Model Chance: <strong>{minChance}%</strong></span>
            <input
              type="range"
              min={40}
              max={85}
              step={1}
              value={minChance}
              onChange={(e) => setMinChance(Number(e.target.value))}
            />
          </label>
          <label className="propbot-slider-box">
            <span>Min Opp Def Rank: <strong>#{minDefRank}–#32</strong></span>
            <input
              type="range"
              min={1}
              max={28}
              step={1}
              value={minDefRank}
              onChange={(e) => setMinDefRank(Number(e.target.value))}
            />
          </label>
          <label className="propbot-slider-box">
            <span>Max Juice (Min Odds): <strong>{formatAm(minOdds)}</strong></span>
            <input
              type="range"
              min={-600}
              max={150}
              step={25}
              value={minOdds}
              onChange={(e) => setMinOdds(Number(e.target.value))}
            />
          </label>
          <div className="pp-search-wrap" style={{ minWidth: "180px" }}>
            <span className="pp-search-icon" aria-hidden="true">⌕</span>
            <input
              type="text"
              className="pp-search-input"
              placeholder="Filter player or team..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        <SavedFilterBar
          scope="propbot"
          cloudSignedIn={cloudSignedIn}
          currentConfig={{
            preset,
            minL10,
            minChance,
            minDefRank,
            minOdds,
            parlaySize,
          }}
          onApplyConfig={applyBotFilterConfig}
          onResetDefaults={() => {
            applyPreset("locks");
            setParlaySize(3);
          }}
        />
      </section>

      {/* PropBot Ranked Pick Cards */}
      <div className="pp-results-meta">
        <span>
          PropBot found <strong>{botPicks.length}</strong> qualifying unique player props for today&apos;s slate ({payload.dates[0]})
        </span>
      </div>

      {botPicks.length === 0 ? (
        <section className="panel" style={{ textAlign: "center", padding: "32px", color: "var(--text-muted)" }}>
          No props meet all active PropBot thresholds right now. Lower Min L10%, Min Chance%, or Min Opp Def Rank above.
        </section>
      ) : (
        <div className="propbot-cards-grid">
          {botPicks.map((r, idx) => {
            const pPayload = toTrackedPayload(r);
            const added = activeCheckedIds.has(pPayload.id);
            return (
              <div key={r.id} className="propbot-card">
                <div className="propbot-card-top">
                  <div style={{ display: "flex", alignItems: "center", gap: "9px" }}>
                    <span className="propbot-rank">#{idx + 1}</span>
                    <img
                      src={r.headshot}
                      alt={r.name}
                      className="pp-avatar-img"
                      style={{ width: 38, height: 38 }}
                      loading="lazy"
                    />
                    <div>
                      <div className="pp-player-name">{r.name}</div>
                      <div className="pp-matchup-mini">
                        {r.position} · {r.matchup}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    className={`pp-plus-btn ${added ? "tracked" : ""}`}
                    onClick={() => onTogglePlay(pPayload)}
                    title={added ? "Remove" : "Add to My Plays / Parlay"}
                  >
                    {added ? "✓" : "+"}
                  </button>
                </div>

                <div className="propbot-line-row">
                  <div>
                    <strong className="propbot-prop-txt">
                      Over {r.line} {r.marketLabel}
                    </strong>
                    <div className="propbot-dk-sub">
                      <span className="pp-dk-mini">DK</span> {formatAm(r.overOdds)}
                      {r.overEdge !== null && r.overEdge > 0 && (
                        <span className="pp-edge-mini" style={{ marginLeft: "6px" }}>
                          +{r.overEdge.toFixed(1)}% edge
                        </span>
                      )}
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    <span className={`pp-def-pill tone-${defTone(r.oppDefRank)}`}>
                      Def #{r.oppDefRank}
                    </span>
                    <span className="pp-chance-pill tone-high">
                      {r.overChance.toFixed(1)}%
                    </span>
                  </div>
                </div>

                <div className="propbot-heat-strip">
                  {(
                    [
                      ["L5", r.l5],
                      ["L10", r.l10],
                      ["L20", r.l20],
                      ["H2H", r.h2h],
                      ["SZN", r.szn],
                    ] as const
                  ).map(([lbl, bk]) => (
                    <div key={lbl} className="propbot-heat-cell">
                      <span>{lbl}</span>
                      <strong>{bk.pct !== null ? `${Math.round(bk.pct)}%` : "—"}</strong>
                      <small>{bk.total > 0 ? `${bk.hit}/${bk.total}` : "—"}</small>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
