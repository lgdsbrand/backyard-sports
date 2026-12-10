"use client";

import React, { useMemo, useState } from "react";
import type { SinglePlayMarket, TrackedPlay } from "@/lib/canvasCards";
import { fmtAmerican, type EuroDashboardSnapshot } from "@/lib/soccerTypes";
import type { PredictionsPayload, SnapshotPayload } from "@/lib/types";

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

export default function AllSportsHub({
  nhlPredictions,
  nhlSnapshot,
  soccerSnapshot,
  unitSize,
  activeCheckedIds,
  onTogglePlay,
  onNavigate,
}: {
  nhlPredictions: PredictionsPayload;
  nhlSnapshot: SnapshotPayload;
  soccerSnapshot: EuroDashboardSnapshot;
  unitSize: number | null;
  activeCheckedIds: Set<string>;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  onNavigate: (sport: "nhl" | "soccer", nhlInitialTab?: "predictions" | "props") => void;
}) {
  const [feedFilter, setFeedFilter] = useState<"ALL" | "NHL" | "SOCCER">("ALL");

  const todayNhlGames = useMemo(
    () => nhlPredictions.games.filter((g) => g.date === nhlPredictions.slateDate && !g.isCompleted),
    [nhlPredictions]
  );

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

    // Top NHL Suggested Plays for today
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
        const ouOdds = g.totals.pick === "OVER" ? g.vegas?.overOdds ?? -110 : g.vegas?.underOdds ?? -110;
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

    // Top Soccer EV+ Plays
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
    if (feedFilter === "ALL") return combinedTopPlays.slice(0, 12);
    return combinedTopPlays.filter((p) => p.sport === feedFilter).slice(0, 12);
  }, [combinedTopPlays, feedFilter]);

  const nhlMl = nhlSnapshot.moneyline;
  const nhlSug = nhlSnapshot.suggestedPlays;

  return (
    <div className="hub-root">
      {/* Multi-Sport Hero Strip */}
      <section className="hub-hero-grid">
        <div className="hub-sport-card nhl" onClick={() => onNavigate("nhl", "predictions")}>
          <div className="hub-sport-top">
            <span className="sport-tag-pill sport-nhl">NHL</span>
            <span className="hub-live-pill">{todayNhlGames.length} Games Today</span>
          </div>
          <h3>NHL Analytics &amp; Player Props</h3>
          <p>
            Walk-forward ML, O/U Totals, BTTS 2+, Starting Goalies, and live DraftKings Player Props with Defense vs Position rankings.
          </p>
          <div className="hub-sport-kpis">
            <div>
              <span>26–27 ML</span>
              <strong className="mono">
                {nhlMl ? `${nhlMl.wins}-${nhlMl.losses} (${nhlMl.netUnits >= 0 ? "+" : ""}${nhlMl.netUnits.toFixed(1)}u)` : "—"}
              </strong>
            </div>
            <div>
              <span>Suggested</span>
              <strong className="mono" style={{ color: "#0d8a55" }}>
                {nhlSug ? `${nhlSug.wins}-${nhlSug.losses} (${nhlSug.netUnits >= 0 ? "+" : ""}${nhlSug.netUnits.toFixed(1)}u)` : "—"}
              </strong>
            </div>
            <div>
              <span>Yesterday</span>
              <strong className="mono">
                {nhlSnapshot.yesterdayRecap.mlWins}-{nhlSnapshot.yesterdayRecap.mlLosses} ML
              </strong>
            </div>
          </div>
          <div className="hub-sport-actions" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="action-btn-primary"
              onClick={() => onNavigate("nhl", "predictions")}
            >
              Open NHL Slate →
            </button>
            <button
              type="button"
              className="action-btn-secondary"
              onClick={() => onNavigate("nhl", "props")}
            >
              NHL Player Props
            </button>
          </div>
        </div>

        <div className="hub-sport-card soccer" onClick={() => onNavigate("soccer")}>
          <div className="hub-sport-top">
            <span className="sport-tag-pill sport-soccer">SOCCER</span>
            <span className="hub-live-pill">
              {soccerSnapshot.summary.upcoming_fixtures} Fixtures · 7 Leagues
            </span>
          </div>
          <h3>European Soccer &amp; Champions League</h3>
          <p>
            UCL, UEL, Premier League, La Liga, Serie A, Bundesliga &amp; Ligue 1 — 1X2, BTTS, O/U 2.5, Pitch XI Formations &amp; EV+ Plays.
          </p>
          <div className="hub-sport-kpis">
            <div>
              <span>Dataset</span>
              <strong className="mono">
                {soccerSnapshot.summary.total_historical_matches.toLocaleString()} Matches
              </strong>
            </div>
            <div>
              <span>EV+ Plays</span>
              <strong className="mono" style={{ color: "#0d8a55" }}>
                {soccerSnapshot.summary.recommended_plays} ({soccerSnapshot.summary.strong_plays} Strong)
              </strong>
            </div>
            <div>
              <span>Trends</span>
              <strong className="mono">{soccerSnapshot.trend_radar?.length || 0} Active</strong>
            </div>
          </div>
          <div className="hub-sport-actions" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="action-btn-primary"
              onClick={() => onNavigate("soccer")}
            >
              Open Soccer Hub →
            </button>
          </div>
        </div>
      </section>

      {/* Cross-Sport Top EV+ Plays Feed */}
      <section className="suggested-panel">
        <div className="suggested-head">
          <div>
            <h2 className="panel-title">Today&apos;s Top Cross-Sport EV+ Plays</h2>
            <p className="panel-sub">
              Highest-edge model plays across <strong>NHL</strong> and <strong>European Soccer</strong> · Turn on <strong>Parlay Builder</strong> in the top bar to combine NHL + Soccer legs into one slip!
            </p>
          </div>
          <div className="pp-mkt-pills-wrap">
            {(
              [
                ["ALL", "All Sports"],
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
                    <span className={`sport-tag-pill sport-${p.sport.toLowerCase()}`}>
                      {p.leagueBadge}
                    </span>
                    <span className="suggested-market">{p.market}</span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                    <span className="grade-pill grade-a">{p.tier}</span>
                    <button
                      type="button"
                      className={`mini-add-btn ${isAdded ? "added" : ""}`}
                      title={isAdded ? "Remove" : "Add to My Plays / Parlay"}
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
      </section>

      {/* Expansion Roadmap Strip */}
      <section className="panel hub-expansion-strip">
        <div>
          <strong>Built to Scale — Backyard Sports Multi-Sport Engine</strong>
          <p style={{ margin: "3px 0 0", fontSize: "12.5px", color: "#475569" }}>
            Modular pipeline architecture (`pipelines/&lt;sport&gt;/`) with unified My Plays, Cross-Sport Parlay Builder, and auto-grading ready for future leagues.
          </p>
        </div>
        <div className="hub-coming-pills">
          <span className="hub-live-dot-pill">● NHL Live</span>
          <span className="hub-live-dot-pill">● Soccer (7 Leagues) Live</span>
          <span className="hub-soon-pill">NBA · Next</span>
          <span className="hub-soon-pill">MLB · Planned</span>
          <span className="hub-soon-pill">NFL · Planned</span>
        </div>
      </section>
    </div>
  );
}
