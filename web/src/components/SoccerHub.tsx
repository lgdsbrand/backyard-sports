"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useMemo, useState } from "react";
import { BotSummaryCard, BotSummaryNeonButton } from "./BotSummaryCard";
import { SavedFilterBar } from "./SavedFilterBar";
import { buildSoccerBotSummary } from "@/lib/botSummary";
import type { SinglePlayMarket, TrackedPlay } from "@/lib/canvasCards";
import { useSavedFiltersStore } from "@/lib/savedFilters";
import {
  EURO_LEAGUES,
  EURO_LEAGUE_LABELS,
  fmtAmerican,
  fmtKickoff,
  type EuroDashboardSnapshot,
  type EuroGoalBucket,
  type EuroLeagueKey,
  type EuroLineup,
  type EuroMatchup,
  type EuroPlay,
} from "@/lib/soccerTypes";

type SoccerSubTab = "fixtures" | "trends" | "standings" | "backtest";
type BacktestMarketTab = "winner" | "totals" | "btts";

const LEAGUE_ACCENTS: Record<string, { bg: string; fg: string; border: string }> = {
  UCL: { bg: "#eff6ff", fg: "#1d4ed8", border: "#bfdbfe" },
  UEL: { bg: "#fff7ed", fg: "#c2410c", border: "#fed7aa" },
  EPL: { bg: "#ecfdf5", fg: "#047857", border: "#a7f3d0" },
  LALIGA: { bg: "#fffbeb", fg: "#b45309", border: "#fde68a" },
  SERIEA: { bg: "#f0f9ff", fg: "#0369a1", border: "#bae6fd" },
  BUNDESLIGA: { bg: "#fef2f2", fg: "#b91c1c", border: "#fecaca" },
  LIGUE1: { bg: "#f1f5f9", fg: "#334155", border: "#cbd5e1" },
};

function mapSoccerMarket(rawMarket: string): SinglePlayMarket {
  const u = rawMarket.toUpperCase();
  if (u.includes("BTTS")) return "BTTS";
  if (u.includes("O/U") || u.includes("OVER") || u.includes("UNDER") || u.includes("TOTAL")) {
    return "Over/Under";
  }
  return "1X2";
}

function calcWinProfit(stake: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? stake * (o / 100) : stake * (100 / Math.abs(o));
}

function toPct(val: number | null | undefined): number {
  if (val === null || val === undefined || Number.isNaN(val)) return 0;
  return val <= 1 ? Math.round(val * 1000) / 10 : Math.round(val * 10) / 10;
}

function LeagueBadge({ league }: { league: string }) {
  const c = LEAGUE_ACCENTS[league] || LEAGUE_ACCENTS.LIGUE1;
  return (
    <span
      className="soc-league-badge"
      style={{ background: c.bg, color: c.fg, borderColor: c.border }}
    >
      {league}
    </span>
  );
}

function TeamCrest({
  src,
  name,
  size = 24,
}: {
  src?: string;
  name: string;
  size?: number;
}) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) {
    const abbr = name
      .split(" ")
      .map((w) => w[0])
      .join("")
      .slice(0, 3)
      .toUpperCase();
    return (
      <span
        className="soc-crest-fallback"
        style={{ width: size, height: size, fontSize: Math.max(9, Math.floor(size * 0.36)) }}
      >
        {abbr}
      </span>
    );
  }
  return (
    <img
      src={src}
      alt={name}
      style={{ width: size, height: size, objectFit: "contain", flexShrink: 0 }}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

function Last5Pills({ form }: { form: string[] }) {
  return (
    <span className="soc-form-pills">
      {(form || []).slice(-5).map((r, i) => {
        const cls = r === "W" ? "w" : r === "D" ? "d" : "l";
        return (
          <span key={i} className={`soc-form-dot ${cls}`}>
            {r}
          </span>
        );
      })}
    </span>
  );
}

/* ============================================================================
   Visual Soccer Pitch Starting XI Board
   ============================================================================ */
function SoccerPitchBoard({
  lineup,
  teamName,
  isHome,
}: {
  lineup: EuroLineup;
  teamName: string;
  isHome: boolean;
}) {
  const starters = lineup?.starters || [];
  const formStr = lineup?.formation || "4-3-3";

  let counts = formStr
    .split("-")
    .map((x) => parseInt(x, 10))
    .filter((n) => !Number.isNaN(n) && n > 0);
  if (counts.reduce((a, b) => a + b, 0) !== 10) counts = [4, 3, 3];
  const rowCounts = [1, ...counts];

  const rows: typeof starters[] = [];
  let cursor = 0;
  for (const cnt of rowCounts) {
    rows.push(starters.slice(cursor, cursor + cnt));
    cursor += cnt;
  }
  if (cursor < starters.length && rows.length) {
    rows[rows.length - 1] = rows[rows.length - 1].concat(starters.slice(cursor));
  }
  rows.reverse();

  return (
    <div className="soc-pitch-wrap">
      <div className="soc-pitch-head">
        <strong>{teamName}</strong>
        <div className="soc-pitch-badges">
          <span className="soc-formation-chip">{formStr}</span>
          <span className={`soc-lineup-src ${lineup?.confirmed ? "confirmed" : "proj"}`}>
            {lineup?.source_label || "Projected XI"}
          </span>
        </div>
      </div>

      {starters.length === 0 ? (
        <div className="soc-pitch-field empty">Lineup not yet released</div>
      ) : (
        <>
          <div className="soc-pitch-field">
            <div className="soc-pitch-midline" />
            <div className="soc-pitch-circle" />
            {rows.map((row, rIdx) => (
              <div key={rIdx} className="soc-pitch-row">
                {row.map((p, pIdx) => {
                  const last = (p.name || "").split(" ").slice(-1)[0];
                  return (
                    <div
                      key={`${rIdx}-${pIdx}`}
                      className="soc-pitch-player"
                      title={`${p.name} (${p.position})`}
                    >
                      <span className={`soc-jersey-dot ${isHome ? "home" : "away"}`}>
                        {p.jersey || p.position || "•"}
                      </span>
                      <span className="soc-pitch-name">{last}</span>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>

          <div className="soc-xi-list">
            {starters.map((p, idx) => (
              <div key={idx} className="soc-xi-row">
                <span className="mono soc-xi-num">{p.jersey || "—"}</span>
                <span className="soc-xi-player">{p.name}</span>
                <span className="soc-xi-pos">{p.position}</span>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/* ============================================================================
   Goal Distribution Bar Chart
   ============================================================================ */
function SoccerGoalDistChart({ data }: { data: EuroGoalBucket[] }) {
  const buckets = data || [];
  const maxProb = Math.max(25, ...buckets.map((b) => b.prob));
  return (
    <div style={{ display: "flex", alignItems: "flex-end", gap: "8px", height: "185px", paddingTop: "22px" }}>
      {buckets.map((b) => {
        const isOver = !["0", "1", "2"].includes(b.goals);
        const hPct = Math.max(8, Math.min(100, (b.prob / maxProb) * 100));
        return (
          <div
            key={b.goals}
            style={{
              flex: 1,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              height: "100%",
              justifyContent: "flex-end",
              gap: "6px",
            }}
          >
            <span className="mono" style={{ fontSize: "11px", fontWeight: 800, color: "#0b192c" }}>
              {b.prob.toFixed(0)}%
            </span>
            <div
              style={{
                width: "100%",
                maxWidth: "46px",
                height: `${hPct.toFixed(1)}%`,
                borderRadius: "6px 6px 2px 2px",
                background: isOver
                  ? "linear-gradient(180deg, #10b981 0%, #059669 100%)"
                  : "linear-gradient(180deg, #3b82f6 0%, #0057b8 100%)",
              }}
            />
            <span className="mono" style={{ fontSize: "11px", fontWeight: 700, color: "#475569" }}>
              {b.goals}G
            </span>
          </div>
        );
      })}
    </div>
  );
}

/* ============================================================================
   Soccer Match Deep-Dive Modal (Pitch XI, Goal Dist, Scorelines, Scouting)
   ============================================================================ */
function SoccerMatchModal({
  match,
  onClose,
  activeCheckedIds,
  onTogglePlay,
}: {
  match: EuroMatchup;
  onClose: () => void;
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
}) {
  const [tab, setTab] = useState<"overview" | "lineups" | "profiles">("overview");
  const pred = match.prediction;
  const matchupStr = `${match.home_team} vs ${match.away_team}`;
  const dateStr = (match.kickoff || "").slice(0, 10) || "Upcoming";

  const quickSideBtn = (
    id: string,
    market: SinglePlayMarket,
    sideLabel: string,
    odds: number | null | undefined,
    modelProb: number | null
  ) => {
    const added = activeCheckedIds.has(id);
    return (
      <button
        key={id}
        type="button"
        className={`quick-bet-btn ${added ? "added" : ""}`}
        onClick={() =>
          onTogglePlay({
            id,
            sport: "SOCCER",
            gameId: match.event_id,
            date: dateStr,
            matchup: matchupStr,
            market,
            sideLabel,
            odds: odds ?? null,
            modelProb,
            units: 1.0,
          })
        }
      >
        <span>
          {sideLabel}{" "}
          <span style={{ color: "#64748b" }}>{fmtAmerican(odds)}</span>
        </span>
        <span className="plus-icon">{added ? "✓" : "+"}</span>
      </button>
    );
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`${matchupStr} Match Analysis`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="pp-modal-card">
        <div className="pp-modal-header">
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <LeagueBadge league={match.league} />
              <span className="mono" style={{ fontSize: "11.5px", color: "#64748b" }}>
                {fmtKickoff(match.kickoff)} {match.venue ? `· ${match.venue}` : ""}
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              <TeamCrest src={match.home_logo} name={match.home_team} size={28} />
              <h3 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: "19px" }}>
                {match.home_team}
              </h3>
              <span style={{ color: "#64748b", fontWeight: 700 }}>vs</span>
              <h3 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: "19px" }}>
                {match.away_team}
              </h3>
              <TeamCrest src={match.away_logo} name={match.away_team} size={28} />
            </div>
          </div>
          <button type="button" className="modal-close-btn" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        <div className="pp-modal-nav">
          <button
            type="button"
            className={tab === "overview" ? "active" : ""}
            onClick={() => setTab("overview")}
          >
            Goals, Scorelines &amp; Odds
          </button>
          <button
            type="button"
            className={tab === "lineups" ? "active" : ""}
            onClick={() => setTab("lineups")}
          >
            Starting XI Pitch Formations
          </button>
          <button
            type="button"
            className={tab === "profiles" ? "active" : ""}
            onClick={() => setTab("profiles")}
          >
            Team Splits &amp; Stakes
          </button>
        </div>

        <div className="pp-modal-body">
          {tab === "overview" && (
            <>
              {/* 1X2 Prob Strip */}
              <div className="soc-prob-trio">
                <div className="soc-prob-box">
                  <span>{match.home_team} Win</span>
                  <strong className="mono">{toPct(pred.home_win_prob).toFixed(1)}%</strong>
                  <small>xG {pred.expected_home_goals.toFixed(2)}</small>
                </div>
                <div className="soc-prob-box draw">
                  <span>Draw</span>
                  <strong className="mono">{toPct(pred.draw_prob).toFixed(1)}%</strong>
                  <small>Proj Total {pred.expected_total_goals.toFixed(2)}</small>
                </div>
                <div className="soc-prob-box">
                  <span>{match.away_team} Win</span>
                  <strong className="mono">{toPct(pred.away_win_prob).toFixed(1)}%</strong>
                  <small>xG {pred.expected_away_goals.toFixed(2)}</small>
                </div>
              </div>

              {/* Expanded Bot Summary with Weather, Starting XI, Injuries & Rest */}
              <BotSummaryCard summary={buildSoccerBotSummary(match)} defaultExpanded />

              {/* Quick + Bet Buttons */}
              <div className="soc-quick-grid-modal">
                {quickSideBtn(
                  `soc-${match.event_id}-home`,
                  "1X2",
                  `${match.home_team} Win`,
                  match.vegas?.home_ml,
                  toPct(pred.home_win_prob)
                )}
                {quickSideBtn(
                  `soc-${match.event_id}-draw`,
                  "1X2",
                  "Draw",
                  match.vegas?.draw_ml,
                  toPct(pred.draw_prob)
                )}
                {quickSideBtn(
                  `soc-${match.event_id}-away`,
                  "1X2",
                  `${match.away_team} Win`,
                  match.vegas?.away_ml,
                  toPct(pred.away_win_prob)
                )}
                {quickSideBtn(
                  `soc-${match.event_id}-o25`,
                  "Over/Under",
                  `Over ${match.vegas?.ou_line ?? 2.5} Goals`,
                  match.vegas?.over_ml,
                  toPct(pred.over_25_prob)
                )}
                {quickSideBtn(
                  `soc-${match.event_id}-u25`,
                  "Over/Under",
                  `Under ${match.vegas?.ou_line ?? 2.5} Goals`,
                  match.vegas?.under_ml,
                  Math.round((100 - toPct(pred.over_25_prob)) * 10) / 10
                )}
                {quickSideBtn(
                  `soc-${match.event_id}-btts`,
                  "BTTS",
                  "BTTS Yes",
                  null,
                  toPct(pred.btts_prob)
                )}
              </div>

              <div className="soc-two-col-modal">
                <div className="soc-sub-card">
                  <div className="soc-sub-title">Exact Total Goals Distribution</div>
                  <SoccerGoalDistChart data={pred.goal_distribution} />
                  <div className="soc-ou-pills">
                    <span>O1.5: <strong>{toPct(pred.over_15_prob).toFixed(0)}%</strong></span>
                    <span>O2.5: <strong>{toPct(pred.over_25_prob).toFixed(0)}%</strong></span>
                    <span>O3.5: <strong>{toPct(pred.over_35_prob).toFixed(0)}%</strong></span>
                    <span>BTTS: <strong>{toPct(pred.btts_prob).toFixed(0)}%</strong></span>
                  </div>
                </div>

                <div className="soc-sub-card">
                  <div className="soc-sub-title">Top 5 Projected Scorelines</div>
                  <div className="soc-scorelines-list">
                    {(pred.top_scorelines || []).slice(0, 5).map((sc, i) => (
                      <div key={i} className="soc-scoreline-row">
                        <span className="mono soc-score-val">{sc.score}</span>
                        <div className="soc-score-bar-track">
                          <div
                            className="soc-score-bar-fill"
                            style={{ width: `${Math.min(100, sc.prob * 4.5)}%` }}
                          />
                        </div>
                        <span className="mono soc-score-pct">{sc.prob.toFixed(1)}%</span>
                      </div>
                    ))}
                  </div>
                  {match.scouting_brief?.headline && (
                    <div className="soc-scouting-box">
                      <div className="soc-scout-head">{match.scouting_brief.headline}</div>
                      <ul>
                        {(match.scouting_brief.bullets || []).slice(0, 4).map((b, i) => (
                          <li key={i}>{b}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}

          {tab === "lineups" && (
            <div className="soc-two-col-modal">
              <SoccerPitchBoard
                lineup={match.home_lineup}
                teamName={match.home_team}
                isHome={true}
              />
              <SoccerPitchBoard
                lineup={match.away_lineup}
                teamName={match.away_team}
                isHome={false}
              />
            </div>
          )}

          {tab === "profiles" && (
            <div className="soc-two-col-modal">
              {[
                {
                  team: match.home_team,
                  logo: match.home_logo,
                  prof: match.home_profile,
                  stakes: match.home_stakes,
                  side: "Home",
                },
                {
                  team: match.away_team,
                  logo: match.away_logo,
                  prof: match.away_profile,
                  stakes: match.away_stakes,
                  side: "Away",
                },
              ].map((blk) => (
                <div key={blk.side} className="soc-sub-card">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "10px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                      <TeamCrest src={blk.logo} name={blk.team} size={26} />
                      <div>
                        <strong>{blk.team}</strong>
                        <div style={{ fontSize: "11px", color: "#64748b" }}>
                          {blk.side} · Elo {Math.round(blk.prof?.elo || 1500)} · Rank #{blk.prof?.rank ?? "—"}
                        </div>
                      </div>
                    </div>
                    <Last5Pills form={blk.prof?.last5 || []} />
                  </div>

                  {blk.stakes && (
                    <div className="soc-stakes-strip">
                      <span className="soc-stakes-pill">{blk.stakes.stakes_badge || blk.stakes.stakes_level}</span>
                      <span className={`soc-rot-pill rot-${String(blk.stakes.rotation_risk || "Low").toLowerCase()}`}>
                        Rotation Risk: {blk.stakes.rotation_risk}
                      </span>
                    </div>
                  )}

                  {blk.prof && (
                    <div className="soc-profile-rows">
                      <div><span>Overall Record</span><strong className="mono">{blk.prof.overall.record} ({blk.prof.overall.pts} pts)</strong></div>
                      <div><span>Home / Away Split</span><strong className="mono">H {blk.prof.home_record.record} · A {blk.prof.away_record.record}</strong></div>
                      <div><span>Last 5 Avg xG / xGA</span><strong className="mono">{blk.prof.metrics.avg_xg5.toFixed(2)} / {blk.prof.metrics.avg_xga5.toFixed(2)}</strong></div>
                      <div><span>Over 2.5 (L10)</span><strong className="mono">{blk.prof.metrics.o25_10.pct}% ({blk.prof.metrics.o25_10.hits}/{blk.prof.metrics.o25_10.n})</strong></div>
                      <div><span>BTTS (L10)</span><strong className="mono">{blk.prof.metrics.btts_10.pct}% ({blk.prof.metrics.btts_10.hits}/{blk.prof.metrics.btts_10.n})</strong></div>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ============================================================================
   Main SoccerHub Component
   ============================================================================ */
export default function SoccerHub({
  snapshot,
  unitSize,
  activeCheckedIds,
  onTogglePlay,
  cloudSignedIn = false,
}: {
  snapshot: EuroDashboardSnapshot;
  unitSize: number | null;
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  cloudSignedIn?: boolean;
}) {
  const [subTab, setSubTab] = useState<SoccerSubTab>("fixtures");
  const [league, setLeague] = useState<EuroLeagueKey>("ALL");
  const [search, setSearch] = useState<string>("");
  const [trendCat, setTrendCat] = useState<string>("ALL");
  const [standingsLeague, setStandingsLeague] = useState<string>("EPL");
  const [btMarket, setBtMarket] = useState<BacktestMarketTab>("winner");
  const [modalMatch, setModalMatch] = useState<EuroMatchup | null>(null);
  const [openBotIds, setOpenBotIds] = useState<Set<string>>(() => new Set());

  // Soccer Odds / EV / Confidence Filter Rules (auto-restored from Saved Filters)
  const [minProb, setMinProb] = useState<number>(30);
  const [minEdge, setMinEdge] = useState<number>(0);
  const [minOdds, setMinOdds] = useState<number>(-300);
  const [maxOdds, setMaxOdds] = useState<number>(400);
  const [include1X2, setInclude1X2] = useState<boolean>(true);
  const [includeOU, setIncludeOU] = useState<boolean>(true);
  const [includeBTTS, setIncludeBTTS] = useState<boolean>(true);
  const [showSoccerRules, setShowSoccerRules] = useState<boolean>(true);

  const savedStore = useSavedFiltersStore();
  const savedSocDefault = savedStore.defaults["soccer"];
  const savedSocKey = savedSocDefault ? JSON.stringify(savedSocDefault) : "";
  const [appliedSocKey, setAppliedSocKey] = useState<string>("");

  const applySoccerFilterConfig = (cfg: Record<string, unknown>) => {
    if (typeof cfg.league === "string") setLeague(cfg.league as EuroLeagueKey);
    if (typeof cfg.minProb === "number") setMinProb(cfg.minProb);
    if (typeof cfg.minEdge === "number") setMinEdge(cfg.minEdge);
    if (typeof cfg.minOdds === "number") setMinOdds(cfg.minOdds);
    if (typeof cfg.maxOdds === "number") setMaxOdds(cfg.maxOdds);
    if (typeof cfg.include1X2 === "boolean") setInclude1X2(cfg.include1X2);
    if (typeof cfg.includeOU === "boolean") setIncludeOU(cfg.includeOU);
    if (typeof cfg.includeBTTS === "boolean") setIncludeBTTS(cfg.includeBTTS);
  };

  if (savedSocKey && savedSocKey !== appliedSocKey) {
    setAppliedSocKey(savedSocKey);
    applySoccerFilterConfig(savedSocDefault);
  }

  const toggleBotSummary = (eventId: string) => {
    setOpenBotIds((prev) => {
      const next = new Set(prev);
      if (next.has(eventId)) next.delete(eventId);
      else next.add(eventId);
      return next;
    });
  };

  const filteredPlays = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (snapshot.recommended_plays || []).filter((p) => {
      if (league !== "ALL" && p.league !== league) return false;
      const mkt = mapSoccerMarket(p.market);
      if (mkt === "1X2" && !include1X2) return false;
      if (mkt === "Over/Under" && !includeOU) return false;
      if (mkt === "BTTS" && !includeBTTS) return false;
      if (p.model_prob < minProb) return false;
      if (p.edge_pct < minEdge) return false;
      const odds = p.vegas_odds_american ?? p.fair_odds_american;
      if (odds !== null && odds !== undefined) {
        if (odds < minOdds || odds > maxOdds) return false;
      }
      if (q && !`${p.matchup} ${p.selection} ${p.market} ${p.league_name}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [
    snapshot.recommended_plays,
    league,
    include1X2,
    includeOU,
    includeBTTS,
    minProb,
    minEdge,
    minOdds,
    maxOdds,
    search,
  ]);

  const filteredMatchups = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (snapshot.matchups || []).filter((m) => {
      if (league !== "ALL" && m.league !== league) return false;
      if (q && !`${m.home_team} ${m.away_team} ${m.league_name} ${m.league}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [snapshot.matchups, league, search]);

  const trendCategories = useMemo(() => {
    const cats = new Set<string>();
    for (const t of snapshot.trend_radar || []) cats.add(t.category);
    return ["ALL", ...Array.from(cats)];
  }, [snapshot.trend_radar]);

  const filteredTrends = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (snapshot.trend_radar || []).filter((t) => {
      if (league !== "ALL" && t.league !== league) return false;
      if (trendCat !== "ALL" && t.category !== trendCat) return false;
      if (q && !`${t.team} ${t.stat} ${t.detail}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [snapshot.trend_radar, league, trendCat, search]);

  const tableKeys = useMemo(() => Object.keys(snapshot.league_tables || {}), [snapshot.league_tables]);
  const activeStandingsRows = snapshot.league_tables?.[standingsLeague] || [];

  const handleTrackEuroPlay = (p: EuroPlay) => {
    const playId = `soc-${p.event_id}-${p.market}-${p.selection}`.replace(/\s+/g, "_").toLowerCase();
    onTogglePlay({
      id: playId,
      sport: "SOCCER",
      gameId: p.event_id,
      date: (p.kickoff || "").slice(0, 10) || "Upcoming",
      matchup: p.matchup,
      market: mapSoccerMarket(p.market),
      sideLabel: p.selection,
      odds: p.vegas_odds_american ?? p.fair_odds_american ?? null,
      modelProb: p.model_prob,
      units: Math.max(0.5, Math.round((p.units || 1) * 2) / 2),
    });
  };

  return (
    <div className="soc-root">
      {/* Sub-Nav Bar + Summary KPIs */}
      <div className="soc-subnav-bar">
        <div className="pp-subview-pills">
          <button
            id="soc-tab-fixtures"
            type="button"
            className={`pp-subview-btn ${subTab === "fixtures" ? "active" : ""}`}
            onClick={() => setSubTab("fixtures")}
          >
            Fixtures &amp; EV+ Plays
            <span className="pp-count-badge">{snapshot.summary.upcoming_fixtures}</span>
          </button>
          <button
            id="soc-tab-trends"
            type="button"
            className={`pp-subview-btn ${subTab === "trends" ? "active" : ""}`}
            onClick={() => setSubTab("trends")}
          >
            Trend Radar
            <span className="pp-count-badge">{snapshot.trend_radar?.length || 0}</span>
          </button>
          <button
            id="soc-tab-standings"
            type="button"
            className={`pp-subview-btn ${subTab === "standings" ? "active" : ""}`}
            onClick={() => setSubTab("standings")}
          >
            Standings (7 Leagues)
          </button>
          <button
            id="soc-tab-backtest"
            type="button"
            className={`pp-subview-btn ${subTab === "backtest" ? "active" : ""}`}
            onClick={() => setSubTab("backtest")}
          >
            Model Backtest Lab
          </button>
        </div>

        <div className="soc-meta-badges">
          <span>
            <strong>{snapshot.summary.total_historical_matches.toLocaleString()}</strong> Matches Backtested
          </span>
          <span>·</span>
          <span>
            <strong>{snapshot.summary.recommended_plays}</strong> EV+ Plays ({snapshot.summary.strong_plays} Strong)
          </span>
        </div>
      </div>

      {/* League Filter Pills + Search (Fixtures & Trends) */}
      {(subTab === "fixtures" || subTab === "trends") && (
        <div className="panel soc-filter-bar">
          <div className="pp-mkt-pills-wrap">
            {EURO_LEAGUES.map((lg) => (
              <button
                key={lg}
                type="button"
                className={`pp-mkt-pill ${league === lg ? "active" : ""}`}
                onClick={() => setLeague(lg)}
              >
                {lg === "ALL" ? EURO_LEAGUE_LABELS.ALL : EURO_LEAGUE_LABELS[lg] || lg}
              </button>
            ))}
          </div>

          <div className="pp-search-wrap" style={{ maxWidth: "280px" }}>
            <span className="pp-search-icon" aria-hidden="true">⌕</span>
            <input
              type="text"
              className="pp-search-input"
              placeholder="Search teams, fixtures..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
      )}

      {/* ==================== SUB-TAB 1: FIXTURES & EV+ PLAYS ==================== */}
      {subTab === "fixtures" && (
        <>
          {/* Recommended EV+ Plays */}
          <section className="suggested-panel">
            <div className="suggested-head">
              <div>
                <h2 className="panel-title">
                  Soccer Recommended EV+ Plays ({filteredPlays.length})
                </h2>
                <p className="panel-sub">
                  Quarter-Kelly unit sizing comparing best-model probabilities vs. live DraftKings odds · Click <strong>+</strong> to add straight or stack into a Cross-Sport Parlay
                </p>
              </div>
              <button
                type="button"
                className="pill-btn"
                onClick={() => setShowSoccerRules((v) => !v)}
              >
                {showSoccerRules ? "Hide Filter Rules" : "Filter Rules"}
              </button>
            </div>

            {showSoccerRules && (
              <div className="rules-bar">
                <label className="rule-field">
                  Min Prob (%)
                  <input
                    id="soc-rule-min-prob"
                    type="number"
                    min={0}
                    max={95}
                    className="rule-input"
                    value={minProb}
                    onChange={(e) => setMinProb(Number(e.target.value) || 0)}
                  />
                </label>
                <label className="rule-field">
                  Min EV / Edge (%)
                  <input
                    id="soc-rule-min-edge"
                    type="number"
                    step={0.5}
                    min={0}
                    max={30}
                    className="rule-input"
                    value={minEdge}
                    onChange={(e) => setMinEdge(Number(e.target.value) || 0)}
                  />
                </label>
                <label className="rule-field">
                  Min Odds
                  <input
                    id="soc-rule-min-odds"
                    type="number"
                    step={10}
                    className="rule-input"
                    value={minOdds}
                    onChange={(e) => setMinOdds(Number(e.target.value) || -500)}
                  />
                </label>
                <label className="rule-field">
                  Max Odds
                  <input
                    id="soc-rule-max-odds"
                    type="number"
                    step={10}
                    className="rule-input"
                    value={maxOdds}
                    onChange={(e) => setMaxOdds(Number(e.target.value) || 500)}
                  />
                </label>
                <button
                  type="button"
                  className={`pill-btn ${include1X2 ? "active" : ""}`}
                  onClick={() => setInclude1X2((v) => !v)}
                >
                  1X2
                </button>
                <button
                  type="button"
                  className={`pill-btn ${includeOU ? "active" : ""}`}
                  onClick={() => setIncludeOU((v) => !v)}
                >
                  O/U 2.5
                </button>
                <button
                  type="button"
                  className={`pill-btn ${includeBTTS ? "active" : ""}`}
                  onClick={() => setIncludeBTTS((v) => !v)}
                >
                  BTTS
                </button>
                <SavedFilterBar
                  scope="soccer"
                  cloudSignedIn={cloudSignedIn}
                  currentConfig={{
                    league,
                    minProb,
                    minEdge,
                    minOdds,
                    maxOdds,
                    include1X2,
                    includeOU,
                    includeBTTS,
                  }}
                  onApplyConfig={applySoccerFilterConfig}
                  onResetDefaults={() => {
                    setLeague("ALL");
                    setMinProb(30);
                    setMinEdge(0);
                    setMinOdds(-300);
                    setMaxOdds(400);
                    setInclude1X2(true);
                    setIncludeOU(true);
                    setIncludeBTTS(true);
                  }}
                />
              </div>
            )}

            {filteredPlays.length === 0 ? (
              <div style={{ fontSize: "13px", color: "#64748b", padding: "8px 0" }}>
                No EV+ plays match this league/search filter right now.
              </div>
            ) : (
              <div className="suggested-grid">
                {filteredPlays.slice(0, 12).map((p, idx) => {
                  const playId = `soc-${p.event_id}-${p.market}-${p.selection}`
                    .replace(/\s+/g, "_")
                    .toLowerCase();
                  const isAdded = activeCheckedIds.has(playId);
                  const odds = p.vegas_odds_american ?? p.fair_odds_american;
                  const units = Math.max(0.5, Math.round((p.units || 1) * 2) / 2);
                  const stake = unitSize !== null ? units * unitSize : null;
                  const toWin = stake !== null ? calcWinProfit(stake, odds) : calcWinProfit(units, odds);

                  return (
                    <div key={`${playId}-${idx}`} className="suggested-card">
                      <div className="suggested-top">
                        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                          <LeagueBadge league={p.league} />
                          <span className="suggested-market">{p.market}</span>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                          <span className={`grade-pill ${p.tier.toLowerCase().includes("strong") ? "grade-a" : "grade-b"}`}>
                            {p.tier}
                          </span>
                          <button
                            type="button"
                            className={`mini-add-btn ${isAdded ? "added" : ""}`}
                            title={isAdded ? "Remove" : "Add to My Plays / Parlay"}
                            onClick={() => handleTrackEuroPlay(p)}
                          >
                            {isAdded ? "✓" : "+"}
                          </button>
                        </div>
                      </div>

                      <div>
                        <div className="suggested-play">
                          {p.selection}{" "}
                          <span className="mono" style={{ color: "#0057b8" }}>
                            ({fmtAmerican(odds)})
                          </span>
                        </div>
                        <div className="suggested-matchup">
                          {p.matchup} · Model <strong>{p.model_prob.toFixed(1)}%</strong>
                          {p.implied_prob !== null ? ` vs Vegas ${p.implied_prob.toFixed(1)}%` : ""}
                        </div>
                      </div>

                      <div className="suggested-metrics">
                        <span className="edge-badge edge-pos">+{p.edge_pct.toFixed(1)}% Edge</span>
                        <span className="stake-pill">
                          {units.toFixed(1)}u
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

          {/* Upcoming Fixtures Grid */}
          <div className="section-head" style={{ marginTop: "6px", marginBottom: "10px" }}>
            <div>
              <h2 className="section-title">Upcoming Fixtures ({filteredMatchups.length})</h2>
              <p className="section-desc">
                Click any <strong>+</strong> button to add 1X2, O/U 2.5, or BTTS to <strong>My Plays / Parlay Builder</strong>, or open <strong>Pitch XI &amp; Scorelines</strong>.
              </p>
            </div>
          </div>

          <div className="games-grid">
            {filteredMatchups.slice(0, 30).map((m) => {
              const pred = m.prediction;
              const matchupStr = `${m.home_team} vs ${m.away_team}`;
              const dateStr = (m.kickoff || "").slice(0, 10) || "Upcoming";
              const mkBtn = (
                id: string,
                market: SinglePlayMarket,
                sideLabel: string,
                odds: number | null | undefined,
                modelProb: number | null
              ) => {
                const added = activeCheckedIds.has(id);
                return (
                  <button
                    key={id}
                    type="button"
                    className={`quick-bet-btn ${added ? "added" : ""}`}
                    onClick={() =>
                      onTogglePlay({
                        id,
                        sport: "SOCCER",
                        gameId: m.event_id,
                        date: dateStr,
                        matchup: matchupStr,
                        market,
                        sideLabel,
                        odds: odds ?? null,
                        modelProb,
                        units: 1.0,
                      })
                    }
                  >
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {sideLabel} <span style={{ color: "#64748b" }}>{fmtAmerican(odds)}</span>
                    </span>
                    <span className="plus-icon">{added ? "✓" : "+"}</span>
                  </button>
                );
              };

              return (
                <article key={m.event_id} className="game-card soc-match-card">
                  <div className="game-card-head">
                    <div style={{ display: "flex", alignItems: "center", gap: "7px" }}>
                      <LeagueBadge league={m.league} />
                      <span className="mono" style={{ fontSize: "11px", color: "#64748b" }}>
                        {fmtKickoff(m.kickoff)}
                      </span>
                    </div>
                    <span className="mono" style={{ fontSize: "11px", fontWeight: 700, color: "#0d8a55" }}>
                      xG {pred.expected_home_goals.toFixed(2)} – {pred.expected_away_goals.toFixed(2)}
                    </span>
                  </div>

                  <div className="game-card-body">
                    {/* Teams Matchup */}
                    <div className="soc-card-teams">
                      <div className="soc-team-side">
                        <TeamCrest src={m.home_logo} name={m.home_team} size={34} />
                        <div>
                          <div className="soc-team-name">{m.home_team}</div>
                          <div className="soc-team-rec">
                            {m.home_profile?.overall?.record || "—"} · Elo {Math.round(m.home_profile?.elo || 1500)}
                          </div>
                        </div>
                      </div>
                      <span className="soc-vs-pill">VS</span>
                      <div className="soc-team-side right">
                        <div>
                          <div className="soc-team-name">{m.away_team}</div>
                          <div className="soc-team-rec">
                            {m.away_profile?.overall?.record || "—"} · Elo {Math.round(m.away_profile?.elo || 1500)}
                          </div>
                        </div>
                        <TeamCrest src={m.away_logo} name={m.away_team} size={34} />
                      </div>
                    </div>

                    {/* 1X2 Probability Bar */}
                    <div className="soc-1x2-bar-wrap">
                      <div className="soc-1x2-labels">
                        <span>Home <strong>{toPct(pred.home_win_prob).toFixed(1)}%</strong></span>
                        <span>Draw <strong>{toPct(pred.draw_prob).toFixed(1)}%</strong></span>
                        <span>Away <strong>{toPct(pred.away_win_prob).toFixed(1)}%</strong></span>
                      </div>
                      <div className="soc-1x2-bar">
                        <div className="seg-h" style={{ width: `${toPct(pred.home_win_prob)}%` }} />
                        <div className="seg-d" style={{ width: `${toPct(pred.draw_prob)}%` }} />
                        <div className="seg-a" style={{ width: `${toPct(pred.away_win_prob)}%` }} />
                      </div>
                    </div>

                    {/* Key Totals & BTTS Metrics */}
                    <div className="soc-metrics-strip">
                      <span>O2.5: <strong>{toPct(pred.over_25_prob).toFixed(0)}%</strong></span>
                      <span>BTTS: <strong>{toPct(pred.btts_prob).toFixed(0)}%</strong></span>
                      <span>Top Score: <strong className="mono">{pred.top_scorelines?.[0]?.score || "—"}</strong></span>
                      {m.home_stakes?.rotation_risk === "High" || m.away_stakes?.rotation_risk === "High" ? (
                        <span className="soc-rot-flag">Rotation Alert</span>
                      ) : null}
                    </div>

                    {/* Quick + Add Buttons */}
                    <div className="soc-quick-bet-grid">
                      {mkBtn(`soc-${m.event_id}-home`, "1X2", `${m.home_abbr || m.home_team} ML`, m.vegas?.home_ml, toPct(pred.home_win_prob))}
                      {mkBtn(`soc-${m.event_id}-draw`, "1X2", "Draw", m.vegas?.draw_ml, toPct(pred.draw_prob))}
                      {mkBtn(`soc-${m.event_id}-away`, "1X2", `${m.away_abbr || m.away_team} ML`, m.vegas?.away_ml, toPct(pred.away_win_prob))}
                      {mkBtn(`soc-${m.event_id}-o25`, "Over/Under", `Over ${m.vegas?.ou_line ?? 2.5}`, m.vegas?.over_ml, toPct(pred.over_25_prob))}
                      {mkBtn(`soc-${m.event_id}-u25`, "Over/Under", `Under ${m.vegas?.ou_line ?? 2.5}`, m.vegas?.under_ml, Math.round((100 - toPct(pred.over_25_prob)) * 10) / 10)}
                      {mkBtn(`soc-${m.event_id}-btts`, "BTTS", "BTTS Yes", null, toPct(pred.btts_prob))}
                    </div>

                    {(() => {
                      const botSummary = buildSoccerBotSummary(m);
                      const isBotOpen = openBotIds.has(m.event_id);
                      return (
                        <>
                          <div className="details-toggle-row">
                            <span className="mono" style={{ fontSize: "11px", color: "#64748b" }}>
                              {m.home_lineup?.formation
                                ? `XI: ${m.home_lineup.formation} vs ${m.away_lineup?.formation || "TBD"}`
                                : "Formations & Goal Chart"}
                            </span>
                            <div className="card-action-btns">
                              <BotSummaryNeonButton
                                id={`soc-bot-btn-${m.event_id}`}
                                open={isBotOpen}
                                tone={botSummary.verdictTone}
                                alertCount={botSummary.alerts.length}
                                onClick={() => toggleBotSummary(m.event_id)}
                              />
                              <button
                                type="button"
                                className="details-btn"
                                onClick={() => setModalMatch(m)}
                              >
                                Pitch XI, Goal Chart &amp; Details ▸
                              </button>
                            </div>
                          </div>

                          {isBotOpen && <BotSummaryCard summary={botSummary} />}
                        </>
                      );
                    })()}
                  </div>
                </article>
              );
            })}
          </div>

          {/* Recent Completed Results (Also Powers Auto-Grading!) */}
          {(snapshot.recent_results || []).length > 0 && (
            <section className="panel" style={{ marginTop: "8px" }}>
              <h3 className="panel-title" style={{ marginBottom: "10px" }}>
                Recent Completed Soccer Results ({(snapshot.recent_results || []).length})
              </h3>
              <div className="soc-recent-grid">
                {(snapshot.recent_results || []).slice(0, 12).map((r) => (
                  <div key={r.event_id} className="soc-recent-card">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <LeagueBadge league={r.league} />
                      <span className="mono" style={{ fontSize: "10.5px", color: "#64748b" }}>
                        FT · {(r.kickoff || "").slice(0, 10)}
                      </span>
                    </div>
                    <div className="soc-recent-score">
                      <span>{r.home_team}</span>
                      <strong className="mono">
                        {r.home_score ?? "—"} – {r.away_score ?? "—"}
                      </strong>
                      <span>{r.away_team}</span>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}
        </>
      )}

      {/* ==================== SUB-TAB 2: TREND RADAR ==================== */}
      {subTab === "trends" && (
        <section className="panel">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "10px", marginBottom: "14px" }}>
            <div>
              <h2 className="panel-title">European Soccer Trend Radar ({filteredTrends.length})</h2>
              <p className="panel-sub">Active scoring, BTTS, Over 2.5, and form streaks across all 7 competitions</p>
            </div>
            <div className="pp-mkt-pills-wrap">
              {trendCategories.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`pp-mkt-pill ${trendCat === c ? "active" : ""}`}
                  onClick={() => setTrendCat(c)}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          <div className="soc-trends-grid">
            {filteredTrends.map((t, idx) => (
              <div key={`${t.team}-${t.category}-${idx}`} className="soc-trend-card">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <TeamCrest src={t.logo} name={t.team} size={24} />
                    <strong>{t.team}</strong>
                    <LeagueBadge league={t.league} />
                  </div>
                  <span className="soc-trend-cat">{t.category}</span>
                </div>
                <div className="soc-trend-stat">{t.stat}</div>
                <p className="soc-trend-detail">{t.detail}</p>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "auto" }}>
                  <span className="mono" style={{ fontSize: "11px", color: "#64748b" }}>
                    Rec: {t.record} {t.rank ? `· #${t.rank}` : ""}
                  </span>
                  <Last5Pills form={t.last5} />
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ==================== SUB-TAB 3: STANDINGS ==================== */}
      {subTab === "standings" && (
        <section className="panel">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "10px", marginBottom: "14px" }}>
            <div>
              <h2 className="panel-title">
                {EURO_LEAGUE_LABELS[standingsLeague] || standingsLeague} Standings &amp; Goal Splits
              </h2>
              <p className="panel-sub">Live table with Elo rating, Home/Away records, O2.5%, BTTS%, and Last-5 xG</p>
            </div>
            <div className="pp-mkt-pills-wrap">
              {tableKeys.map((k) => (
                <button
                  key={k}
                  type="button"
                  className={`pp-mkt-pill ${standingsLeague === k ? "active" : ""}`}
                  onClick={() => setStandingsLeague(k)}
                >
                  {EURO_LEAGUE_LABELS[k] || k}
                </button>
              ))}
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Club</th>
                  <th className="num">GP</th>
                  <th className="num">W-D-L</th>
                  <th className="num">GD</th>
                  <th className="num">PTS</th>
                  <th>Home / Away</th>
                  <th className="num">Elo</th>
                  <th className="num">O2.5%</th>
                  <th className="num">BTTS%</th>
                  <th className="num">xG5</th>
                  <th>Last 5</th>
                </tr>
              </thead>
              <tbody>
                {activeStandingsRows.map((row) => (
                  <tr key={row.team}>
                    <td className="mono" style={{ fontWeight: 800 }}>{row.rank}</td>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <TeamCrest src={row.logo} name={row.display_name || row.team} size={22} />
                        <strong>{row.display_name || row.team}</strong>
                        {row.zone && row.zone !== "Mid-table" && (
                          <span className="soc-zone-pill">{row.zone}</span>
                        )}
                      </div>
                    </td>
                    <td className="num">{row.played}</td>
                    <td className="num mono">{row.record}</td>
                    <td className="num mono" style={{ color: row.gd >= 0 ? "#0d8a55" : "#b91c1c" }}>
                      {row.gd > 0 ? `+${row.gd}` : row.gd}
                    </td>
                    <td className="num mono" style={{ fontWeight: 800 }}>{row.points}</td>
                    <td className="mono" style={{ fontSize: "11.5px", color: "#475569" }}>
                      H {row.home_record} · A {row.away_record}
                    </td>
                    <td className="num mono">{Math.round(row.elo)}</td>
                    <td className="num mono">{row.o25_pct.toFixed(0)}%</td>
                    <td className="num mono">{row.btts_pct.toFixed(0)}%</td>
                    <td className="num mono">{row.avg_xg5.toFixed(2)}</td>
                    <td><Last5Pills form={row.last5} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ==================== SUB-TAB 4: MODEL BACKTEST LAB ==================== */}
      {subTab === "backtest" && snapshot.backtest && (
        <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
          <section className="panel">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "10px", marginBottom: "14px" }}>
              <div>
                <h2 className="panel-title">
                  Soccer Walk-Forward Model Tournament ({snapshot.backtest.total_dataset_matches.toLocaleString()} Matches)
                </h2>
                <p className="panel-sub">
                  Train: {snapshot.backtest.train_seasons.join(", ")} ({snapshot.backtest.train_matches.toLocaleString()}) → Out-of-Sample Test: {snapshot.backtest.test_seasons.join(", ")} ({snapshot.backtest.test_matches.toLocaleString()})
                </p>
              </div>
              <div className="pp-mkt-pills-wrap">
                {(
                  [
                    ["winner", "1X2 Match Winner"],
                    ["totals", "Over / Under 2.5"],
                    ["btts", "BTTS"],
                  ] as const
                ).map(([k, lbl]) => (
                  <button
                    key={k}
                    type="button"
                    className={`pp-mkt-pill ${btMarket === k ? "active" : ""}`}
                    onClick={() => setBtMarket(k)}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th className="num">Log-Loss</th>
                    <th className="num">Brier</th>
                    <th className="num">Accuracy</th>
                    <th className="num">EV+ Bets</th>
                    <th className="num">Win Rate</th>
                    <th className="num">Profit (u)</th>
                    <th className="num">ROI (5%+ Edge)</th>
                  </tr>
                </thead>
                <tbody>
                  {(snapshot.backtest.leaderboards?.[btMarket] || []).map((row) => (
                    <tr key={row.model_name}>
                      <td>
                        <strong>{row.model_name}</strong>
                        {row.is_baseline && <span className="soc-zone-pill" style={{ marginLeft: "6px" }}>Baseline</span>}
                      </td>
                      <td className="num mono">{row.log_loss.toFixed(4)}</td>
                      <td className="num mono">{row.brier.toFixed(4)}</td>
                      <td className="num mono">{row.accuracy_pct.toFixed(1)}%</td>
                      <td className="num mono">{row.bets}</td>
                      <td className="num mono">{row.win_rate.toFixed(1)}%</td>
                      <td className="num mono" style={{ color: row.profit_units >= 0 ? "#0d8a55" : "#b91c1c", fontWeight: 700 }}>
                        {row.profit_units >= 0 ? "+" : ""}{row.profit_units.toFixed(1)}u
                      </td>
                      <td className="num mono" style={{ color: row.roi_edge5_pct >= 0 ? "#0d8a55" : "#b91c1c", fontWeight: 700 }}>
                        {row.roi_edge5_pct >= 0 ? "+" : ""}{row.roi_edge5_pct.toFixed(1)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <div className="soc-two-col-modal">
            <section className="panel">
              <h3 className="panel-title" style={{ marginBottom: "10px" }}>
                Pure-Stats Feature Importance ({btMarket.toUpperCase()})
              </h3>
              <div className="dvp-bars-list">
                {(snapshot.backtest.feature_importance?.[btMarket] || []).slice(0, 8).map((fi) => (
                  <div key={fi.feature} className="dvp-bar-row">
                    <div className="dvp-bar-main">
                      <div className="dvp-bar-label">{fi.label}</div>
                      <div className="dvp-bar-track">
                        <div
                          className="dvp-bar-fill tone-weak"
                          style={{ width: `${Math.min(100, fi.importance_pct * 3)}%` }}
                        />
                      </div>
                    </div>
                    <span className="mono" style={{ fontWeight: 800, fontSize: "12.5px" }}>
                      {fi.importance_pct.toFixed(1)}%
                    </span>
                  </div>
                ))}
              </div>
            </section>

            <section className="panel">
              <h3 className="panel-title" style={{ marginBottom: "10px" }}>
                League Breakdown (Out-of-Sample)
              </h3>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>League</th>
                      <th className="num">Matches</th>
                      <th className="num">1X2 Acc</th>
                      <th className="num">O2.5%</th>
                      <th className="num">BTTS%</th>
                      <th className="num">Avg G</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(snapshot.backtest.league_breakdown || []).map((lb) => (
                      <tr key={lb.league}>
                        <td><LeagueBadge league={lb.league} /></td>
                        <td className="num mono">{lb.matches}</td>
                        <td className="num mono">{lb.winner_acc.toFixed(1)}%</td>
                        <td className="num mono">{lb.over25_rate.toFixed(1)}%</td>
                        <td className="num mono">{lb.btts_rate.toFixed(1)}%</td>
                        <td className="num mono">{lb.avg_goals.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </div>
      )}

      {/* Soccer Match Deep-Dive Modal */}
      {modalMatch && (
        <SoccerMatchModal
          match={modalMatch}
          onClose={() => setModalMatch(null)}
          activeCheckedIds={activeCheckedIds}
          onTogglePlay={onTogglePlay}
        />
      )}
    </div>
  );
}
