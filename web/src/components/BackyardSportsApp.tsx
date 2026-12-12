"use client";

import React, { useMemo, useState } from "react";
import AllSportsHub from "./AllSportsHub";
import { AuthProfileModal } from "./AuthProfileModal";
import CbbHub from "./CbbHub";
import DashboardClient, { type NhlTabId } from "./DashboardClient";
import { MyPlaysModal, ParlayBuilderTray } from "./PlayTrackerAndSnapshot";
import { ProfileHeaderControls } from "./ProfileHeaderControls";
import {
  PropBotHub,
  SportComingSoonView,
  type UpcomingSportKey,
} from "./PropBotAndSoon";
import SoccerHub from "./SoccerHub";
import { SportLogo, type SportLogoKey } from "./SportLogo";
import TennisHub from "./TennisHub";
import type { ParlayLeg, TrackedPlay } from "@/lib/canvasCards";
import type {
  CbbBacktestPayload,
  CbbFeatureAnalysisPayload,
  CbbPredictionsPayload,
  CbbSnapshotPayload,
} from "@/lib/cbbTypes";
import type { NbaPropsPayload } from "@/lib/nbaPropsTypes";
import type { EuroDashboardSnapshot } from "@/lib/soccerTypes";
import type {
  TennisCalendarPayload,
  TennisMatchesPayload,
  TennisPlayersPayload,
  TennisResearchPayload,
} from "@/lib/tennisTypes";
import type {
  BacktestPayload,
  FeatureAnalysisPayload,
  PowerRankingsPayload,
  PredictionsPayload,
  PropInjuryItem,
  SnapshotPayload,
} from "@/lib/types";
import { useBackyardAccount } from "@/lib/useBackyardAccount";

type SportSection =
  | "hub"
  | "nhl"
  | "soccer"
  | "cbb"
  | "tennis"
  | UpcomingSportKey
  | "propbot";

const UPCOMING_SPORT_TABS: Array<{ id: UpcomingSportKey; label: string }> = [
  { id: "nfl", label: "NFL" },
  { id: "nba", label: "NBA" },
  { id: "mlb", label: "MLB" },
  { id: "cfb", label: "CFB" },
  { id: "golf", label: "Golf" },
  { id: "ufc", label: "UFC" },
];

const UPCOMING_SPORT_SET = new Set<string>(UPCOMING_SPORT_TABS.map((t) => t.id));

interface Props {
  nhlPredictions: PredictionsPayload;
  nhlSnapshot: SnapshotPayload;
  nhlBacktest: BacktestPayload;
  nhlFeatureAnalysis: FeatureAnalysisPayload;
  nhlPowerRankings: PowerRankingsPayload;
  nhlInjuriesByGameId: Record<number, { away: PropInjuryItem[]; home: PropInjuryItem[] }>;
  soccerSnapshot: EuroDashboardSnapshot;
  cbbPredictions: CbbPredictionsPayload;
  cbbBacktest: CbbBacktestPayload;
  cbbFeatureAnalysis: CbbFeatureAnalysisPayload;
  cbbSnapshot: CbbSnapshotPayload;
  nbaProps?: NbaPropsPayload | null;
  tennisMatches?: TennisMatchesPayload | null;
  tennisPlayers?: TennisPlayersPayload | null;
  tennisResearch?: TennisResearchPayload | null;
  tennisCalendar?: TennisCalendarPayload | null;
}

export default function BackyardSportsApp({
  nhlPredictions,
  nhlSnapshot,
  nhlBacktest,
  nhlFeatureAnalysis,
  nhlPowerRankings,
  nhlInjuriesByGameId,
  soccerSnapshot,
  cbbPredictions,
  cbbBacktest,
  cbbFeatureAnalysis,
  cbbSnapshot,
  nbaProps,
  tennisMatches,
  tennisPlayers,
  tennisResearch,
  tennisCalendar,
}: Props) {
  const [activeSport, setActiveSport] = useState<SportSection>("hub");
  const [nhlNavState, setNhlNavState] = useState<{ tab: NhlTabId; seq: number }>({
    tab: "predictions",
    seq: 0,
  });

  const account = useBackyardAccount(soccerSnapshot.recent_results || []);
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);

  // Shared Cross-Sport Parlay Builder Mode & Staged Legs
  const [parlayMode, setParlayMode] = useState(false);
  const [parlayLegs, setParlayLegs] = useState<ParlayLeg[]>([]);
  const [playsModalOpen, setPlaysModalOpen] = useState(false);

  const parlayLegIds = useMemo(() => new Set(parlayLegs.map((l) => l.id)), [parlayLegs]);
  const activeCheckedIds = parlayMode ? parlayLegIds : account.trackedIds;

  const handleTogglePlay = (play: Omit<TrackedPlay, "addedAt" | "status">) => {
    if (parlayMode) {
      if (play.market === "Parlay") return;
      const legMarket = play.market;
      const legSport =
        play.sport === "SOCCER"
          ? "SOCCER"
          : play.sport === "CBB"
            ? "CBB"
            : play.sport === "NBA"
              ? "NBA"
              : play.sport === "TENNIS"
                ? "TENNIS"
                : "NHL";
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

    account.toggleSingleTrackedPlay(play);
  };

  const handleLoadParlayLegs = (items: Array<Omit<TrackedPlay, "addedAt" | "status">>) => {
    const nextLegs: ParlayLeg[] = [];
    for (const item of items) {
      if (item.market === "Parlay") continue;
      nextLegs.push({
        id: item.id,
        sport:
          item.sport === "SOCCER"
            ? "SOCCER"
            : item.sport === "CBB"
              ? "CBB"
              : item.sport === "NBA"
                ? "NBA"
                : item.sport === "TENNIS"
                  ? "TENNIS"
                  : "NHL",
        gameId: item.gameId,
        date: item.date,
        matchup: item.matchup,
        market: item.market,
        sideLabel: item.sideLabel,
        odds: item.odds,
        modelProb: item.modelProb,
      });
    }
    setParlayLegs(nextLegs);
    setParlayMode(true);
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
    account.addParlayPlay({
      legs: parlayLegs,
      title,
      odds,
      units,
      modelProb,
      fallbackDate: nhlPredictions.slateDate,
    });
    setParlayLegs([]);
    setParlayMode(false);
    setPlaysModalOpen(true);
  };

  const handleNavigate = (
    sport: SportLogoKey | "propbot",
    nhlInitialTab?: "predictions" | "props"
  ) => {
    if (sport === "nhl" && nhlInitialTab) {
      setNhlNavState((prev) => ({ tab: nhlInitialTab, seq: prev.seq + 1 }));
    }
    setActiveSport(sport);
  };

  const todayNhlCount = nhlPredictions.games.filter(
    (g) => g.date === nhlPredictions.slateDate && !g.isCompleted
  ).length;
  const todayCbbCount = cbbPredictions.games.filter(
    (g) => g.date === cbbPredictions.todayDate
  ).length;
  const tennisActiveCount =
    (tennisMatches?.summary.upcomingCount ?? 0) + (tennisMatches?.summary.liveCount ?? 0);

  return (
    <div className="by-shell">
      {/* Expanded Backyard Sports Hero Header Banner */}
      <header className="site-header by-hero-header">
        <div className="header-inner">
          <div className="header-top by-hero-top">
            <div
              className="brand-block by-hero-brand"
              style={{ cursor: "pointer" }}
              onClick={() => setActiveSport("hub")}
            >
              <div className="brand-mark by-brand-mark by-hero-mark">BS</div>
              <div>
                <div className="by-brand-eyebrow">
                  MULTI-SPORT PREDICTIVE ANALYTICS · LIVE DRAFTKINGS ODDS
                </div>
                <h1 className="brand-title by-hero-title">Backyard Sports</h1>
                <div className="brand-sub by-hero-sub">
                  {todayNhlCount} NHL · {todayCbbCount} CBB Games Today · {soccerSnapshot.summary.upcoming_fixtures} Soccer Fixtures · {tennisActiveCount} Tennis Matches · Auto-Grading &amp; Cross-Sport Parlays
                </div>
              </div>
            </div>

            <div className="by-header-right-col">
              {/* Top-Right Utility Bar: Light / Dark Mode Buttons + Profile / Hi, Name Dropdown */}
              <ProfileHeaderControls
                theme={account.theme}
                onSetTheme={account.setTheme}
                user={account.user}
                displayName={account.displayName}
                unitInputStr={account.unitInputStr}
                onUnitInputChange={account.handleUnitInputChange}
                playsCount={account.trackedPlays.length}
                syncStatus={account.syncStatus}
                onOpenAuthModal={() => setAuthModalOpen(true)}
                onSignOut={account.handleSignOut}
                onUpdateDisplayName={async (nextName) => {
                  await account.handleSaveProfile({
                    username: nextName,
                    unitInput: account.unitInputStr,
                  });
                }}
              />

              {/* Action Row: Parlay Builder & My Plays */}
              <div className="by-header-actions-row">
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
                  My Plays <span className="plays-count-badge">{account.trackedPlays.length}</span>
                </button>
              </div>
            </div>
          </div>

          {/* Dressed-Up Animated Multi-Sport Tabs Bar with League Logos */}
          <nav className="tab-nav by-sport-nav by-animated-tabs" aria-label="Sports switcher">
            <button
              id="sport-tab-hub"
              type="button"
              className={`by-sport-tab ${activeSport === "hub" ? "active" : ""}`}
              onClick={() => setActiveSport("hub")}
            >
              <span className="by-tab-emoji" aria-hidden="true">🏠</span>
              <span>Home</span>
            </button>

            <button
              id="sport-tab-nhl"
              type="button"
              className={`by-sport-tab is-live-tab ${activeSport === "nhl" ? "active" : ""}`}
              onClick={() => setActiveSport("nhl")}
            >
              <SportLogo sport="nhl" size={17} />
              <span>NHL</span>
              <span className="nav-live-dot nav-live-pulse" title="Live" />
            </button>

            <button
              id="sport-tab-cbb"
              type="button"
              className={`by-sport-tab is-live-tab ${activeSport === "cbb" ? "active" : ""}`}
              onClick={() => setActiveSport("cbb")}
            >
              <SportLogo sport="cbb" size={17} />
              <span>CBB</span>
              <span className="nav-live-dot nav-live-pulse" title="Live" />
            </button>

            <button
              id="sport-tab-soccer"
              type="button"
              className={`by-sport-tab is-live-tab ${activeSport === "soccer" ? "active" : ""}`}
              onClick={() => setActiveSport("soccer")}
            >
              <SportLogo sport="soccer" size={17} />
              <span>Soccer</span>
              <span className="nav-live-dot nav-live-pulse" title="Live" />
            </button>

            <button
              id="sport-tab-tennis"
              type="button"
              className={`by-sport-tab is-live-tab ${activeSport === "tennis" ? "active" : ""}`}
              onClick={() => setActiveSport("tennis")}
            >
              <SportLogo sport="tennis" size={17} />
              <span>Tennis</span>
              <span className="nav-live-dot nav-live-pulse" title="Live" />
            </button>

            {UPCOMING_SPORT_TABS.map((sp) => (
              <button
                key={sp.id}
                id={`sport-tab-${sp.id}`}
                type="button"
                className={`by-sport-tab ${activeSport === sp.id ? "active" : ""}`}
                onClick={() => setActiveSport(sp.id)}
              >
                <SportLogo sport={sp.id} size={17} />
                <span>{sp.label}</span>
              </button>
            ))}

            <button
              id="sport-tab-propbot"
              type="button"
              className={`by-sport-tab by-propbot-tab-styled ${
                activeSport === "propbot" ? "active" : ""
              }`}
              onClick={() => setActiveSport("propbot")}
            >
              <span aria-hidden="true">⚡</span>
              <span>PropBot</span>
            </button>
          </nav>
        </div>
      </header>

      <main className="main-container">
        {activeSport === "hub" && (
          <AllSportsHub
            nhlPredictions={nhlPredictions}
            nhlSnapshot={nhlSnapshot}
            nhlInjuriesByGameId={nhlInjuriesByGameId}
            soccerSnapshot={soccerSnapshot}
            cbbPredictions={cbbPredictions}
            tennisMatches={tennisMatches}
            unitSize={account.unitSize}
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
            injuriesByGameId={nhlInjuriesByGameId}
            initialTab={nhlNavState.tab}
            unitSize={account.unitSize}
            activeCheckedIds={activeCheckedIds}
            onTogglePlay={handleTogglePlay}
            trackedCount={account.trackedPlays.length}
            onOpenMyPlays={() => setPlaysModalOpen(true)}
            parlayMode={parlayMode}
            parlayCount={parlayLegs.length}
            onToggleParlayMode={() => setParlayMode((v) => !v)}
            cloudSignedIn={Boolean(account.user)}
          />
        )}

        {activeSport === "cbb" && (
          <CbbHub
            predictions={cbbPredictions}
            backtest={cbbBacktest}
            featureAnalysis={cbbFeatureAnalysis}
            snapshot={cbbSnapshot}
            unitSize={account.unitSize || 0}
            activeCheckedIds={activeCheckedIds}
            parlayMode={parlayMode}
            onTogglePlay={handleTogglePlay}
            cloudSignedIn={Boolean(account.user)}
          />
        )}

        {activeSport === "soccer" && (
          <SoccerHub
            snapshot={soccerSnapshot}
            unitSize={account.unitSize}
            activeCheckedIds={activeCheckedIds}
            onTogglePlay={handleTogglePlay}
            cloudSignedIn={Boolean(account.user)}
          />
        )}

        {activeSport === "tennis" && (
          <TennisHub
            matchesPayload={tennisMatches ?? null}
            playersPayload={tennisPlayers ?? null}
            researchPayload={tennisResearch ?? null}
            calendarPayload={tennisCalendar ?? null}
            unitSize={account.unitSize || 0}
            activeCheckedIds={activeCheckedIds}
            parlayMode={parlayMode}
            onTogglePlay={handleTogglePlay}
            cloudSignedIn={Boolean(account.user)}
          />
        )}

        {UPCOMING_SPORT_SET.has(activeSport) && (
          <SportComingSoonView
            sportKey={activeSport as UpcomingSportKey}
            onJumpToSport={(target) => setActiveSport(target)}
          />
        )}

        {activeSport === "propbot" && (
          <PropBotHub
            activeCheckedIds={activeCheckedIds}
            parlayMode={parlayMode}
            onTogglePlay={handleTogglePlay}
            onLoadParlayLegs={handleLoadParlayLegs}
            cloudSignedIn={Boolean(account.user)}
            nbaProps={nbaProps ?? null}
          />
        )}
      </main>

      {/* Global Cross-Sport My Plays Modal */}
      <MyPlaysModal
        open={playsModalOpen}
        onClose={() => setPlaysModalOpen(false)}
        plays={account.trackedPlays}
        unitSize={account.unitSize}
        onUpdateUnits={account.handleUpdatePlayUnits}
        onCycleStatus={account.handleCyclePlayStatus}
        onRemove={account.handleRemovePlay}
        onClearAll={account.handleClearPlays}
        onStartParlayBuilder={() => setParlayMode(true)}
      />

      {/* Global Cross-Sport Floating Parlay Builder Tray */}
      <ParlayBuilderTray
        active={parlayMode}
        legs={parlayLegs}
        unitSize={account.unitSize}
        onRemoveLeg={(legId) =>
          setParlayLegs((prev) => prev.filter((l) => l.id !== legId))
        }
        onClearLegs={() => setParlayLegs([])}
        onClose={() => setParlayMode(false)}
        onSaveParlay={handleSaveParlay}
      />

      {/* Supabase Auth Modal (Sign In / Create Account / Magic Link / Google) */}
      <AuthProfileModal
        open={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        user={account.user}
        username={account.username}
        unitInputStr={account.unitInputStr}
        unitSize={account.unitSize}
        plays={account.trackedPlays}
        syncStatus={account.syncStatus}
        onSaveProfile={account.handleSaveProfile}
        onCyclePlayStatus={account.handleCyclePlayStatus}
        onRemovePlay={account.handleRemovePlay}
        onSignOut={account.handleSignOut}
      />
    </div>
  );
}
