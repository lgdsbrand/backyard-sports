"use client";

import React, { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import AllSportsHub from "./AllSportsHub";
import DashboardClient, { type NhlTabId } from "./DashboardClient";
import { MyPlaysModal, ParlayBuilderTray } from "./PlayTrackerAndSnapshot";
import SoccerHub from "./SoccerHub";
import {
  autoGradeTrackedPlays,
  type GradingResultsPayload,
} from "@/lib/autoGrade";
import type { ParlayLeg, TrackedPlay } from "@/lib/canvasCards";
import type { EuroDashboardSnapshot } from "@/lib/soccerTypes";
import type {
  BacktestPayload,
  FeatureAnalysisPayload,
  PowerRankingsPayload,
  PredictionsPayload,
  SnapshotPayload,
} from "@/lib/types";

type SportSection = "hub" | "nhl" | "soccer";

interface Props {
  nhlPredictions: PredictionsPayload;
  nhlSnapshot: SnapshotPayload;
  nhlBacktest: BacktestPayload;
  nhlFeatureAnalysis: FeatureAnalysisPayload;
  nhlPowerRankings: PowerRankingsPayload;
  soccerSnapshot: EuroDashboardSnapshot;
}

export default function BackyardSportsApp({
  nhlPredictions,
  nhlSnapshot,
  nhlBacktest,
  nhlFeatureAnalysis,
  nhlPowerRankings,
  soccerSnapshot,
}: Props) {
  const [activeSport, setActiveSport] = useState<SportSection>("hub");
  const [nhlNavState, setNhlNavState] = useState<{ tab: NhlTabId; seq: number }>({
    tab: "predictions",
    seq: 0,
  });

  // Shared Top-Right Blank Unit Size ($) Input
  const unitInputStr = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener("backyard-unit-change", onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener("backyard-unit-change", onStoreChange);
      };
    },
    () => {
      try {
        return (
          window.localStorage.getItem("backyard_unit_input") ??
          window.localStorage.getItem("nhlml_unit_input") ??
          ""
        );
      } catch {
        return "";
      }
    },
    () => ""
  );

  const unitSize: number | null = useMemo(() => {
    const trimmed = unitInputStr.trim();
    if (!trimmed) return null;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }, [unitInputStr]);

  const handleUnitInputChange = (raw: string) => {
    const cleaned = raw.replace(/[^0-9.]/g, "");
    try {
      window.localStorage.setItem("backyard_unit_input", cleaned);
      window.dispatchEvent(new Event("backyard-unit-change"));
    } catch {
      // ignore storage errors
    }
  };

  // Shared Persistent Cross-Sport My Plays Tracker
  const playsRawStr = useSyncExternalStore(
    (onStoreChange) => {
      window.addEventListener("storage", onStoreChange);
      window.addEventListener("backyard-plays-change", onStoreChange);
      return () => {
        window.removeEventListener("storage", onStoreChange);
        window.removeEventListener("backyard-plays-change", onStoreChange);
      };
    },
    () => {
      try {
        return (
          window.localStorage.getItem("backyard_tracked_plays") ??
          window.localStorage.getItem("nhlml_tracked_plays") ??
          "[]"
        );
      } catch {
        return "[]";
      }
    },
    () => "[]"
  );

  const trackedPlays: TrackedPlay[] = useMemo(() => {
    try {
      const parsed = JSON.parse(playsRawStr);
      return Array.isArray(parsed) ? (parsed as TrackedPlay[]) : [];
    } catch {
      return [];
    }
  }, [playsRawStr]);

  const trackedIds = useMemo(() => new Set(trackedPlays.map((p) => p.id)), [trackedPlays]);

  // Shared Cross-Sport Parlay Builder Mode & Staged Legs
  const [parlayMode, setParlayMode] = useState(false);
  const [parlayLegs, setParlayLegs] = useState<ParlayLeg[]>([]);
  const [playsModalOpen, setPlaysModalOpen] = useState(false);

  const parlayLegIds = useMemo(() => new Set(parlayLegs.map((l) => l.id)), [parlayLegs]);
  const activeCheckedIds = parlayMode ? parlayLegIds : trackedIds;

  const saveTrackedPlays = (next: TrackedPlay[]) => {
    try {
      window.localStorage.setItem("backyard_tracked_plays", JSON.stringify(next));
      window.dispatchEvent(new Event("backyard-plays-change"));
    } catch {
      // ignore storage errors
    }
  };

  const handleTogglePlay = (play: Omit<TrackedPlay, "addedAt" | "status">) => {
    if (parlayMode) {
      if (play.market === "Parlay") return;
      const legMarket = play.market;
      const legSport = play.sport === "SOCCER" ? "SOCCER" : "NHL";
      setParlayLegs((prev) => {
        if (prev.some((l) => l.id === play.id)) {
          return prev.filter((l) => l.id !== play.id);
        }
        const leg: ParlayLeg = {
          id: play.id,
          sport: legSport,
          gameId: play.gameId,
          date: play.date,
          matchup: play.matchup,
          market: legMarket,
          sideLabel: play.sideLabel,
          odds: play.odds,
          modelProb: play.modelProb,
        };
        return [...prev, leg];
      });
      return;
    }

    if (trackedIds.has(play.id)) {
      saveTrackedPlays(trackedPlays.filter((p) => p.id !== play.id));
    } else {
      const next: TrackedPlay = {
        ...play,
        sport: play.sport ?? "NHL",
        status: "PENDING",
        addedAt: new Date().toISOString(),
      };
      saveTrackedPlays([next, ...trackedPlays]);
    }
  };

  const handleSaveParlay = ({
    title,
    odds,
    units,
    modelProb,
  }: {
    title: string;
    odds: number | null;
    units: number;
    modelProb: number | null;
  }) => {
    if (parlayLegs.length < 2) return;
    const uniqueMatchups = Array.from(new Set(parlayLegs.map((l) => l.matchup)));
    const uniqueSports = Array.from(new Set(parlayLegs.map((l) => l.sport ?? "NHL")));
    const matchupLabel =
      uniqueMatchups.length === 1
        ? uniqueMatchups[0]
        : `${uniqueMatchups.length} Games`;
    const parlaySport: TrackedPlay["sport"] =
      uniqueSports.length > 1 ? "MULTI" : uniqueSports[0];
    const parlayDate = parlayLegs[0]?.date || nhlPredictions.slateDate;
    const nowIso = new Date().toISOString();
    const newParlay: TrackedPlay = {
      id: `parlay-${nowIso}`,
      sport: parlaySport,
      gameId: parlayLegs[0]?.gameId || 0,
      date: parlayDate,
      matchup: matchupLabel,
      market: "Parlay",
      sideLabel: title,
      odds,
      modelProb,
      units,
      status: "PENDING",
      addedAt: nowIso,
      legs: [...parlayLegs],
    };
    saveTrackedPlays([newParlay, ...trackedPlays]);
    setParlayLegs([]);
    setParlayMode(false);
    setPlaysModalOpen(true);
  };

  const handleUpdatePlayUnits = (id: string, units: number) => {
    saveTrackedPlays(trackedPlays.map((p) => (p.id === id ? { ...p, units } : p)));
  };

  const handleCyclePlayStatus = (id: string) => {
    const order: TrackedPlay["status"][] = ["PENDING", "WIN", "LOSS", "PUSH"];
    saveTrackedPlays(
      trackedPlays.map((p) => {
        if (p.id !== id) return p;
        const idx = order.indexOf(p.status);
        const nextStatus = order[(idx + 1) % order.length];
        return {
          ...p,
          status: nextStatus,
          manualOverride: nextStatus !== "PENDING",
          autoGraded: false,
        };
      })
    );
  };

  const handleRemovePlay = (id: string) => {
    saveTrackedPlays(trackedPlays.filter((p) => p.id !== id));
  };

  const handleClearPlays = () => {
    saveTrackedPlays([]);
  };

  // Cross-Sport Auto-Grading (NHL box scores + Soccer recent results)
  const [nhlGradingResults, setNhlGradingResults] = useState<GradingResultsPayload | null>(null);

  useEffect(() => {
    let alive = true;
    fetch("/data/nhl/grading_results.json")
      .then((res) => (res.ok ? (res.json() as Promise<GradingResultsPayload>) : null))
      .then((data) => {
        if (alive && data) setNhlGradingResults(data);
      })
      .catch(() => {
        // ignore network errors silently
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (trackedPlays.length === 0) return;
    const { updated, changed } = autoGradeTrackedPlays(
      trackedPlays,
      nhlGradingResults,
      soccerSnapshot.recent_results || []
    );
    if (changed) {
      saveTrackedPlays(updated);
    }
  }, [nhlGradingResults, soccerSnapshot.recent_results, trackedPlays]);

  const handleNavigate = (sport: "nhl" | "soccer", nhlInitialTab?: "predictions" | "props") => {
    if (sport === "nhl" && nhlInitialTab) {
      setNhlNavState((prev) => ({ tab: nhlInitialTab, seq: prev.seq + 1 }));
    }
    setActiveSport(sport);
  };

  return (
    <div className="by-shell">
      {/* Unified Backyard Sports Global Header */}
      <header className="site-header">
        <div className="header-inner">
          <div className="header-top">
            <div
              className="brand-block"
              style={{ cursor: "pointer" }}
              onClick={() => setActiveSport("hub")}
            >
              <div className="brand-mark by-brand-mark">BS</div>
              <div>
                <h1 className="brand-title">Backyard Sports</h1>
                <div className="brand-sub">
                  Multi-Sport ML Analytics · NHL &amp; 7 European Soccer Leagues · Live DraftKings Odds
                </div>
              </div>
            </div>

            <div className="by-header-controls">
              <button
                id="btn-global-parlay-builder"
                type="button"
                className={`parlay-launch-btn by-hdr-parlay ${parlayMode ? "active" : ""}`}
                onClick={() => setParlayMode((v) => !v)}
              >
                {parlayMode ? "Building Parlay" : "Parlay Builder"}
                {parlayLegs.length > 0 && (
                  <span className="parlay-btn-badge">{parlayLegs.length}</span>
                )}
              </button>

              <button
                id="btn-global-my-plays"
                type="button"
                className="my-plays-launch-btn"
                onClick={() => setPlaysModalOpen(true)}
              >
                My Plays <span className="plays-count-badge">{trackedPlays.length}</span>
              </button>

              <div className="header-unit-box">
                <label htmlFor="unit-size-input" className="header-unit-label">
                  Unit Size
                </label>
                <div className="header-unit-input-wrap">
                  <span className="header-unit-dollar">$</span>
                  <input
                    id="unit-size-input"
                    type="text"
                    inputMode="decimal"
                    className="header-unit-input"
                    placeholder="Enter unit..."
                    value={unitInputStr}
                    onChange={(e) => handleUnitInputChange(e.target.value)}
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Primary Sport Switcher Bar */}
          <nav className="tab-nav by-sport-nav" aria-label="Sports switcher">
            <button
              id="sport-tab-hub"
              type="button"
              className={`tab-btn ${activeSport === "hub" ? "active" : ""}`}
              onClick={() => setActiveSport("hub")}
            >
              All Sports Hub
            </button>
            <button
              id="sport-tab-nhl"
              type="button"
              className={`tab-btn ${activeSport === "nhl" ? "active" : ""}`}
              onClick={() => setActiveSport("nhl")}
            >
              🏒 NHL
            </button>
            <button
              id="sport-tab-soccer"
              type="button"
              className={`tab-btn ${activeSport === "soccer" ? "active" : ""}`}
              onClick={() => setActiveSport("soccer")}
            >
              ⚽ Soccer (7 Leagues)
            </button>
            <span className="by-soon-nav-badge" title="Architecture ready to add NBA, MLB, and NFL modules">
              + NBA · MLB · NFL Soon
            </span>
          </nav>
        </div>
      </header>

      <main className="main-container">
        {activeSport === "hub" && (
          <AllSportsHub
            nhlPredictions={nhlPredictions}
            nhlSnapshot={nhlSnapshot}
            soccerSnapshot={soccerSnapshot}
            unitSize={unitSize}
            activeCheckedIds={activeCheckedIds}
            onTogglePlay={handleTogglePlay}
            onNavigate={handleNavigate}
          />
        )}

        {activeSport === "nhl" && (
          <DashboardClient
            key={nhlNavState.seq}
            predictions={nhlPredictions}
            snapshot={nhlSnapshot}
            backtest={nhlBacktest}
            featureAnalysis={nhlFeatureAnalysis}
            powerRankings={nhlPowerRankings}
            initialTab={nhlNavState.tab}
            unitSize={unitSize}
            activeCheckedIds={activeCheckedIds}
            onTogglePlay={handleTogglePlay}
            trackedCount={trackedPlays.length}
            onOpenMyPlays={() => setPlaysModalOpen(true)}
            parlayMode={parlayMode}
            parlayCount={parlayLegs.length}
            onToggleParlayMode={() => setParlayMode((v) => !v)}
          />
        )}

        {activeSport === "soccer" && (
          <SoccerHub
            snapshot={soccerSnapshot}
            unitSize={unitSize}
            activeCheckedIds={activeCheckedIds}
            onTogglePlay={handleTogglePlay}
          />
        )}
      </main>

      {/* Global Cross-Sport My Plays Modal */}
      <MyPlaysModal
        open={playsModalOpen}
        onClose={() => setPlaysModalOpen(false)}
        plays={trackedPlays}
        unitSize={unitSize}
        onUpdateUnits={handleUpdatePlayUnits}
        onCycleStatus={handleCyclePlayStatus}
        onRemove={handleRemovePlay}
        onClearAll={handleClearPlays}
        onStartParlayBuilder={() => setParlayMode(true)}
      />

      {/* Global Cross-Sport Floating Parlay Builder Tray */}
      <ParlayBuilderTray
        active={parlayMode}
        legs={parlayLegs}
        unitSize={unitSize}
        onRemoveLeg={(legId) =>
          setParlayLegs((prev) => prev.filter((l) => l.id !== legId))
        }
        onClearLegs={() => setParlayLegs([])}
        onClose={() => setParlayMode(false)}
        onSaveParlay={handleSaveParlay}
      />
    </div>
  );
}
