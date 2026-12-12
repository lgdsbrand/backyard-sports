"use client";

import React, { useMemo, useState } from "react";
import { SavedFilterBar } from "./SavedFilterBar";
import type { SinglePlayMarket, TrackedPlay } from "@/lib/canvasCards";
import { useSavedFiltersStore } from "@/lib/savedFilters";
import type {
  TennisCalendarEvent,
  TennisCalendarPayload,
  TennisExplorerH2HPair,
  TennisExplorerPlayer,
  TennisMatch,
  TennisMatchesPayload,
  TennisPlayersPayload,
  TennisResearchPayload,
  TennisSurface,
  TennisSurfaceKey,
  TennisSurfaceStat,
  TennisTour,
  TennisTourneyHistory,
} from "@/lib/tennisTypes";

type TennisSubTab = "slate" | "calendar" | "explorer" | "research";
type MatchDetailTab = "h2h" | "tourney" | "surface" | "setsGames";

interface TennisHubProps {
  matchesPayload: TennisMatchesPayload | null;
  playersPayload: TennisPlayersPayload | null;
  researchPayload: TennisResearchPayload | null;
  calendarPayload: TennisCalendarPayload | null;
  unitSize: number;
  activeCheckedIds: Set<string>;
  parlayMode: boolean;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  cloudSignedIn?: boolean;
}

const FULL_MONTH_NAMES = [
  "",
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

function fmtCalDateRange(startDate: string, endDate: string): string {
  const fmt = (d: string) => {
    const parts = d.split("-");
    if (parts.length !== 3) return d;
    const m = Number(parts[1]);
    const day = Number(parts[2]);
    const mon = FULL_MONTH_NAMES[m]?.slice(0, 3) || parts[1];
    return `${mon} ${day}`;
  };
  if (!endDate || startDate === endDate) return fmt(startDate);
  return `${fmt(startDate)} – ${fmt(endDate)}`;
}

function levelBadgeClass(level: string): string {
  if (level === "Grand Slam") return "ten-lvl-slam";
  if (level === "1000" || level === "Finals") return "ten-lvl-1000";
  if (level === "500") return "ten-lvl-500";
  if (level === "Challenger") return "ten-lvl-chall";
  return "ten-lvl-250";
}

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined || !Number.isFinite(odds)) return "—";
  const r = Math.round(odds);
  return r > 0 ? `+${r}` : `${r}`;
}

function probToAmerican(p: number): number {
  const clamped = Math.min(Math.max(p, 0.015), 0.985);
  if (clamped >= 0.5) return -Math.round((100 * clamped) / (1 - clamped));
  return Math.round((100 * (1 - clamped)) / clamped);
}

function surfBadgeClass(surface: string): string {
  const s = surface.toLowerCase();
  if (s === "clay") return "ten-surf-clay";
  if (s === "grass") return "ten-surf-grass";
  return "ten-surf-hard";
}

function tourBadgeClass(tour: TennisTour | string): string {
  const t = tour.toUpperCase();
  if (t === "WTA") return "ten-tour-wta";
  if (t === "CHALLENGER") return "ten-tour-chall";
  return "ten-tour-atp";
}

function scoreColorClass(p: number): string {
  if (p >= 64) return "high";
  if (p >= 52) return "mid";
  return "low";
}

// ---------------------------------------------------------------------------
// Client-side lightweight Markov preview for Player & H2H Explorer
// ---------------------------------------------------------------------------

function gameWinProb(p: number): number {
  const q = 1 - p;
  const p4 = p * p * p * p;
  return p4 * (1 + 4 * q + 10 * q * q + (20 * q * q * q) / (1 - 2 * p * q));
}

function approxSetWinProb(pa: number, pb: number): number {
  // Expected hold probs -> exact set Markov (approx via 6-6 DP in tiny 8x8 loops)
  const ga = gameWinProb(pa);
  const gb = gameWinProb(pb);
  const tb = (() => {
    const pMean = 0.5 * (ga + (1 - gb));
    const num = Math.pow(pMean, 7);
    const den = num + Math.pow(1 - pMean, 7);
    return den > 0 ? num / den : 0.5;
  })();

  const memo = new Map<string, number>();
  const solve = (a: number, b: number, aServes: boolean): number => {
    if (a === 6 && b <= 4) return 1;
    if (b === 6 && a <= 4) return 0;
    if (a === 7) return 1;
    if (b === 7) return 0;
    if (a === 6 && b === 6) return tb;
    const key = `${a}-${b}-${aServes ? 1 : 0}`;
    const hit = memo.get(key);
    if (hit !== undefined) return hit;
    const pHold = aServes ? ga : 1 - gb;
    const res = pHold * solve(a + 1, b, !aServes) + (1 - pHold) * solve(a, b + 1, !aServes);
    memo.set(key, res);
    return res;
  };
  return 0.5 * (solve(0, 0, true) + solve(0, 0, false));
}

function previewMatchupMarkov(
  pA: TennisExplorerPlayer,
  pB: TennisExplorerPlayer,
  surface: TennisSurface,
  bestOf: 3 | 5,
  surfaceMu: Record<string, number>
) {
  const eloKey = surface === "Clay" ? "eloClay" : surface === "Grass" ? "eloGrass" : "eloHard";
  const blendA = 0.5 * (pA.eloOverall + pA[eloKey]);
  const blendB = 0.5 * (pB.eloOverall + pB[eloKey]);
  const eloProb = 1 / (1 + Math.pow(10, (blendB - blendA) / 400));

  const sA = pA.surfaceStats[surface] || pA.surfaceStats.Overall;
  const sB = pB.surfaceStats[surface] || pB.surfaceStats.Overall;
  const muKey = `${pA.gender}_${surface}`;
  const mu = surfaceMu[muKey] || (pA.gender === "w" ? 0.57 : 0.64);

  const spwA = sA.spw / 100;
  const rpwA = sA.rpw / 100;
  const spwB = sB.spw / 100;
  const rpwB = sB.rpw / 100;

  // Expected point-win probs on serve
  let eA = Math.min(0.8, Math.max(0.42, mu + (spwA - mu) + (rpwB - (1 - mu)) - 0.025));
  let eB = Math.min(0.8, Math.max(0.42, mu + (spwB - mu) + (rpwA - (1 - mu)) - 0.025));

  // Blend Elo prob with serve/return point edge for crisp preview win probability
  const srDiff = (spwA + rpwA - (spwB + rpwB)) * 4.5;
  const srProb = 1 / (1 + Math.exp(-srDiff));
  const pWinA = Math.min(0.95, Math.max(0.05, 0.65 * eloProb + 0.35 * srProb));

  // Bisection shift delta so Markov matches pWinA (BO3 or BO5)
  const ghNodes = [
    [-2.02018, 0.01995],
    [-0.95857, 0.39362],
    [0.0, 0.94531],
    [0.95857, 0.39362],
    [2.02018, 0.01995],
  ];
  const ghWsum = ghNodes.reduce((s, x) => s + x[1], 0);
  const sigRel = 0.05;

  const evalSetMix = (d: number) => {
    let p20 = 0;
    let p21 = 0;
    let p12 = 0;
    let p02 = 0;
    let p30 = 0;
    let p31 = 0;
    let p32 = 0;
    let p23 = 0;
    let p13 = 0;
    let p03 = 0;
    let winTot = 0;
    let avgHold = 0;
    for (const [z, wRaw] of ghNodes) {
      const w = wRaw / ghWsum;
      const pa = Math.min(0.84, Math.max(0.36, eA + d + z * sigRel));
      const pb = Math.min(0.84, Math.max(0.36, eB - d - z * sigRel));
      const ps = approxSetWinProb(pa, pb);
      const qs = 1 - ps;
      avgHold += w * 0.5 * (gameWinProb(pa) + gameWinProb(pb));
      if (bestOf === 3) {
        const s20 = ps * ps;
        const s21 = 2 * ps * ps * qs;
        const s12 = 2 * ps * qs * qs;
        const s02 = qs * qs;
        p20 += w * s20;
        p21 += w * s21;
        p12 += w * s12;
        p02 += w * s02;
        winTot += w * (s20 + s21);
      } else {
        const s30 = ps * ps * ps;
        const s31 = 3 * Math.pow(ps, 3) * qs;
        const s32 = 6 * Math.pow(ps, 3) * qs * qs;
        const s23 = 6 * ps * ps * Math.pow(qs, 3);
        const s13 = 3 * ps * Math.pow(qs, 3);
        const s03 = qs * qs * qs;
        p30 += w * s30;
        p31 += w * s31;
        p32 += w * s32;
        p23 += w * s23;
        p13 += w * s13;
        p03 += w * s03;
        winTot += w * (s30 + s31 + s32);
      }
    }
    return { winTot, p20, p21, p12, p02, p30, p31, p32, p23, p13, p03, avgHold };
  };

  let lo = -0.22;
  let hi = 0.22;
  for (let i = 0; i < 16; i++) {
    const mid = 0.5 * (lo + hi);
    if (evalSetMix(mid).winTot < pWinA) lo = mid;
    else hi = mid;
  }
  const dist = evalSetMix(0.5 * (lo + hi));
  eA = Math.min(0.84, Math.max(0.36, eA + 0.5 * (lo + hi)));
  eB = Math.min(0.84, Math.max(0.36, eB - 0.5 * (lo + hi)));

  const gamesPerSet = 8.4 + Math.max(0, (dist.avgHold - 0.55) * 8.0);
  if (bestOf === 3) {
    const pBoth = dist.p21 + dist.p12;
    const eSets = 2 * (dist.p20 + dist.p02) + 3 * pBoth;
    return {
      pWinA: dist.winTot * 100,
      pWinB: (1 - dist.winTot) * 100,
      fairOddsA: probToAmerican(dist.winTot),
      fairOddsB: probToAmerican(1 - dist.winTot),
      pAWinsSet: (1 - dist.p02) * 100,
      pBWinsSet: (1 - dist.p20) * 100,
      pBothWinSet: pBoth * 100,
      expectedSets: eSets,
      expectedGames: eSets * gamesPerSet,
      exactScores: [
        { score: "2-0", prob: Math.round(dist.p20 * 1000) / 10 },
        { score: "2-1", prob: Math.round(dist.p21 * 1000) / 10 },
        { score: "1-2", prob: Math.round(dist.p12 * 1000) / 10 },
        { score: "0-2", prob: Math.round(dist.p02 * 1000) / 10 },
      ],
    };
  }
  const pBoth5 = 1 - dist.p30 - dist.p03;
  const eSets5 = 3 * (dist.p30 + dist.p03) + 4 * (dist.p31 + dist.p13) + 5 * (dist.p32 + dist.p23);
  return {
    pWinA: dist.winTot * 100,
    pWinB: (1 - dist.winTot) * 100,
    fairOddsA: probToAmerican(dist.winTot),
    fairOddsB: probToAmerican(1 - dist.winTot),
    pAWinsSet: (1 - dist.p03) * 100,
    pBWinsSet: (1 - dist.p30) * 100,
    pBothWinSet: pBoth5 * 100,
    expectedSets: eSets5,
    expectedGames: eSets5 * gamesPerSet,
    exactScores: [
      { score: "3-0", prob: Math.round(dist.p30 * 1000) / 10 },
      { score: "3-1", prob: Math.round(dist.p31 * 1000) / 10 },
      { score: "3-2", prob: Math.round(dist.p32 * 1000) / 10 },
      { score: "2-3", prob: Math.round(dist.p23 * 1000) / 10 },
      { score: "1-3", prob: Math.round(dist.p13 * 1000) / 10 },
      { score: "0-3", prob: Math.round(dist.p03 * 1000) / 10 },
    ],
  };
}

// ---------------------------------------------------------------------------
// Reusable sub-components
// ---------------------------------------------------------------------------

function TourneyHistoryCard({
  playerName,
  hist,
}: {
  playerName: string;
  hist: TennisTourneyHistory;
}) {
  return (
    <div className="ten-th-card">
      <div className="ten-th-head">
        <div>
          <div className="ten-th-player">{playerName}</div>
          <div className="ten-th-event">{hist.tournament}</div>
        </div>
        <div className="ten-th-summary">
          <span className="ten-th-rec">
            {hist.wins}–{hist.losses} ({hist.winPct.toFixed(0)}%)
          </span>
          <span className="ten-th-best">
            Best: <strong>{hist.bestRound}</strong>
            {hist.titles > 0 ? ` · ${hist.titles} Title${hist.titles > 1 ? "s" : ""}` : ""}
          </span>
        </div>
      </div>

      {hist.editions.length > 0 ? (
        <div className="ten-th-editions">
          {hist.editions.map((ed) => (
            <div key={ed.year} className="ten-th-edition">
              <div className="ten-th-ed-top">
                <span className="ten-th-yr">{ed.year}</span>
                <span className="ten-th-rnd">{ed.roundReached}</span>
                <span className="ten-th-wl">
                  {ed.wins}W–{ed.losses}L
                </span>
              </div>
              <div className="ten-th-matches">
                {ed.matches.map((mt, idx) => (
                  <div key={`${ed.year}-${idx}`} className="ten-th-match-row">
                    <span className={`ten-wl-pill ${mt.result === "W" ? "win" : "loss"}`}>
                      {mt.result}
                    </span>
                    <span className="ten-th-mrnd">{mt.round}</span>
                    <span className="ten-th-mopp">
                      vs {mt.opponent}
                      {mt.opponentRank ? ` (#${mt.opponentRank})` : ""}
                    </span>
                    <span className="ten-th-mscore mono">{mt.score || "—"}</span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="ten-empty-inline">
          No prior appearances at {hist.tournament} in database (Tournament Debut).
        </div>
      )}
    </div>
  );
}

function SurfaceCompareTable({
  nameA,
  statsA,
  nameB,
  statsB,
  selectedSurface,
  onSelectSurface,
  matchSurface,
}: {
  nameA: string;
  statsA: Record<TennisSurfaceKey, TennisSurfaceStat>;
  nameB: string;
  statsB: Record<TennisSurfaceKey, TennisSurfaceStat>;
  selectedSurface: TennisSurfaceKey;
  onSelectSurface: (s: TennisSurfaceKey) => void;
  matchSurface?: TennisSurface;
}) {
  const sa = statsA[selectedSurface] || statsA.Overall;
  const sb = statsB[selectedSurface] || statsB.Overall;

  const rows: Array<{
    label: string;
    a: string;
    b: string;
    av: number;
    bv: number;
    lowerBetter?: boolean;
    note?: string;
  }> = [
    { label: "Elo Rating", a: sa.elo.toFixed(0), b: sb.elo.toFixed(0), av: sa.elo, bv: sb.elo },
    {
      label: "Return Pts Won %",
      a: `${sa.rpw.toFixed(1)}%`,
      b: `${sb.rpw.toFixed(1)}%`,
      av: sa.rpw,
      bv: sb.rpw,
      note: "#1 model driver",
    },
    { label: "Serve Pts Won %", a: `${sa.spw.toFixed(1)}%`, b: `${sb.spw.toFixed(1)}%`, av: sa.spw, bv: sb.spw },
    { label: "Service Hold %", a: `${sa.hold.toFixed(1)}%`, b: `${sb.hold.toFixed(1)}%`, av: sa.hold, bv: sb.hold },
    { label: "Return Break %", a: `${sa.brk.toFixed(1)}%`, b: `${sb.brk.toFixed(1)}%`, av: sa.brk, bv: sb.brk },
    { label: "1st Serve In %", a: `${sa.firstIn.toFixed(1)}%`, b: `${sb.firstIn.toFixed(1)}%`, av: sa.firstIn, bv: sb.firstIn },
    { label: "1st Serve Won %", a: `${sa.firstWon.toFixed(1)}%`, b: `${sb.firstWon.toFixed(1)}%`, av: sa.firstWon, bv: sb.firstWon },
    { label: "2nd Serve Won %", a: `${sa.secondWon.toFixed(1)}%`, b: `${sb.secondWon.toFixed(1)}%`, av: sa.secondWon, bv: sb.secondWon },
    { label: "Ace Rate %", a: `${sa.ace.toFixed(1)}%`, b: `${sb.ace.toFixed(1)}%`, av: sa.ace, bv: sb.ace },
    { label: "Double Fault %", a: `${sa.df.toFixed(1)}%`, b: `${sb.df.toFixed(1)}%`, av: sa.df, bv: sb.df, lowerBetter: true },
    { label: "BP Saved %", a: `${sa.bpSaved.toFixed(1)}%`, b: `${sb.bpSaved.toFixed(1)}%`, av: sa.bpSaved, bv: sb.bpSaved },
    { label: "BP Converted %", a: `${sa.bpConv.toFixed(1)}%`, b: `${sb.bpConv.toFixed(1)}%`, av: sa.bpConv, bv: sb.bpConv },
    { label: "Matches Sample", a: `${sa.matches}`, b: `${sb.matches}`, av: sa.matches, bv: sb.matches },
  ];

  const surfOptions: TennisSurfaceKey[] = ["Overall", "Hard", "Clay", "Grass"];

  return (
    <div>
      <div className="ten-surf-tabs">
        {surfOptions.map((s) => (
          <button
            key={s}
            type="button"
            className={`ten-surf-pill-btn ${selectedSurface === s ? "active" : ""}`}
            onClick={() => onSelectSurface(s)}
          >
            {s}
            {matchSurface && s === matchSurface ? " (Match)" : ""}
          </button>
        ))}
      </div>

      <div className="ten-stat-table-wrap">
        <table className="ten-stat-table">
          <thead>
            <tr>
              <th>{nameA}</th>
              <th>{selectedSurface} Stat (Opp-Adjusted)</th>
              <th>{nameB}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const aEdge = r.lowerBetter ? r.av < r.bv : r.av > r.bv;
              const bEdge = r.lowerBetter ? r.bv < r.av : r.bv > r.av;
              return (
                <tr key={r.label}>
                  <td className={`mono ${aEdge ? "ten-cell-lead" : ""}`}>{r.a}</td>
                  <td className="ten-stat-lbl">
                    {r.label}
                    {r.note ? <span className="ten-stat-note">{r.note}</span> : null}
                  </td>
                  <td className={`mono ${bEdge ? "ten-cell-lead" : ""}`}>{r.b}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main TennisHub component
// ---------------------------------------------------------------------------

export default function TennisHub({
  matchesPayload,
  playersPayload,
  researchPayload,
  calendarPayload,
  unitSize,
  activeCheckedIds,
  parlayMode,
  onTogglePlay,
  cloudSignedIn = false,
}: TennisHubProps) {
  const [subTab, setSubTab] = useState<TennisSubTab>("slate");

  const defaultDate = useMemo(() => {
    if (!matchesPayload) return "ALL";
    const todayHit = matchesPayload.dates.find((d) => d.isToday && d.count > 0);
    if (todayHit) return todayHit.date;
    return matchesPayload.dates.length > 0 ? "ALL" : "";
  }, [matchesPayload]);

  const [selectedDate, setSelectedDate] = useState<string>(defaultDate);
  const [tourFilter, setTourFilter] = useState<string>("ALL");
  const [surfaceFilter, setSurfaceFilter] = useState<string>("ALL");
  const [tourneyFilter, setTourneyFilter] = useState<string>("ALL");
  const [search, setSearch] = useState<string>("");
  const [showRules, setShowRules] = useState<boolean>(true);
  const [expandedDetails, setExpandedDetails] = useState<Record<string, boolean>>({});
  const [detailTabs, setDetailTabs] = useState<Record<string, MatchDetailTab>>({});
  const [cardSurfaceView, setCardSurfaceView] = useState<Record<string, TennisSurfaceKey>>({});

  // Calendar subtab state
  const [calSeason, setCalSeason] = useState<number>(
    calendarPayload?.defaultSeason ?? calendarPayload?.seasons?.[0] ?? 2027
  );
  const [calTour, setCalTour] = useState<string>("ALL");
  const [calSurface, setCalSurface] = useState<string>("ALL");
  const [calLevel, setCalLevel] = useState<string>("ALL");
  const [calMonth, setCalMonth] = useState<number>(0); // 0 = All Months
  const [calSearch, setCalSearch] = useState<string>("");

  // Suggested plays filter state + SavedFilterBar
  const [minProb, setMinProb] = useState<number>(58);
  const [minEdge, setMinEdge] = useState<number>(2.0);
  const [minOdds, setMinOdds] = useState<number>(-280);
  const [maxOdds, setMaxOdds] = useState<number>(240);

  const savedStore = useSavedFiltersStore();
  const savedDefault = savedStore.defaults["tennis"];
  const savedKey = savedDefault ? JSON.stringify(savedDefault) : "";
  const [appliedKey, setAppliedKey] = useState<string>("");

  const applyFilterConfig = (cfg: Record<string, unknown>) => {
    if (typeof cfg.minProb === "number") setMinProb(cfg.minProb);
    if (typeof cfg.minEdge === "number") setMinEdge(cfg.minEdge);
    if (typeof cfg.minOdds === "number") setMinOdds(cfg.minOdds);
    if (typeof cfg.maxOdds === "number") setMaxOdds(cfg.maxOdds);
    if (typeof cfg.tourFilter === "string") setTourFilter(cfg.tourFilter);
    if (typeof cfg.surfaceFilter === "string") setSurfaceFilter(cfg.surfaceFilter);
    if (typeof cfg.tourneyFilter === "string") setTourneyFilter(cfg.tourneyFilter);
  };

  if (savedKey && savedKey !== appliedKey) {
    setAppliedKey(savedKey);
    applyFilterConfig(savedDefault);
  }

  const resetRules = () => {
    setMinProb(58);
    setMinEdge(2.0);
    setMinOdds(-280);
    setMaxOdds(240);
    setTourFilter("ALL");
    setSurfaceFilter("ALL");
    setTourneyFilter("ALL");
  };

  // Explorer state
  const playersList = useMemo(() => playersPayload?.players || [], [playersPayload]);
  const [expTourFilter, setExpTourFilter] = useState<"ATP" | "WTA" | "CHALLENGER">("ATP");
  const [expSearch, setExpSearch] = useState<string>("");
  const [expSurface, setExpSurface] = useState<TennisSurface>("Hard");
  const [expStatSurface, setExpStatSurface] = useState<TennisSurfaceKey>("Hard");
  const [expBestOf, setExpBestOf] = useState<3 | 5>(3);

  const explorerPool = useMemo(() => {
    if (expTourFilter === "WTA") return playersList.filter((p) => p.gender === "w");
    if (expTourFilter === "CHALLENGER") {
      return playersList.filter((p) => p.tour === "CHALLENGER" || (p.gender === "m" && (p.rank ?? 999) > 90));
    }
    return playersList.filter((p) => p.gender === "m");
  }, [playersList, expTourFilter]);

  const [playerAId, setPlayerAId] = useState<string>("");
  const [playerBId, setPlayerBId] = useState<string>("");

  const activePlayerA = useMemo(() => {
    const found = explorerPool.find((p) => p.id === playerAId) || playersList.find((p) => p.id === playerAId);
    if (found && (expTourFilter === "WTA" ? found.gender === "w" : found.gender === "m")) return found;
    return explorerPool[0] || playersList[0] || null;
  }, [explorerPool, playersList, playerAId, expTourFilter]);

  const activePlayerB = useMemo(() => {
    const g = activePlayerA?.gender || (expTourFilter === "WTA" ? "w" : "m");
    const sameGender = playersList.filter((p) => p.gender === g && p.id !== activePlayerA?.id);
    const found = sameGender.find((p) => p.id === playerBId);
    if (found) return found;
    return sameGender[0] || null;
  }, [playersList, activePlayerA, playerBId, expTourFilter]);

  const marqueePresets = useMemo(() => {
    const byName = (sub: string) => playersList.find((p) => p.name.toLowerCase().includes(sub));
    const candidates: Array<{ label: string; a: string; b: string; surf: TennisSurface; tour: "ATP" | "WTA" }> = [
      { label: "Sinner vs Alcaraz", a: "jannik sinner", b: "carlos alcaraz", surf: "Hard", tour: "ATP" },
      { label: "Zverev vs Djokovic", a: "alexander zverev", b: "novak djokovic", surf: "Hard", tour: "ATP" },
      { label: "Sabalenka vs Swiatek", a: "aryna sabalenka", b: "iga swiatek", surf: "Clay", tour: "WTA" },
      { label: "Rybakina vs Gauff", a: "elena rybakina", b: "coco gauff", surf: "Hard", tour: "WTA" },
    ];
    return candidates
      .map((c) => {
        const pa = byName(c.a);
        const pb = byName(c.b);
        return pa && pb ? { ...c, pa, pb } : null;
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);
  }, [playersList]);

  const activeExplorerH2H = useMemo<TennisExplorerH2HPair | null>(() => {
    if (!playersPayload || !activePlayerA || !activePlayerB) return null;
    const g = activePlayerA.gender;
    const lo = activePlayerA.id < activePlayerB.id ? activePlayerA.id : activePlayerB.id;
    const hi = activePlayerA.id < activePlayerB.id ? activePlayerB.id : activePlayerA.id;
    return playersPayload.h2hPairs[`${g}__${lo}__${hi}`] || null;
  }, [playersPayload, activePlayerA, activePlayerB]);

  const explorerPreview = useMemo(() => {
    if (!activePlayerA || !activePlayerB || !playersPayload) return null;
    return previewMatchupMarkov(activePlayerA, activePlayerB, expSurface, expBestOf, playersPayload.surfaceMu);
  }, [activePlayerA, activePlayerB, expSurface, expBestOf, playersPayload]);

  // Tournaments available on the current date / tour / surface slice
  const availableTournaments = useMemo(() => {
    if (!matchesPayload) return [] as Array<{ name: string; count: number; tour: TennisTour; surface: TennisSurface }>;
    const map = new Map<string, { name: string; count: number; tour: TennisTour; surface: TennisSurface }>();
    for (const m of matchesPayload.matches) {
      if (selectedDate && selectedDate !== "ALL" && m.date !== selectedDate) continue;
      if (tourFilter !== "ALL" && m.tour !== tourFilter) continue;
      if (surfaceFilter !== "ALL" && m.surface !== surfaceFilter) continue;
      const cur = map.get(m.tournament);
      if (cur) {
        cur.count += 1;
      } else {
        map.set(m.tournament, {
          name: m.tournament,
          count: 1,
          tour: m.tour,
          surface: m.surface,
        });
      }
    }
    return Array.from(map.values()).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  }, [matchesPayload, selectedDate, tourFilter, surfaceFilter]);

  const effectiveTourneyFilter =
    tourneyFilter === "ALL" || availableTournaments.some((t) => t.name === tourneyFilter)
      ? tourneyFilter
      : "ALL";

  const filteredMatches = useMemo(() => {
    if (!matchesPayload) return [];
    const q = search.trim().toLowerCase();
    return matchesPayload.matches.filter((m) => {
      if (selectedDate && selectedDate !== "ALL" && m.date !== selectedDate) return false;
      if (tourFilter !== "ALL" && m.tour !== tourFilter) return false;
      if (surfaceFilter !== "ALL" && m.surface !== surfaceFilter) return false;
      if (effectiveTourneyFilter !== "ALL" && m.tournament !== effectiveTourneyFilter) return false;
      if (q) {
        const hay = `${m.playerA.name} ${m.playerB.name} ${m.tournament} ${m.surface} ${m.round} ${m.playerA.country} ${m.playerB.country}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [matchesPayload, selectedDate, tourFilter, surfaceFilter, effectiveTourneyFilter, search]);

  // Season Calendar filtered events & month groups
  const seasonEvents = useMemo(() => {
    if (!calendarPayload) return [] as TennisCalendarEvent[];
    return calendarPayload.events.filter((e) => e.season === calSeason);
  }, [calendarPayload, calSeason]);

  const filteredCalEvents = useMemo(() => {
    const q = calSearch.trim().toLowerCase();
    return seasonEvents.filter((e) => {
      if (calTour !== "ALL" && e.tour !== calTour) return false;
      if (calSurface !== "ALL" && e.surface !== calSurface) return false;
      if (calLevel !== "ALL") {
        if (calLevel === "1000" && e.level !== "1000" && e.level !== "Finals") return false;
        else if (calLevel !== "1000" && e.level !== calLevel) return false;
      }
      if (calMonth !== 0 && e.month !== calMonth) return false;
      if (q) {
        const hay = `${e.name} ${e.venue || ""} ${e.champion || ""} ${e.defendingChampion || ""} ${e.surface} ${e.level} ${e.tour}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [seasonEvents, calTour, calSurface, calLevel, calMonth, calSearch]);

  const calEventsByMonth = useMemo(() => {
    const map = new Map<number, TennisCalendarEvent[]>();
    for (const ev of filteredCalEvents) {
      const list = map.get(ev.month) || [];
      list.push(ev);
      map.set(ev.month, list);
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0]);
  }, [filteredCalEvents]);

  const jumpToSlateTourney = (tourneyName: string) => {
    setSelectedDate("ALL");
    setTourFilter("ALL");
    setSurfaceFilter("ALL");
    setTourneyFilter(tourneyName);
    setSubTab("slate");
  };

  const trackPlay = (
    id: string,
    m: TennisMatch,
    market: SinglePlayMarket,
    sideLabel: string,
    odds: number | null,
    modelProbPct: number,
    units: number
  ) => {
    onTogglePlay({
      id,
      sport: "TENNIS",
      gameId: m.matchId,
      date: m.date,
      matchup: `${m.playerA.name} vs ${m.playerB.name}`,
      market,
      sideLabel,
      odds,
      modelProb: modelProbPct,
      units,
    });
  };

  // Build Suggested Tennis Plays
  const suggestedPlays = useMemo(() => {
    const out: Array<{
      id: string;
      match: TennisMatch;
      market: SinglePlayMarket;
      badge: string;
      pickLabel: string;
      modelProb: number;
      edgePct: number | null;
      odds: number;
      grade: string;
      units: number;
      subDetail: string;
      sortScore: number;
    }> = [];

    for (const m of filteredMatches) {
      if (m.status === "final") continue;
      const w = m.predictions.winner;
      const favIsA = w.pickSide === "A";
      const favName = favIsA ? m.playerA.name : m.playerB.name;
      const mlOdds = favIsA
        ? w.vegasOddsA ?? w.fairOddsA
        : w.vegasOddsB ?? w.fairOddsB;
      const mlEdge = favIsA ? w.edgeA : w.edgeB;

      // Moneyline winner pick
      const mlPassesEdge = mlEdge !== null ? mlEdge >= minEdge : w.pickProb >= minProb;
      if (w.pickProb >= minProb && mlPassesEdge && mlOdds >= minOdds && mlOdds <= maxOdds) {
        out.push({
          id: `ten-ml-${m.matchId}`,
          match: m,
          market: "Moneyline",
          badge: `${m.tour} · ML`,
          pickLabel: `${favName} (${fmtOdds(mlOdds)})`,
          modelProb: w.pickProb,
          edgePct: mlEdge,
          odds: mlOdds,
          grade: w.grade,
          units: w.units,
          subDetail: `${m.tournament} (${m.surface}) · Model ${w.pickProb.toFixed(1)}% · Fair ${fmtOdds(
            favIsA ? w.fairOddsA : w.fairOddsB
          )}`,
          sortScore: (mlEdge !== null ? mlEdge * 5 : 0) + w.pickProb,
        });
      }

      // Player Wins a Set (>= 70% high-prob or edge)
      const ew = m.predictions.eachWinsSet;
      const setFavIsA = ew.pAWinsSet >= ew.pBWinsSet;
      const setFavProb = Math.max(ew.pAWinsSet, ew.pBWinsSet);
      const setFavOdds = setFavIsA ? ew.fairOddsA : ew.fairOddsB;
      const setFavName = setFavIsA ? m.playerA.name : m.playerB.name;
      if (setFavProb >= Math.max(minProb, 68) && setFavOdds >= minOdds && setFavOdds <= maxOdds) {
        out.push({
          id: `ten-winset-${m.matchId}`,
          match: m,
          market: "Player Wins a Set",
          badge: "WIN ≥1 SET",
          pickLabel: `${setFavName} +1.5 Sets (${fmtOdds(setFavOdds)})`,
          modelProb: setFavProb,
          edgePct: null,
          odds: setFavOdds,
          grade: setFavProb >= 80 ? "A" : "B+",
          units: 1.0,
          subDetail: `${m.playerA.name} vs ${m.playerB.name} · Model ${setFavProb.toFixed(1)}%`,
          sortScore: setFavProb - 6,
        });
      }

      // Both Win a Set
      const bw = m.predictions.bothWinSet;
      const bwYes = bw.yesProb >= bw.noProb;
      const bwProb = Math.max(bw.yesProb, bw.noProb);
      const bwOdds = bwYes ? bw.fairOddsYes : bw.fairOddsNo;
      if (bwProb >= Math.max(minProb, 60) && bwOdds >= minOdds && bwOdds <= maxOdds) {
        out.push({
          id: `ten-bothset-${m.matchId}`,
          match: m,
          market: "Both Win a Set",
          badge: "BOTH WIN SET",
          pickLabel: `Both Win a Set: ${bw.pick} (${fmtOdds(bwOdds)})`,
          modelProb: bwProb,
          edgePct: null,
          odds: bwOdds,
          grade: bwProb >= 66 ? "A-" : "B+",
          units: 0.75,
          subDetail: `${m.playerA.name} vs ${m.playerB.name} · Exp Sets ${m.predictions.totalSets.expectedSets.toFixed(2)}`,
          sortScore: bwProb - 8,
        });
      }

      // Total Games
      const tg = m.predictions.totalGames;
      const tgProb = tg.keyPick === "OVER" ? tg.keyOverProb : tg.keyUnderProb;
      const tgLineObj = tg.gameLines.find((gl) => gl.line === tg.keyLine);
      const vTotOdds =
        m.vegas && tg.keyPick === "OVER"
          ? m.vegas.overOdds
          : m.vegas && tg.keyPick === "UNDER"
            ? m.vegas.underOdds
            : null;
      const tgOdds = vTotOdds ?? (tg.keyPick === "OVER" ? tgLineObj?.overFairOdds ?? -110 : tgLineObj?.underFairOdds ?? -110);
      const tgEdge = m.vegas?.totEdgePct ?? null;
      const tgPasses = tgEdge !== null ? tgEdge >= minEdge : tgProb >= minProb;
      if (tgPasses && tgOdds >= minOdds && tgOdds <= maxOdds) {
        out.push({
          id: `ten-totg-${m.matchId}`,
          match: m,
          market: "Over/Under",
          badge: "TOTAL GAMES",
          pickLabel: `${tg.keyPick} ${tg.keyLine} Games (${fmtOdds(tgOdds)})`,
          modelProb: tgProb,
          edgePct: tgEdge,
          odds: tgOdds,
          grade: tgEdge !== null && tgEdge >= 4 ? "A" : "B+",
          units: 0.75,
          subDetail: `${m.playerA.name} vs ${m.playerB.name} · Proj ${tg.expectedGames.toFixed(1)} games`,
          sortScore: (tgEdge !== null ? tgEdge * 5 : 0) + tgProb - 4,
        });
      }
    }

    return out.sort((a, b) => b.sortScore - a.sortScore).slice(0, 10);
  }, [filteredMatches, minProb, minEdge, minOdds, maxOdds]);

  const filteredTablePlayers = useMemo(() => {
    const q = expSearch.trim().toLowerCase();
    return explorerPool.filter((p) => {
      if (!q) return true;
      return `${p.name} ${p.country} ${p.tour}`.toLowerCase().includes(q);
    });
  }, [explorerPool, expSearch]);

  if (!matchesPayload) {
    return (
      <div className="panel" style={{ padding: "24px" }}>
        <h2 className="section-title">Tennis Analytics Pipeline</h2>
        <p className="section-sub">
          Tennis data payload is being generated. Run <code>pipelines/tennis/run_all_tennis.py</code> to populate matches, H2H, and tournament histories.
        </p>
      </div>
    );
  }

  const { summary } = matchesPayload;
  const maxPermImp = researchPayload?.topFeatures?.[0]?.importance || 0.0084;

  return (
    <div className="ten-hub">
      {/* Sub-navigation bar matching NHL / CBB / Soccer */}
      <div className="subtab-bar">
        {(
          [
            { id: "slate", label: "Matches & Predictions" },
            { id: "calendar", label: "Tourney Schedule" },
            { id: "explorer", label: "Player & H2H Explorer" },
            { id: "research", label: "Model Lab & What Matters" },
          ] as Array<{ id: TennisSubTab; label: string }>
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            id={`ten-subtab-${t.id}`}
            className={`subtab-btn ${subTab === t.id ? "active" : ""}`}
            onClick={() => setSubTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ======================== SUBTAB 1: MATCHES & PREDICTIONS ======================== */}
      {subTab === "slate" && (
        <>
          {/* KPI Strip */}
          <div className="ten-kpi-grid">
            <div className="ten-kpi-card">
              <span className="ten-kpi-lbl">Upcoming &amp; Live</span>
              <strong className="ten-kpi-val">{summary.upcomingCount + summary.liveCount}</strong>
              <span className="ten-kpi-sub">
                {summary.tours.ATP} ATP · {summary.tours.WTA} WTA · {summary.tours.CHALLENGER} CH
              </span>
            </div>
            <div className="ten-kpi-card">
              <span className="ten-kpi-lbl">Slate Matches</span>
              <strong className="ten-kpi-val">{summary.totalMatches}</strong>
              <span className="ten-kpi-sub">{summary.finalCount} Recent Finals Shown</span>
            </div>
            <div className="ten-kpi-card">
              <span className="ten-kpi-lbl">5 Markets / Match</span>
              <strong className="ten-kpi-val">ML · Sets · Games</strong>
              <span className="ten-kpi-sub">+ Each Wins Set &amp; Both Win Set</span>
            </div>
            <div className="ten-kpi-card">
              <span className="ten-kpi-lbl">Walk-Forward Test</span>
              <strong className="ten-kpi-val">{summary.testAcc.toFixed(1)}%</strong>
              <span className="ten-kpi-sub">{summary.testMatches.toLocaleString()} test matches</span>
            </div>
            <div className="ten-kpi-card">
              <span className="ten-kpi-lbl">Sportsbook Odds</span>
              <strong className="ten-kpi-val">{summary.hasVegasOdds ? "Live Books" : "Fair Odds"}</strong>
              <span className="ten-kpi-sub">
                {summary.hasVegasOdds ? "DraftKings / US Books" : "Offseason (No Active Book Slate)"}
              </span>
            </div>
          </div>

          {/* Offseason Context Banner */}
          {(summary.upcomingCount < 5 || !summary.hasVegasOdds) && (
            <div className="ten-offseason-banner">
              <div>
                <strong>Mid-December Tour Offseason:</strong> Only year-end events like the{" "}
                <em>Next Gen ATP Finals</em> and late Challengers are active this week, so sportsbook odds are sparse until
                the 2027 ATP/WTA swings begin. Check the full year&apos;s draws in{" "}
                <button
                  type="button"
                  className="ten-inline-link"
                  onClick={() => setSubTab("calendar")}
                >
                  Tourney Schedule
                </button>{" "}
                or simulate any top {playersPayload?.playerCount ?? 120} stars in{" "}
                <button
                  type="button"
                  className="ten-inline-link"
                  onClick={() => setSubTab("explorer")}
                >
                  Player &amp; H2H Explorer →
                </button>
              </div>
            </div>
          )}

          {/* Date Selector Bar & Tour/Surface/Tournament Filters */}
          <div className="panel ten-controls-card">
            <div className="cbb-date-bar" role="tablist" aria-label="Tennis slate dates">
              {matchesPayload.dates.map((d) => {
                const active = selectedDate === d.date;
                const kicker = d.isToday ? "TODAY · LIVE" : d.isYesterday ? "YESTERDAY" : "SLATE";
                return (
                  <button
                    key={d.date}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    className={`cbb-date-card ${active ? "active" : ""} ${d.isToday ? "is-today" : ""}`}
                    onClick={() => setSelectedDate(d.date)}
                  >
                    <span className="cbb-dc-kicker">
                      {d.isToday && <span className="cbb-dc-dot" />}
                      {kicker}
                    </span>
                    <div className="cbb-dc-main">
                      <span className="cbb-dc-date">{d.label.replace(/^TODAY · |^YESTERDAY \([^)]+\) · /, "")}</span>
                      <span className="cbb-dc-count">{d.count}</span>
                    </div>
                  </button>
                );
              })}

              <button
                type="button"
                role="tab"
                aria-selected={selectedDate === "ALL"}
                className={`cbb-date-card ${selectedDate === "ALL" ? "active" : ""}`}
                onClick={() => setSelectedDate("ALL")}
              >
                <span className="cbb-dc-kicker">ALL DATES</span>
                <div className="cbb-dc-main">
                  <span className="cbb-dc-date">Full Slate</span>
                  <span className="cbb-dc-count">{matchesPayload.matches.length}</span>
                </div>
              </button>
            </div>

            <div className="ten-filter-row">
              <div className="ten-pill-group">
                {(["ALL", "ATP", "WTA", "CHALLENGER"] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    className={`ten-filter-pill ${tourFilter === t ? "active" : ""}`}
                    onClick={() => setTourFilter(t)}
                  >
                    {t === "ALL" ? "All Tours" : t}
                  </button>
                ))}
              </div>

              <div className="ten-pill-group">
                {(["ALL", "Hard", "Clay", "Grass"] as const).map((s) => (
                  <button
                    key={s}
                    type="button"
                    className={`ten-filter-pill ${surfaceFilter === s ? "active" : ""}`}
                    onClick={() => setSurfaceFilter(s)}
                  >
                    {s === "ALL" ? "All Surfaces" : s}
                  </button>
                ))}
              </div>

              <select
                id="ten-tourney-select"
                className="ten-tourney-select"
                aria-label="Filter by tournament"
                value={effectiveTourneyFilter}
                onChange={(e) => setTourneyFilter(e.target.value)}
              >
                <option value="ALL">
                  All Tournaments ({availableTournaments.reduce((acc, t) => acc + t.count, 0)})
                </option>
                {availableTournaments.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name} · {t.tour} ({t.count})
                  </option>
                ))}
              </select>

              <input
                type="text"
                className="cbb-search-input"
                placeholder="Search player, tournament, round..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>

            {availableTournaments.length > 1 && (
              <div className="ten-tourney-chips" role="group" aria-label="Quick tournament selector">
                <span className="ten-tc-lbl">Active Tournaments:</span>
                <button
                  type="button"
                  className={`ten-tc-chip ${effectiveTourneyFilter === "ALL" ? "active" : ""}`}
                  onClick={() => setTourneyFilter("ALL")}
                >
                  All ({availableTournaments.reduce((acc, t) => acc + t.count, 0)})
                </button>
                {availableTournaments.map((t) => (
                  <button
                    key={t.name}
                    type="button"
                    className={`ten-tc-chip ${effectiveTourneyFilter === t.name ? "active" : ""}`}
                    onClick={() => setTourneyFilter(t.name)}
                  >
                    <span className={`ten-tc-dot ${surfBadgeClass(t.surface)}`} />
                    <span>{t.name}</span>
                    <span className="ten-tc-cnt">{t.count}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Suggested Tennis Plays + SavedFilterBar */}
          <div className="panel cbb-suggested-panel">
            <div className="cbb-suggested-head">
              <div>
                <h2 className="section-title">
                  Suggested Tennis Angles ({suggestedPlays.length})
                </h2>
                <p className="section-sub">
                  Scanning Winner ML, Player Wins ≥1 Set, Both Win a Set &amp; Total Games O/U
                </p>
              </div>
              <button
                type="button"
                className="cbb-rules-toggle-btn"
                onClick={() => setShowRules((v) => !v)}
              >
                {showRules ? "Hide Filter Rules" : "Show Filter Rules"}
              </button>
            </div>

            {showRules && (
              <div className="rules-bar">
                <div className="rules-grid">
                  <label className="rule-field">
                    <span>Min Model Prob (%)</span>
                    <input
                      type="number"
                      className="rule-input"
                      value={minProb}
                      min={50}
                      max={95}
                      onChange={(e) => setMinProb(Number(e.target.value) || 50)}
                    />
                  </label>
                  <label className="rule-field">
                    <span>Min Vegas Edge (%)</span>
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
                      onChange={(e) => setMinOdds(Number(e.target.value) || -500)}
                    />
                  </label>
                  <label className="rule-field">
                    <span>Max Odds</span>
                    <input
                      type="number"
                      className="rule-input"
                      value={maxOdds}
                      onChange={(e) => setMaxOdds(Number(e.target.value) || 500)}
                    />
                  </label>
                </div>

                <SavedFilterBar
                  scope="tennis"
                  currentConfig={{
                    minProb,
                    minEdge,
                    minOdds,
                    maxOdds,
                    tourFilter,
                    surfaceFilter,
                    tourneyFilter: effectiveTourneyFilter,
                  }}
                  onApplyConfig={applyFilterConfig}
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
                            {sp.modelProb.toFixed(1)}% · {sp.grade}
                          </span>
                          <button
                            type="button"
                            className={`add-play-btn ${checked ? "added" : ""}`}
                            title={parlayMode ? "Add leg to Parlay Builder" : "Track in My Plays"}
                            onClick={() =>
                              trackPlay(
                                sp.id,
                                sp.match,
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
                        <span className="cbb-edge-pill">
                          {sp.edgePct !== null ? `+${sp.edgePct.toFixed(1)}% Edge` : "Model Fair Spot"}
                        </span>
                        <span className="cbb-units-pill">
                          {sp.units.toFixed(2)}u{stake ? ` · $${stake}` : ""}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="cbb-empty-sug">
                No upcoming matches pass the current filters — click &quot;All Dates&quot; or adjust odds/probability thresholds above.
              </div>
            )}
          </div>

          {/* Match Cards List */}
          {filteredMatches.length > 0 ? (
            <div className="ten-matches-grid">
              {filteredMatches.map((m) => {
                const { playerA, playerB, h2h, predictions: pred } = m;
                const w = pred.winner;
                const isOpen = Boolean(expandedDetails[m.matchId]);
                const activeDetTab = detailTabs[m.matchId] || "h2h";
                const activeSurf = cardSurfaceView[m.matchId] || m.surface;
                const favA = w.pA >= w.pB;

                const mlAId = `ten-ml-a-${m.matchId}`;
                const mlBId = `ten-ml-b-${m.matchId}`;
                const setsId = `ten-sets-${m.matchId}`;
                const totId = `ten-tot-${m.matchId}`;
                const aSetId = `ten-aset-${m.matchId}`;
                const bSetId = `ten-bset-${m.matchId}`;
                const bothId = `ten-both-${m.matchId}`;

                const setLine0 = pred.totalSets.setLines[0];
                const setsSide = setLine0 && setLine0.overProb >= 50 ? `Over ${setLine0.line} Sets` : `Under ${setLine0?.line ?? 2.5} Sets`;
                const setsProb = setLine0 ? Math.max(setLine0.overProb, setLine0.underProb) : 50;
                const setsOdds = setLine0 ? (setLine0.overProb >= 50 ? setLine0.overFairOdds : setLine0.underFairOdds) : -110;

                const tg = pred.totalGames;
                const tgLine = tg.gameLines.find((x) => x.line === tg.keyLine);
                const tgProb = tg.keyPick === "OVER" ? tg.keyOverProb : tg.keyUnderProb;
                const tgOdds =
                  (m.vegas && tg.keyPick === "OVER" ? m.vegas.overOdds : null) ??
                  (m.vegas && tg.keyPick === "UNDER" ? m.vegas.underOdds : null) ??
                  (tg.keyPick === "OVER" ? tgLine?.overFairOdds ?? -110 : tgLine?.underFairOdds ?? -110);

                const bw = pred.bothWinSet;
                const bwOdds = bw.pick === "Yes" ? bw.fairOddsYes : bw.fairOddsNo;
                const bwProb = Math.max(bw.yesProb, bw.noProb);

                const thA = playerA.tourneyHistory;
                const thB = playerB.tourneyHistory;

                return (
                  <article key={m.matchId} className="ten-match-card" id={`ten-card-${m.matchId}`}>
                    {/* Card Header Strip */}
                    <div className="ten-card-head">
                      <div className="ten-card-badges">
                        <span className={`ten-tour-pill ${tourBadgeClass(m.tour)}`}>{m.tour}</span>
                        <span className={`ten-surf-pill ${surfBadgeClass(m.surface)}`}>
                          {m.surface}
                          {m.indoor ? " · Indoor" : ""}
                        </span>
                        <span className="ten-tourney-name">{m.tournament}</span>
                        <span className="ten-round-pill">{m.round}</span>
                        <span className="ten-bo-pill">BO{m.bestOf}</span>
                      </div>
                      <div className="ten-card-right-badges">
                        <span className="ten-h2h-mini">
                          H2H {h2h.total > 0 ? `${h2h.aWins}–${h2h.bWins}` : "0–0 (First Meeting)"}
                        </span>
                        {m.status === "final" && m.actual ? (
                          <span className="ten-final-pill">FINAL · {m.actual.score}</span>
                        ) : m.status === "live" ? (
                          <span className="ten-live-pill">LIVE</span>
                        ) : (
                          <span className="ten-time-pill">
                            {m.date} · {m.startTimeEt}
                          </span>
                        )}
                      </div>
                    </div>

                    {m.formatNote && <div className="ten-format-note">ℹ️ {m.formatNote}</div>}

                    {/* Players Comparison Header */}
                    <div className="ten-players-head">
                      {/* Player A */}
                      <div className={`ten-player-col ${favA ? "fav" : ""}`}>
                        <div className="ten-p-top">
                          <span className="ten-rank-pill">
                            {playerA.rank ? `#${playerA.rank}` : "Unranked"}
                          </span>
                          {playerA.country && <span className="ten-ioc">{playerA.country}</span>}
                          <span className="ten-hand-pill">{playerA.hand}-Hand</span>
                          {favA && <span className="ten-pick-tag">MODEL PICK</span>}
                          {m.actual?.winnerSide === "A" && <span className="ten-won-tag">WINNER</span>}
                        </div>
                        <div className="ten-p-name-row">
                          <h3 className="ten-p-name">{playerA.name}</h3>
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(mlAId) ? "added" : ""}`}
                            title={parlayMode ? "Add ML to Parlay Builder" : "Track ML in My Plays"}
                            onClick={() =>
                              trackPlay(
                                mlAId,
                                m,
                                "Moneyline",
                                `${playerA.name} ML (${fmtOdds(w.vegasOddsA ?? w.fairOddsA)})`,
                                w.vegasOddsA ?? w.fairOddsA,
                                w.pA,
                                w.units
                              )
                            }
                          >
                            {activeCheckedIds.has(mlAId) ? "✓" : "+"}
                          </button>
                        </div>
                        <div className="ten-p-meta">
                          <span>{m.surface} Elo: <strong>{playerA.eloSurface.toFixed(0)}</strong></span>
                          <span>· Overall: {playerA.eloOverall.toFixed(0)}</span>
                          <span>· L10: {playerA.l10Record}</span>
                          <span>· Ret: {playerA.surfaceStats[m.surface].rpw.toFixed(1)}%</span>
                        </div>
                        <div className="ten-p-odds-row">
                          <span className={`ten-win-pct mono ${scoreColorClass(w.pA)}`}>{w.pA.toFixed(1)}%</span>
                          <span className="ten-fair-ml">Fair {fmtOdds(w.fairOddsA)}</span>
                          {w.vegasOddsA !== null && (
                            <span className="ten-vegas-ml">
                              Book <strong>{fmtOdds(w.vegasOddsA)}</strong>
                              {w.edgeA !== null ? ` (${w.edgeA >= 0 ? "+" : ""}${w.edgeA.toFixed(1)}%)` : ""}
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Center Divider + Win Prob Split Bar */}
                      <div className="ten-vs-col">
                        <span className="ten-vs-badge">VS</span>
                        <div className="ten-prob-bar" aria-label="Win probability split">
                          <div className="ten-prob-a" style={{ width: `${w.pA}%` }} />
                          <div className="ten-prob-b" style={{ width: `${w.pB}%` }} />
                        </div>
                        <span className="ten-grade-chip">
                          Grade {w.grade} · {w.units.toFixed(2)}u
                        </span>
                      </div>

                      {/* Player B */}
                      <div className={`ten-player-col right ${!favA ? "fav" : ""}`}>
                        <div className="ten-p-top right">
                          {m.actual?.winnerSide === "B" && <span className="ten-won-tag">WINNER</span>}
                          {!favA && <span className="ten-pick-tag">MODEL PICK</span>}
                          <span className="ten-hand-pill">{playerB.hand}-Hand</span>
                          {playerB.country && <span className="ten-ioc">{playerB.country}</span>}
                          <span className="ten-rank-pill">
                            {playerB.rank ? `#${playerB.rank}` : "Unranked"}
                          </span>
                        </div>
                        <div className="ten-p-name-row right">
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(mlBId) ? "added" : ""}`}
                            title={parlayMode ? "Add ML to Parlay Builder" : "Track ML in My Plays"}
                            onClick={() =>
                              trackPlay(
                                mlBId,
                                m,
                                "Moneyline",
                                `${playerB.name} ML (${fmtOdds(w.vegasOddsB ?? w.fairOddsB)})`,
                                w.vegasOddsB ?? w.fairOddsB,
                                w.pB,
                                w.units
                              )
                            }
                          >
                            {activeCheckedIds.has(mlBId) ? "✓" : "+"}
                          </button>
                          <h3 className="ten-p-name">{playerB.name}</h3>
                        </div>
                        <div className="ten-p-meta right">
                          <span>{m.surface} Elo: <strong>{playerB.eloSurface.toFixed(0)}</strong></span>
                          <span>· Overall: {playerB.eloOverall.toFixed(0)}</span>
                          <span>· L10: {playerB.l10Record}</span>
                          <span>· Ret: {playerB.surfaceStats[m.surface].rpw.toFixed(1)}%</span>
                        </div>
                        <div className="ten-p-odds-row right">
                          {w.vegasOddsB !== null && (
                            <span className="ten-vegas-ml">
                              Book <strong>{fmtOdds(w.vegasOddsB)}</strong>
                              {w.edgeB !== null ? ` (${w.edgeB >= 0 ? "+" : ""}${w.edgeB.toFixed(1)}%)` : ""}
                            </span>
                          )}
                          <span className="ten-fair-ml">Fair {fmtOdds(w.fairOddsB)}</span>
                          <span className={`ten-win-pct mono ${scoreColorClass(w.pB)}`}>{w.pB.toFixed(1)}%</span>
                        </div>
                      </div>
                    </div>

                    {/* 5-Model Prediction Matrix */}
                    <div className="ten-five-grid">
                      {/* 1. Winner */}
                      <div className="ten-mkt-box">
                        <div className="ten-mkt-top">
                          <span className="ten-mkt-title">1. Match Winner</span>
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(favA ? mlAId : mlBId) ? "added" : ""}`}
                            onClick={() =>
                              trackPlay(
                                favA ? mlAId : mlBId,
                                m,
                                "Moneyline",
                                `${favA ? playerA.name : playerB.name} ML (${fmtOdds(
                                  favA ? w.vegasOddsA ?? w.fairOddsA : w.vegasOddsB ?? w.fairOddsB
                                )})`,
                                favA ? w.vegasOddsA ?? w.fairOddsA : w.vegasOddsB ?? w.fairOddsB,
                                w.pickProb,
                                w.units
                              )
                            }
                          >
                            {activeCheckedIds.has(favA ? mlAId : mlBId) ? "✓" : "+"}
                          </button>
                        </div>
                        <div className="ten-mkt-main">{favA ? playerA.name : playerB.name}</div>
                        <div className="ten-mkt-sub mono">
                          {w.pickProb.toFixed(1)}% · Fair {fmtOdds(favA ? w.fairOddsA : w.fairOddsB)}
                        </div>
                      </div>

                      {/* 2. Total Sets */}
                      <div className="ten-mkt-box">
                        <div className="ten-mkt-top">
                          <span className="ten-mkt-title">2. Total Sets</span>
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(setsId) ? "added" : ""}`}
                            onClick={() =>
                              trackPlay(setsId, m, "Total Sets", `${setsSide} (${fmtOdds(setsOdds)})`, setsOdds, setsProb, 0.75)
                            }
                          >
                            {activeCheckedIds.has(setsId) ? "✓" : "+"}
                          </button>
                        </div>
                        <div className="ten-mkt-main">Exp {pred.totalSets.expectedSets.toFixed(2)} Sets</div>
                        <div className="ten-mkt-sub mono">
                          {setsSide}: {setsProb.toFixed(1)}% ({fmtOdds(setsOdds)})
                        </div>
                        <div className="ten-exact-pills">
                          {pred.totalSets.exactScores.slice(0, 4).map((es) => (
                            <span key={es.score} className="ten-exact-chip">
                              {es.score} <strong>{es.prob.toFixed(0)}%</strong>
                            </span>
                          ))}
                        </div>
                      </div>

                      {/* 3. Total Games */}
                      <div className="ten-mkt-box">
                        <div className="ten-mkt-top">
                          <span className="ten-mkt-title">3. Total Games</span>
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(totId) ? "added" : ""}`}
                            onClick={() =>
                              trackPlay(
                                totId,
                                m,
                                "Over/Under",
                                `${tg.keyPick} ${tg.keyLine} Games (${fmtOdds(tgOdds)})`,
                                tgOdds,
                                tgProb,
                                0.75
                              )
                            }
                          >
                            {activeCheckedIds.has(totId) ? "✓" : "+"}
                          </button>
                        </div>
                        <div className="ten-mkt-main">Exp {tg.expectedGames.toFixed(1)} Games</div>
                        <div className="ten-mkt-sub mono">
                          {tg.keyPick} {tg.keyLine}: {tgProb.toFixed(1)}% ({fmtOdds(tgOdds)})
                        </div>
                      </div>

                      {/* 4. Each Player Wins a Set */}
                      <div className="ten-mkt-box">
                        <div className="ten-mkt-top">
                          <span className="ten-mkt-title">4. Each Wins ≥1 Set</span>
                        </div>
                        <div className="ten-set-split-rows">
                          <div className="ten-set-split-row">
                            <span className="ten-ss-name">{playerA.name.split(" ").slice(-1)[0]}</span>
                            <span className="ten-ss-prob mono">{pred.eachWinsSet.pAWinsSet.toFixed(1)}%</span>
                            <button
                              type="button"
                              className={`add-play-btn sm ${activeCheckedIds.has(aSetId) ? "added" : ""}`}
                              onClick={() =>
                                trackPlay(
                                  aSetId,
                                  m,
                                  "Player Wins a Set",
                                  `${playerA.name} Wins ≥1 Set (${fmtOdds(pred.eachWinsSet.fairOddsA)})`,
                                  pred.eachWinsSet.fairOddsA,
                                  pred.eachWinsSet.pAWinsSet,
                                  1.0
                                )
                              }
                            >
                              {activeCheckedIds.has(aSetId) ? "✓" : "+"}
                            </button>
                          </div>
                          <div className="ten-set-split-row">
                            <span className="ten-ss-name">{playerB.name.split(" ").slice(-1)[0]}</span>
                            <span className="ten-ss-prob mono">{pred.eachWinsSet.pBWinsSet.toFixed(1)}%</span>
                            <button
                              type="button"
                              className={`add-play-btn sm ${activeCheckedIds.has(bSetId) ? "added" : ""}`}
                              onClick={() =>
                                trackPlay(
                                  bSetId,
                                  m,
                                  "Player Wins a Set",
                                  `${playerB.name} Wins ≥1 Set (${fmtOdds(pred.eachWinsSet.fairOddsB)})`,
                                  pred.eachWinsSet.fairOddsB,
                                  pred.eachWinsSet.pBWinsSet,
                                  1.0
                                )
                              }
                            >
                              {activeCheckedIds.has(bSetId) ? "✓" : "+"}
                            </button>
                          </div>
                        </div>
                      </div>

                      {/* 5. Both Players Win a Set + Set 1 */}
                      <div className="ten-mkt-box">
                        <div className="ten-mkt-top">
                          <span className="ten-mkt-title">5. Both Win a Set</span>
                          <button
                            type="button"
                            className={`add-play-btn ${activeCheckedIds.has(bothId) ? "added" : ""}`}
                            onClick={() =>
                              trackPlay(
                                bothId,
                                m,
                                "Both Win a Set",
                                `Both Win a Set: ${bw.pick} (${fmtOdds(bwOdds)})`,
                                bwOdds,
                                bwProb,
                                0.75
                              )
                            }
                          >
                            {activeCheckedIds.has(bothId) ? "✓" : "+"}
                          </button>
                        </div>
                        <div className="ten-mkt-main">
                          Yes {bw.yesProb.toFixed(1)}% · No {bw.noProb.toFixed(1)}%
                        </div>
                        <div className="ten-mkt-sub mono">
                          Fair Yes {fmtOdds(bw.fairOddsYes)} · Set 1: {pred.set1Winner.pickSide === "A" ? playerA.name.split(" ").slice(-1)[0] : playerB.name.split(" ").slice(-1)[0]} {Math.max(pred.set1Winner.pA, pred.set1Winner.pB).toFixed(0)}%
                        </div>
                      </div>
                    </div>

                    {/* Always-visible History Summary Strip */}
                    <div className="ten-history-strip">
                      <div className="ten-hs-item">
                        <span className="ten-hs-lbl">Career H2H:</span>{" "}
                        {h2h.total > 0 ? (
                          <span>
                            <strong>
                              {playerA.name} {h2h.aWins}–{h2h.bWins} {playerB.name}
                            </strong>{" "}
                            ({m.surface}: {h2h.bySurface[m.surface].aWins}–{h2h.bySurface[m.surface].bWins})
                          </span>
                        ) : (
                          <span>First career meeting (0–0)</span>
                        )}
                      </div>
                      <div className="ten-hs-item">
                        <span className="ten-hs-lbl">Event History:</span>{" "}
                        <span>
                          {playerA.name.split(" ").slice(-1)[0]}{" "}
                          <strong>
                            {thA.wins}–{thA.losses}
                          </strong>{" "}
                          ({thA.bestRound}) · {playerB.name.split(" ").slice(-1)[0]}{" "}
                          <strong>
                            {thB.wins}–{thB.losses}
                          </strong>{" "}
                          ({thB.bestRound})
                        </span>
                      </div>
                      <button
                        type="button"
                        className="ten-expand-btn"
                        onClick={() =>
                          setExpandedDetails((prev) => ({
                            ...prev,
                            [m.matchId]: !isOpen,
                          }))
                        }
                      >
                        {isOpen ? "Hide Details ▲" : "H2H, Tourney History & Surface Stats ▼"}
                      </button>
                    </div>

                    {/* Expandable Details Drawer */}
                    {isOpen && (
                      <div className="ten-details-drawer">
                        <div className="ten-det-tabs">
                          {(
                            [
                              { id: "h2h", label: `H2H History (${h2h.total})` },
                              { id: "tourney", label: "Tournament History" },
                              { id: "surface", label: "Surface Stats & Form" },
                              { id: "setsGames", label: "Sets & Games Ladder" },
                            ] as Array<{ id: MatchDetailTab; label: string }>
                          ).map((dt) => (
                            <button
                              key={dt.id}
                              type="button"
                              className={`ten-det-tab ${activeDetTab === dt.id ? "active" : ""}`}
                              onClick={() =>
                                setDetailTabs((prev) => ({
                                  ...prev,
                                  [m.matchId]: dt.id,
                                }))
                              }
                            >
                              {dt.label}
                            </button>
                          ))}
                        </div>

                        {/* Tab A: H2H History */}
                        {activeDetTab === "h2h" && (
                          <div className="ten-det-pane">
                            <div className="ten-h2h-splits">
                              <div className="ten-h2h-split-box overall">
                                <span>Overall</span>
                                <strong className="mono">
                                  {playerA.name.split(" ").slice(-1)[0]} {h2h.aWins}–{h2h.bWins}{" "}
                                  {playerB.name.split(" ").slice(-1)[0]}
                                </strong>
                              </div>
                              {(["Hard", "Clay", "Grass"] as TennisSurface[]).map((sf) => (
                                <div key={sf} className="ten-h2h-split-box">
                                  <span>{sf}</span>
                                  <strong className="mono">
                                    {h2h.bySurface[sf].aWins}–{h2h.bySurface[sf].bWins}
                                  </strong>
                                </div>
                              ))}
                            </div>

                            {h2h.meetings.length > 0 ? (
                              <div className="ten-table-scroll">
                                <table className="ten-mini-table">
                                  <thead>
                                    <tr>
                                      <th>Date</th>
                                      <th>Tournament</th>
                                      <th>Surface</th>
                                      <th>Round</th>
                                      <th>Winner</th>
                                      <th>Score</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {h2h.meetings.map((mt, idx) => (
                                      <tr key={`${mt.date}-${idx}`}>
                                        <td className="mono">{mt.date}</td>
                                        <td>{mt.tournament}</td>
                                        <td>
                                          <span className={`ten-surf-pill sm ${surfBadgeClass(mt.surface)}`}>
                                            {mt.surface}
                                          </span>
                                        </td>
                                        <td>{mt.round}</td>
                                        <td>
                                          <strong>{mt.winnerName}</strong>
                                        </td>
                                        <td className="mono">{mt.score}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            ) : (
                              <div className="ten-empty-inline">
                                No previous head-to-head meetings recorded between {playerA.name} and {playerB.name}.
                              </div>
                            )}
                          </div>
                        )}

                        {/* Tab B: Career Tournament History */}
                        {activeDetTab === "tourney" && (
                          <div className="ten-det-pane">
                            <div className="ten-th-two-col">
                              <TourneyHistoryCard playerName={playerA.name} hist={thA} />
                              <TourneyHistoryCard playerName={playerB.name} hist={thB} />
                            </div>
                          </div>
                        )}

                        {/* Tab C: Surface Stats & Form */}
                        {activeDetTab === "surface" && (
                          <div className="ten-det-pane">
                            <SurfaceCompareTable
                              nameA={playerA.name}
                              statsA={playerA.surfaceStats}
                              nameB={playerB.name}
                              statsB={playerB.surfaceStats}
                              selectedSurface={activeSurf}
                              onSelectSurface={(s) =>
                                setCardSurfaceView((prev) => ({
                                  ...prev,
                                  [m.matchId]: s,
                                }))
                              }
                              matchSurface={m.surface}
                            />

                            <div className="ten-fatigue-grid">
                              {[playerA, playerB].map((pl) => (
                                <div key={pl.id} className="ten-fatigue-card">
                                  <div className="ten-fat-head">
                                    <strong>{pl.name}</strong>
                                    <span className="mono">
                                      L10: {pl.l10Record} · 7d {pl.min7}m · 14d {pl.min14}m · Rest {pl.restDays}d
                                    </span>
                                  </div>
                                  <div className="ten-recent-list">
                                    {pl.recentMatches.slice(0, 6).map((rm, idx) => (
                                      <div key={`${rm.date}-${idx}`} className="ten-recent-item">
                                        <span className={`ten-wl-pill ${rm.result === "W" ? "win" : "loss"}`}>
                                          {rm.result}
                                        </span>
                                        <span className="ten-rec-opp">
                                          vs {rm.opponent}
                                          {rm.opponentRank ? ` (#${rm.opponentRank})` : ""}
                                        </span>
                                        <span className="ten-rec-meta">
                                          {rm.tournament} ({rm.surface})
                                        </span>
                                        <span className="ten-rec-score mono">{rm.score}</span>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* Tab D: Sets & Games Ladder */}
                        {activeDetTab === "setsGames" && (
                          <div className="ten-det-pane">
                            <div className="ten-ladder-grid">
                              <div>
                                <h4 className="ten-sub-h4">Exact Set Score Distribution</h4>
                                <div className="ten-score-bars">
                                  {pred.totalSets.exactScores.map((es) => (
                                    <div key={es.score} className="ten-score-bar-row">
                                      <span className="mono ten-sb-lbl">{es.score}</span>
                                      <div className="ten-sb-track">
                                        <div className="ten-sb-fill" style={{ width: `${Math.min(100, es.prob * 1.6)}%` }} />
                                      </div>
                                      <span className="mono ten-sb-val">{es.prob.toFixed(1)}%</span>
                                    </div>
                                  ))}
                                </div>

                                <div className="ten-set1-box">
                                  <strong>Set 1 Winner:</strong> {playerA.name} {pred.set1Winner.pA.toFixed(1)}% (
                                  {fmtOdds(pred.set1Winner.fairOddsA)}) vs {playerB.name}{" "}
                                  {pred.set1Winner.pB.toFixed(1)}% ({fmtOdds(pred.set1Winner.fairOddsB)})
                                </div>
                              </div>

                              <div>
                                <h4 className="ten-sub-h4">
                                  Over/Under Total Games Ladder (Exp {pred.totalGames.expectedGames.toFixed(1)})
                                </h4>
                                <table className="ten-mini-table">
                                  <thead>
                                    <tr>
                                      <th>Line</th>
                                      <th>Over %</th>
                                      <th>Over Fair</th>
                                      <th>Under %</th>
                                      <th>Under Fair</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {pred.totalGames.gameLines.map((gl) => (
                                      <tr key={gl.line} className={gl.isVegasLine ? "ten-row-vegas" : ""}>
                                        <td className="mono">
                                          {gl.line}
                                          {gl.isVegasLine ? " ★" : ""}
                                        </td>
                                        <td className="mono">{gl.overProb.toFixed(1)}%</td>
                                        <td className="mono">{fmtOdds(gl.overFairOdds)}</td>
                                        <td className="mono">{gl.underProb.toFixed(1)}%</td>
                                        <td className="mono">{fmtOdds(gl.underFairOdds)}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="panel" style={{ padding: "24px", textAlign: "center" }}>
              <p className="section-sub">
                No matches match the current Date / Tour / Surface filter. Select &quot;Full Slate&quot; or clear filters above.
              </p>
            </div>
          )}
        </>
      )}

      {/* ======================== SUBTAB 2: TOURNEY SCHEDULE (FULL YEAR) ======================== */}
      {subTab === "calendar" && (
        <>
          {!calendarPayload ? (
            <div className="panel" style={{ padding: "24px" }}>
              <p className="section-sub">Tournament calendar data is not loaded yet.</p>
            </div>
          ) : (
            <>
              {/* Season KPI Summary */}
              <div className="ten-kpi-grid">
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Season Shown</span>
                  <strong className="ten-kpi-val">{calSeason}</strong>
                  <span className="ten-kpi-sub">{filteredCalEvents.length} matching events</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Grand Slams</span>
                  <strong className="ten-kpi-val">
                    {filteredCalEvents.filter((e) => e.level === "Grand Slam").length}
                  </strong>
                  <span className="ten-kpi-sub">AO · RG · Wimbledon · US Open</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">1000 &amp; Finals</span>
                  <strong className="ten-kpi-val">
                    {filteredCalEvents.filter((e) => e.level === "1000" || e.level === "Finals").length}
                  </strong>
                  <span className="ten-kpi-sub">Masters / WTA 1000 / Year-End</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Surface Split</span>
                  <strong className="ten-kpi-val">
                    {filteredCalEvents.filter((e) => e.surface === "Hard").length}H ·{" "}
                    {filteredCalEvents.filter((e) => e.surface === "Clay").length}C ·{" "}
                    {filteredCalEvents.filter((e) => e.surface === "Grass").length}G
                  </strong>
                  <span className="ten-kpi-sub">Hard / Clay / Grass</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Active on Slate</span>
                  <strong className="ten-kpi-val">
                    {seasonEvents.filter((e) => e.activeMatchCount > 0).length}
                  </strong>
                  <span className="ten-kpi-sub">Click any active event to view matches</span>
                </div>
              </div>

              {/* Season & Filter Controls */}
              <div className="panel ten-controls-card">
                <div className="ten-cal-top-row">
                  <div className="ten-pill-group" role="tablist" aria-label="Select tennis season">
                    {calendarPayload.seasons.map((yr) => {
                      const cnt = calendarPayload.events.filter((e) => e.season === yr).length;
                      return (
                        <button
                          key={yr}
                          type="button"
                          id={`ten-cal-season-${yr}`}
                          role="tab"
                          aria-selected={calSeason === yr}
                          className={`ten-season-btn ${calSeason === yr ? "active" : ""}`}
                          onClick={() => {
                            setCalSeason(yr);
                            setCalMonth(0);
                          }}
                        >
                          <span>{yr} {yr > Number(calendarPayload.todayDate.slice(0, 4)) ? "Schedule" : "Full Season"}</span>
                          <span className="ten-season-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="ten-pill-group">
                    {(["ALL", "ATP", "WTA", "CHALLENGER"] as const).map((t) => (
                      <button
                        key={t}
                        type="button"
                        className={`ten-filter-pill ${calTour === t ? "active" : ""}`}
                        onClick={() => setCalTour(t)}
                      >
                        {t === "ALL" ? "All Tours" : t}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="ten-filter-row">
                  <div className="ten-pill-group">
                    {(["ALL", "Hard", "Clay", "Grass"] as const).map((s) => (
                      <button
                        key={s}
                        type="button"
                        className={`ten-filter-pill ${calSurface === s ? "active" : ""}`}
                        onClick={() => setCalSurface(s)}
                      >
                        {s === "ALL" ? "All Surfaces" : s}
                      </button>
                    ))}
                  </div>

                  <select
                    id="ten-cal-level-select"
                    className="ten-tourney-select"
                    aria-label="Filter tournament level"
                    value={calLevel}
                    onChange={(e) => setCalLevel(e.target.value)}
                  >
                    <option value="ALL">All Levels</option>
                    <option value="Grand Slam">Grand Slams</option>
                    <option value="1000">1000 / Finals</option>
                    <option value="500">500 Series</option>
                    <option value="250">250 Series</option>
                    <option value="Challenger">Challenger Tour</option>
                  </select>

                  <select
                    id="ten-cal-month-select"
                    className="ten-tourney-select"
                    aria-label="Filter month"
                    value={calMonth}
                    onChange={(e) => setCalMonth(Number(e.target.value))}
                  >
                    <option value={0}>All 12 Months</option>
                    {FULL_MONTH_NAMES.slice(1).map((mName, idx) => (
                      <option key={mName} value={idx + 1}>
                        {mName}
                      </option>
                    ))}
                  </select>

                  <input
                    type="text"
                    className="cbb-search-input"
                    placeholder="Search tournament, city, champion..."
                    value={calSearch}
                    onChange={(e) => setCalSearch(e.target.value)}
                  />
                </div>
              </div>

              {/* Month-by-Month Schedule Groups */}
              {calEventsByMonth.length > 0 ? (
                <div className="ten-cal-months">
                  {calEventsByMonth.map(([mNum, evs]) => (
                    <section key={mNum} className="panel ten-cal-month-card">
                      <div className="ten-cal-month-head">
                        <h3 className="ten-sub-h3" style={{ margin: 0 }}>
                          {FULL_MONTH_NAMES[mNum]} {calSeason}
                        </h3>
                        <span className="ten-cal-month-cnt">{evs.length} events</span>
                      </div>

                      <div className="ten-cal-grid">
                        {evs.map((ev) => (
                          <div
                            key={ev.id}
                            className={`ten-cal-item ${ev.isMajor ? "is-major" : ""} ${
                              ev.status === "active" ? "is-active" : ""
                            }`}
                          >
                            <div className="ten-cal-item-top">
                              <div className="ten-cal-badges">
                                <span className={`ten-tour-pill ${tourBadgeClass(ev.tour)}`}>{ev.tour}</span>
                                <span className={`ten-lvl-pill ${levelBadgeClass(ev.level)}`}>{ev.level}</span>
                                <span className={`ten-surf-pill sm ${surfBadgeClass(ev.surface)}`}>
                                  {ev.surface}
                                  {ev.indoor ? " · I" : ""}
                                </span>
                              </div>
                              <span className={`ten-cal-status ${ev.status}`}>
                                {ev.status === "active"
                                  ? "ACTIVE"
                                  : ev.status === "upcoming"
                                    ? "UPCOMING"
                                    : "FINAL"}
                              </span>
                            </div>

                            <div className="ten-cal-title">{ev.name}</div>

                            <div className="ten-cal-meta">
                              <span className="mono">{fmtCalDateRange(ev.startDate, ev.endDate)}</span>
                              {ev.venue && <span>· {ev.venue}</span>}
                            </div>

                            <div className="ten-cal-foot">
                              {ev.champion ? (
                                <div className="ten-cal-champ">
                                  <span>🏆 <strong>{ev.champion}</strong></span>
                                  {ev.runnerUp && (
                                    <span className="ten-cal-runner">
                                      {" "}def. {ev.runnerUp}
                                      {ev.finalScore ? ` (${ev.finalScore})` : ""}
                                    </span>
                                  )}
                                </div>
                              ) : ev.defendingChampion ? (
                                <div className="ten-cal-champ">
                                  <span>Defending: <strong>{ev.defendingChampion}</strong></span>
                                </div>
                              ) : (
                                <div className="ten-cal-champ muted">Draw TBA</div>
                              )}

                              {ev.activeMatchCount > 0 && ev.slateTourneyName && (
                                <button
                                  type="button"
                                  className="ten-cal-view-btn"
                                  onClick={() => jumpToSlateTourney(ev.slateTourneyName!)}
                                >
                                  View {ev.activeMatchCount} Match{ev.activeMatchCount === 1 ? "" : "es"} →
                                </button>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>
                  ))}
                </div>
              ) : (
                <div className="panel" style={{ padding: "24px", textAlign: "center" }}>
                  <p className="section-sub">
                    No tournaments match those filters in {calSeason}. Try switching to 2026 Full Season for Challenger events or clear filters above.
                  </p>
                </div>
              )}
            </>
          )}
        </>
      )}

      {/* ======================== SUBTAB 3: PLAYER & H2H EXPLORER ======================== */}
      {subTab === "explorer" && (
        <>
          {!playersPayload ? (
            <div className="panel" style={{ padding: "24px" }}>
              <p className="section-sub">Player database not loaded yet.</p>
            </div>
          ) : (
            <>
              <div className="panel ten-explorer-panel">
                <div className="ten-exp-head">
                  <div>
                    <h2 className="section-title">Head-to-Head &amp; Surface Matchup Simulator</h2>
                    <p className="section-sub">
                      Compare any two top {playersPayload.playerCount} ATP / WTA / Challenger players with real career H2H (
                      {playersPayload.h2hPairCount.toLocaleString()} pairs), 4-surface stats, tournament histories, and
                      Markov set/game projections.
                    </p>
                  </div>

                  {marqueePresets.length > 0 && (
                    <div className="ten-preset-row">
                      {marqueePresets.map((pr) => (
                        <button
                          key={pr.label}
                          type="button"
                          className="ten-preset-btn"
                          onClick={() => {
                            setExpTourFilter(pr.tour);
                            setPlayerAId(pr.pa.id);
                            setPlayerBId(pr.pb.id);
                            setExpSurface(pr.surf);
                            setExpStatSurface(pr.surf);
                          }}
                        >
                          {pr.label} ({pr.surf})
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {/* Controls */}
                <div className="ten-exp-controls">
                  <div className="ten-exp-field">
                    <label>Tour Pool</label>
                    <div className="ten-pill-group">
                      {(["ATP", "WTA", "CHALLENGER"] as const).map((t) => (
                        <button
                          key={t}
                          type="button"
                          className={`ten-filter-pill ${expTourFilter === t ? "active" : ""}`}
                          onClick={() => {
                            setExpTourFilter(t);
                            setPlayerAId("");
                            setPlayerBId("");
                          }}
                        >
                          {t}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="ten-exp-field">
                    <label htmlFor="ten-exp-pa">Player A</label>
                    <select
                      id="ten-exp-pa"
                      className="pp-select"
                      value={activePlayerA?.id || ""}
                      onChange={(e) => setPlayerAId(e.target.value)}
                    >
                      {explorerPool.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.rank ? `#${p.rank} ` : ""}
                          {p.name} ({p.eloOverall.toFixed(0)} Elo)
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="ten-exp-field">
                    <label htmlFor="ten-exp-pb">Player B</label>
                    <select
                      id="ten-exp-pb"
                      className="pp-select"
                      value={activePlayerB?.id || ""}
                      onChange={(e) => setPlayerBId(e.target.value)}
                    >
                      {explorerPool
                        .filter((p) => p.id !== activePlayerA?.id)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.rank ? `#${p.rank} ` : ""}
                            {p.name} ({p.eloOverall.toFixed(0)} Elo)
                          </option>
                        ))}
                    </select>
                  </div>

                  <div className="ten-exp-field">
                    <label>Surface &amp; Format</label>
                    <div className="ten-pill-group">
                      {(["Hard", "Clay", "Grass"] as TennisSurface[]).map((s) => (
                        <button
                          key={s}
                          type="button"
                          className={`ten-filter-pill ${expSurface === s ? "active" : ""}`}
                          onClick={() => {
                            setExpSurface(s);
                            setExpStatSurface(s);
                          }}
                        >
                          {s}
                        </button>
                      ))}
                      <button
                        type="button"
                        className={`ten-filter-pill ${expBestOf === 3 ? "active" : ""}`}
                        onClick={() => setExpBestOf(3)}
                      >
                        BO3
                      </button>
                      <button
                        type="button"
                        className={`ten-filter-pill ${expBestOf === 5 ? "active" : ""}`}
                        onClick={() => setExpBestOf(5)}
                      >
                        BO5
                      </button>
                    </div>
                  </div>
                </div>

                {/* Live 5-Market Preview */}
                {activePlayerA && activePlayerB && explorerPreview && (
                  <>
                    <div className="ten-exp-preview">
                      <div className="ten-exp-side">
                        <span className="ten-rank-pill">
                          {activePlayerA.rank ? `#${activePlayerA.rank}` : "Unranked"}
                        </span>
                        <h3>{activePlayerA.name}</h3>
                        <div className="ten-exp-pct mono">{explorerPreview.pWinA.toFixed(1)}%</div>
                        <div className="ten-exp-sub mono">
                          Fair ML {fmtOdds(explorerPreview.fairOddsA)} · {expSurface} Elo{" "}
                          {(expSurface === "Clay"
                            ? activePlayerA.eloClay
                            : expSurface === "Grass"
                              ? activePlayerA.eloGrass
                              : activePlayerA.eloHard
                          ).toFixed(0)}
                        </div>
                      </div>

                      <div className="ten-exp-center">
                        <div className="ten-exp-mkts">
                          <div>
                            <span>Exp Sets</span>
                            <strong className="mono">{explorerPreview.expectedSets.toFixed(2)}</strong>
                          </div>
                          <div>
                            <span>Exp Games</span>
                            <strong className="mono">{explorerPreview.expectedGames.toFixed(1)}</strong>
                          </div>
                          <div>
                            <span>Both Win a Set</span>
                            <strong className="mono">{explorerPreview.pBothWinSet.toFixed(1)}%</strong>
                          </div>
                          <div>
                            <span>{activePlayerA.name.split(" ").slice(-1)[0]} ≥1 Set</span>
                            <strong className="mono">{explorerPreview.pAWinsSet.toFixed(1)}%</strong>
                          </div>
                          <div>
                            <span>{activePlayerB.name.split(" ").slice(-1)[0]} ≥1 Set</span>
                            <strong className="mono">{explorerPreview.pBWinsSet.toFixed(1)}%</strong>
                          </div>
                        </div>
                        <div className="ten-exact-pills" style={{ justifyContent: "center", marginTop: "8px" }}>
                          {explorerPreview.exactScores.map((es) => (
                            <span key={es.score} className="ten-exact-chip">
                              {es.score} <strong>{es.prob.toFixed(0)}%</strong>
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="ten-exp-side right">
                        <span className="ten-rank-pill">
                          {activePlayerB.rank ? `#${activePlayerB.rank}` : "Unranked"}
                        </span>
                        <h3>{activePlayerB.name}</h3>
                        <div className="ten-exp-pct mono">{explorerPreview.pWinB.toFixed(1)}%</div>
                        <div className="ten-exp-sub mono">
                          Fair ML {fmtOdds(explorerPreview.fairOddsB)} · {expSurface} Elo{" "}
                          {(expSurface === "Clay"
                            ? activePlayerB.eloClay
                            : expSurface === "Grass"
                              ? activePlayerB.eloGrass
                              : activePlayerB.eloHard
                          ).toFixed(0)}
                        </div>
                      </div>
                    </div>

                    {/* Real Career H2H */}
                    <div className="ten-exp-section">
                      <h3 className="ten-sub-h3">
                        Real Career Head-to-Head:{" "}
                        {activeExplorerH2H
                          ? (() => {
                              const aIsP1 = activeExplorerH2H.p1Id === activePlayerA.id;
                              const aw = aIsP1 ? activeExplorerH2H.p1Wins : activeExplorerH2H.p2Wins;
                              const bw = aIsP1 ? activeExplorerH2H.p2Wins : activeExplorerH2H.p1Wins;
                              return `${activePlayerA.name} ${aw}–${bw} ${activePlayerB.name}`;
                            })()
                          : "0–0 (No Career Meetings Yet)"}
                      </h3>
                      {activeExplorerH2H ? (
                        <>
                          <div className="ten-h2h-splits">
                            {(["Hard", "Clay", "Grass"] as TennisSurface[]).map((sf) => {
                              const aIsP1 = activeExplorerH2H.p1Id === activePlayerA.id;
                              const s = activeExplorerH2H.bySurface[sf];
                              return (
                                <div key={sf} className="ten-h2h-split-box">
                                  <span>{sf}</span>
                                  <strong className="mono">
                                    {aIsP1 ? s.p1 : s.p2}–{aIsP1 ? s.p2 : s.p1}
                                  </strong>
                                </div>
                              );
                            })}
                          </div>
                          <div className="ten-table-scroll">
                            <table className="ten-mini-table">
                              <thead>
                                <tr>
                                  <th>Date</th>
                                  <th>Tournament</th>
                                  <th>Surface</th>
                                  <th>Round</th>
                                  <th>Winner</th>
                                  <th>Score</th>
                                </tr>
                              </thead>
                              <tbody>
                                {activeExplorerH2H.meetings.map((mt, idx) => (
                                  <tr key={`${mt.date}-${idx}`}>
                                    <td className="mono">{mt.date}</td>
                                    <td>{mt.tournament}</td>
                                    <td>
                                      <span className={`ten-surf-pill sm ${surfBadgeClass(mt.surface)}`}>
                                        {mt.surface}
                                      </span>
                                    </td>
                                    <td>{mt.round}</td>
                                    <td>
                                      <strong>{mt.winnerName}</strong>
                                    </td>
                                    <td className="mono">{mt.score}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </>
                      ) : (
                        <div className="ten-empty-inline">
                          These two players have not yet met in an official tour or Challenger draw in our 2010–2026 archive.
                        </div>
                      )}
                    </div>

                    {/* 4-Surface Stats Comparison */}
                    <div className="ten-exp-section">
                      <h3 className="ten-sub-h3">Surface-Specific Stats Comparison</h3>
                      <SurfaceCompareTable
                        nameA={activePlayerA.name}
                        statsA={activePlayerA.surfaceStats}
                        nameB={activePlayerB.name}
                        statsB={activePlayerB.surfaceStats}
                        selectedSurface={expStatSurface}
                        onSelectSurface={setExpStatSurface}
                        matchSurface={expSurface}
                      />
                    </div>

                    {/* Top Tournament Histories Side-by-Side */}
                    <div className="ten-exp-section">
                      <h3 className="ten-sub-h3">Key Career Tournament Histories</h3>
                      <div className="ten-th-two-col">
                        {[activePlayerA, activePlayerB].map((pl) => (
                          <div key={pl.id} className="ten-th-card">
                            <div className="ten-th-head">
                              <div className="ten-th-player">{pl.name} — Most Played Events</div>
                            </div>
                            <table className="ten-mini-table">
                              <thead>
                                <tr>
                                  <th>Tournament</th>
                                  <th>W–L</th>
                                  <th>Win%</th>
                                  <th>Best</th>
                                  <th>Titles</th>
                                </tr>
                              </thead>
                              <tbody>
                                {pl.topTournaments.map((th) => (
                                  <tr key={th.tournament}>
                                    <td>{th.tournament}</td>
                                    <td className="mono">
                                      {th.wins}–{th.losses}
                                    </td>
                                    <td className="mono">{th.winPct.toFixed(0)}%</td>
                                    <td>
                                      <strong>{th.bestRound}</strong>
                                    </td>
                                    <td className="mono">{th.titles}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ))}
                      </div>
                    </div>
                  </>
                )}
              </div>

              {/* Searchable Power Rankings Table */}
              <div className="panel ten-rankings-panel">
                <div className="ten-rank-head">
                  <div>
                    <h2 className="section-title">
                      {expTourFilter} Elo &amp; Surface Return/Serve Leaderboard ({filteredTablePlayers.length})
                    </h2>
                    <p className="section-sub">Click &quot;Load A&quot; or &quot;Load B&quot; on any player to simulate above</p>
                  </div>
                  <input
                    type="text"
                    className="cbb-search-input"
                    placeholder="Filter leaderboard by player or country..."
                    value={expSearch}
                    onChange={(e) => setExpSearch(e.target.value)}
                  />
                </div>

                <div className="ten-table-scroll">
                  <table className="ten-rank-table">
                    <thead>
                      <tr>
                        <th>Rank</th>
                        <th>Player</th>
                        <th>Elo Ovr</th>
                        <th>Hard Elo</th>
                        <th>Clay Elo</th>
                        <th>Grass Elo</th>
                        <th>Return %</th>
                        <th>Serve %</th>
                        <th>Hold %</th>
                        <th>Break %</th>
                        <th>L10</th>
                        <th>Compare</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredTablePlayers.map((p) => {
                        const ov = p.surfaceStats.Overall;
                        return (
                          <tr key={p.id}>
                            <td className="mono">{p.rank ? `#${p.rank}` : "—"}</td>
                            <td>
                              <strong>{p.name}</strong>{" "}
                              <span className="ten-ioc">{p.country}</span>
                            </td>
                            <td className="mono">
                              <strong>{p.eloOverall.toFixed(0)}</strong>
                            </td>
                            <td className="mono">{p.eloHard.toFixed(0)}</td>
                            <td className="mono">{p.eloClay.toFixed(0)}</td>
                            <td className="mono">{p.eloGrass.toFixed(0)}</td>
                            <td className="mono">{ov.rpw.toFixed(1)}%</td>
                            <td className="mono">{ov.spw.toFixed(1)}%</td>
                            <td className="mono">{ov.hold.toFixed(1)}%</td>
                            <td className="mono">{ov.brk.toFixed(1)}%</td>
                            <td className="mono">{p.l10Record}</td>
                            <td>
                              <div className="ten-load-btns">
                                <button
                                  type="button"
                                  className={`ten-load-btn ${activePlayerA?.id === p.id ? "active" : ""}`}
                                  onClick={() => setPlayerAId(p.id)}
                                >
                                  Load A
                                </button>
                                <button
                                  type="button"
                                  className={`ten-load-btn ${activePlayerB?.id === p.id ? "active" : ""}`}
                                  onClick={() => setPlayerBId(p.id)}
                                >
                                  Load B
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </>
      )}

      {/* ======================== SUBTAB 3: MODEL LAB & WHAT MATTERS ======================== */}
      {subTab === "research" && (
        <>
          {!researchPayload ? (
            <div className="panel" style={{ padding: "24px" }}>
              <p className="section-sub">Research report JSON not generated yet.</p>
            </div>
          ) : (
            <>
              {/* Hero Walk-Forward KPIs */}
              <div className="ten-kpi-grid">
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Full Model Accuracy</span>
                  <strong className="ten-kpi-val">{researchPayload.winner.fullAcc}%</strong>
                  <span className="ten-kpi-sub">
                    Log-loss {researchPayload.winner.fullLogloss} ({researchPayload.split.nTest.toLocaleString()} test)
                  </span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Elo-Only Baseline</span>
                  <strong className="ten-kpi-val">{researchPayload.winner.eloAcc}%</strong>
                  <span className="ten-kpi-sub">Log-loss {researchPayload.winner.eloLogloss}</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Ranking Baseline</span>
                  <strong className="ten-kpi-val">{researchPayload.winner.rankAcc}%</strong>
                  <span className="ten-kpi-sub">Log-loss {researchPayload.winner.rankLogloss}</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Best Tour Split</span>
                  <strong className="ten-kpi-val">
                    WTA {researchPayload.winner.byTour.find((x) => x.tour === "WTA")?.acc ?? 66.5}%
                  </strong>
                  <span className="ten-kpi-sub">ATP 65.9% · Challenger 64.1%</span>
                </div>
                <div className="ten-kpi-card">
                  <span className="ten-kpi-lbl">Walk-Forward Split</span>
                  <strong className="ten-kpi-val">{researchPayload.split.test}</strong>
                  <span className="ten-kpi-sub">
                    Train {researchPayload.split.nTrain.toLocaleString()} · Valid {researchPayload.split.nValid.toLocaleString()}
                  </span>
                </div>
              </div>

              {/* Key Research Findings */}
              <div className="panel ten-research-panel">
                <h2 className="section-title">What Stats Actually Matter in Tennis Modeling</h2>
                <p className="section-sub">
                  Strict zero-leakage walk-forward evaluation across {researchPayload.split.nTest.toLocaleString()} ATP, WTA,
                  and Challenger matches (2023–Nov 2026)
                </p>

                <div className="ten-takeaways-grid">
                  {researchPayload.takeaways.map((tk, idx) => (
                    <div key={idx} className="ten-takeaway-card">
                      <span className="ten-tk-num">0{idx + 1}</span>
                      <p>{tk}</p>
                    </div>
                  ))}
                </div>

                <div className="ten-lab-two-col">
                  {/* Permutation Importance Bars */}
                  <div>
                    <h3 className="ten-sub-h3">Top Predictive Features (Permutation Δ Log-Loss)</h3>
                    <div className="ten-perm-list">
                      {researchPayload.topFeatures.map((ft) => (
                        <div key={ft.feature} className="ten-perm-row">
                          <div className="ten-perm-top">
                            <span>{ft.label}</span>
                            <strong className="mono">+{(ft.importance * 1000).toFixed(2)}e-3</strong>
                          </div>
                          <div className="ten-sb-track">
                            <div
                              className="ten-sb-fill"
                              style={{ width: `${Math.min(100, (ft.importance / maxPermImp) * 100)}%` }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Feature Group Ablation + Calibration */}
                  <div>
                    <h3 className="ten-sub-h3">Feature Group Ablation</h3>
                    <div className="ten-table-scroll">
                      <table className="ten-mini-table">
                        <thead>
                          <tr>
                            <th>Feature Group</th>
                            <th>Removed ΔLL</th>
                            <th>Alone Acc</th>
                          </tr>
                        </thead>
                        <tbody>
                          {researchPayload.groupAblation.map((g) => (
                            <tr key={g.group}>
                              <td>{g.label}</td>
                              <td className="mono">
                                {g.deltaIfRemoved >= 0 ? "+" : ""}
                                {(g.deltaIfRemoved * 1000).toFixed(2)}e-3
                              </td>
                              <td className="mono">{g.onlyAcc.toFixed(1)}%</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              </div>

              {/* Calibration + Sets/Games Validation */}
              <div className="panel ten-research-panel">
                <div className="ten-lab-two-col">
                  <div>
                    <h3 className="ten-sub-h3">Probability Calibration (2023–2026 Test)</h3>
                    <table className="ten-mini-table">
                      <thead>
                        <tr>
                          <th>Predicted Bucket</th>
                          <th>Matches</th>
                          <th>Pred Win%</th>
                          <th>Actual Win%</th>
                        </tr>
                      </thead>
                      <tbody>
                        {researchPayload.winner.reliability.map((b) => (
                          <tr key={b.bucket}>
                            <td className="mono">{b.bucket}</td>
                            <td className="mono">{b.n.toLocaleString()}</td>
                            <td className="mono">{b.predPct.toFixed(1)}%</td>
                            <td className="mono">
                              <strong>{b.actualPct.toFixed(1)}%</strong>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div>
                    <h3 className="ten-sub-h3">
                      Markov Day-Form Models (σ_rel={researchPayload.markovDayForm.sigRel}, σ_tot=
                      {researchPayload.markovDayForm.sigTot})
                    </h3>
                    <table className="ten-mini-table">
                      <thead>
                        <tr>
                          <th>Target (Test)</th>
                          <th>Baseline</th>
                          <th>Direct GBM</th>
                          <th>Markov</th>
                          <th>Production Blend</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Both Win a Set (LL)</td>
                          <td className="mono">{researchPayload.markovDayForm.bothWinSet.baseLogloss}</td>
                          <td className="mono">{researchPayload.markovDayForm.bothWinSet.directLogloss}</td>
                          <td className="mono">{researchPayload.markovDayForm.bothWinSet.markovLogloss}</td>
                          <td className="mono">
                            <strong>{researchPayload.markovDayForm.bothWinSet.blendLogloss}</strong>
                          </td>
                        </tr>
                        <tr>
                          <td>Total Games (MAE)</td>
                          <td className="mono">{researchPayload.markovDayForm.totalGames.baseMae}</td>
                          <td className="mono">{researchPayload.markovDayForm.totalGames.directMae}</td>
                          <td className="mono">{researchPayload.markovDayForm.totalGames.markovMae}</td>
                          <td className="mono">
                            <strong>{researchPayload.markovDayForm.totalGames.blendMae}</strong>
                          </td>
                        </tr>
                        <tr>
                          <td>Set 1 Winner (LL)</td>
                          <td className="mono">{researchPayload.markovDayForm.set1.matchProbLogloss}</td>
                          <td className="mono">—</td>
                          <td className="mono">
                            <strong>{researchPayload.markovDayForm.set1.markovLogloss}</strong>
                          </td>
                          <td className="mono">—</td>
                        </tr>
                      </tbody>
                    </table>

                    <div className="ten-license-note">
                      Historical match data powered by <strong>TennisMyLife</strong> (1968–2026 ATP, WTA &amp; Challenger
                      archive) for <strong>non-commercial analytics</strong>; live draws &amp; odds via ESPN,
                      LiveTennisAPI &amp; The Odds API.
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
