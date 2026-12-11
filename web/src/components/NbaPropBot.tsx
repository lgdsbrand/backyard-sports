"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useMemo, useState } from "react";
import { SavedFilterBar } from "./SavedFilterBar";
import type { TrackedPlay } from "@/lib/canvasCards";
import type {
  NbaGameLogEntry,
  NbaPlayerDossier,
  NbaPropMarket,
  NbaPropRow,
  NbaPropsPayload,
} from "@/lib/nbaPropsTypes";
import { useSavedFiltersStore } from "@/lib/savedFilters";

type NbaBotMode = "cheatsheet" | "visualizer" | "scanner";
type CheatBucket = "weak_def" | "high_hit" | "ev_plus" | "usage_boost" | "fade_under";
type VizSubTab = "l10" | "split" | "h2h" | "matchup" | "pos_vs" | "why";

const MARKET_OPTIONS: Array<{ key: NbaPropMarket; short: string; label: string }> = [
  { key: "pts", short: "PTS", label: "Points" },
  { key: "reb", short: "REB", label: "Rebounds" },
  { key: "ast", short: "AST", label: "Assists" },
  { key: "tpm", short: "3PM", label: "3-Pointers" },
  { key: "pra", short: "PRA", label: "Pts+Reb+Ast" },
  { key: "pr", short: "P+R", label: "Pts+Reb" },
  { key: "pa", short: "P+A", label: "Pts+Ast" },
  { key: "ra", short: "R+A", label: "Reb+Ast" },
  { key: "blk", short: "BLK", label: "Blocks" },
  { key: "stl", short: "STL", label: "Steals" },
];

const MARKET_LABEL_MAP: Record<NbaPropMarket, string> = {
  pts: "Points",
  reb: "Rebounds",
  ast: "Assists",
  tpm: "3-Pointers Made",
  pra: "Pts + Reb + Ast",
  pr: "Pts + Reb",
  pa: "Pts + Ast",
  ra: "Reb + Ast",
  blk: "Blocks",
  stl: "Steals",
};

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined || !Number.isFinite(odds)) return "—";
  const r = Math.round(odds);
  return r > 0 ? `+${r}` : `${r}`;
}

function ordinal(n: number): string {
  if (n % 100 >= 11 && n % 100 <= 13) return `${n}th`;
  const suf = ["th", "st", "nd", "rd", "th"];
  return `${n}${suf[Math.min(n % 10, 4)]}`;
}

function statFromLog(g: NbaGameLogEntry, market: NbaPropMarket): number {
  if (market === "pts") return g.pts;
  if (market === "reb") return g.reb;
  if (market === "ast") return g.ast;
  if (market === "tpm") return g.tpm;
  if (market === "blk") return g.blk;
  if (market === "stl") return g.stl;
  if (market === "pra") return g.pts + g.reb + g.ast;
  if (market === "pr") return g.pts + g.reb;
  if (market === "pa") return g.pts + g.ast;
  if (market === "ra") return g.reb + g.ast;
  return g.pts;
}

function parseAskQuery(
  query: string,
  players: NbaPlayerDossier[]
): { player: NbaPlayerDossier | null; market: NbaPropMarket | null; line: number | null } {
  const q = query.trim().toLowerCase();
  if (!q) return { player: null, market: null, line: null };

  // Detect market keywords
  let market: NbaPropMarket | null = null;
  if (/\bpra\b|pts\+reb\+ast|points.*rebounds.*assists/.test(q)) market = "pra";
  else if (/\bp\+r\b|\bpr\b|pts\+reb|points.*rebounds/.test(q)) market = "pr";
  else if (/\bp\+a\b|\bpa\b|pts\+ast|points.*assists/.test(q)) market = "pa";
  else if (/\br\+a\b|\bra\b|reb\+ast|rebounds.*assists/.test(q)) market = "ra";
  else if (/3-?pointer|3pm|threes?|3pt|triples?/.test(q)) market = "tpm";
  else if (/rebound|\breb\b|\brebs\b|\bboards?\b/.test(q)) market = "reb";
  else if (/assist|\bast\b|\basts\b|\bdimes?\b/.test(q)) market = "ast";
  else if (/block|\bblk\b|\bblks\b/.test(q)) market = "blk";
  else if (/steal|\bstl\b|\bstls\b/.test(q)) market = "stl";
  else if (/point|\bpts\b|\bpt\b/.test(q)) market = "pts";

  // Detect numeric target (e.g. "20+", "3.5", "10") — ignore standalone "3" if part of "3-pointers"
  const cleanedForNum = q.replace(/3-?pointers?|3pm|3pt/g, " ");
  const numMatch = cleanedForNum.match(/(\d+(?:\.\d+)?)\+?/);
  let line: number | null = null;
  if (numMatch) {
    const rawNum = parseFloat(numMatch[1]);
    if (Number.isFinite(rawNum)) {
      // "20+" means >= 20 -> equivalent to > 19.5; explicit ".5" stays exact!
      line = numMatch[0].endsWith("+") || Number.isInteger(rawNum) ? Math.max(0.5, rawNum - 0.5) : rawNum;
    }
  }

  // Strip market words & numbers to isolate player name tokens
  const nameClean = cleanedForNum
    .replace(/\d+(?:\.\d+)?\+?/g, " ")
    .replace(/\b(points?|pts|rebounds?|rebs?|boards?|assists?|asts?|dimes?|threes?|blocks?|blks?|steals?|stls?|pra|over|under|made|in|vs|at)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  if (!nameClean) return { player: null, market, line };
  const tokens = nameClean.split(" ").filter((t) => t.length >= 2);
  let best: NbaPlayerDossier | null = null;
  let bestScore = 0;
  for (const p of players) {
    const hay = `${p.name} ${p.team} ${p.opponent}`.toLowerCase();
    let sc = 0;
    if (p.name.toLowerCase().includes(nameClean)) sc += 5;
    for (const tok of tokens) {
      if (hay.includes(tok)) sc += 2;
    }
    if (sc > bestScore) {
      bestScore = sc;
      best = p;
    }
  }
  return { player: bestScore >= 2 ? best : null, market, line };
}

function posGroupFull(pg: "G" | "F" | "C"): string {
  if (pg === "C") return "Centers";
  if (pg === "F") return "Forwards";
  return "Guards";
}

function dvpToneClass(rank: number): string {
  if (rank >= 21) return "weak"; // Great for Overs (bottom-10 defense)
  if (rank <= 10) return "elite"; // Tough defense (great for Unders)
  return "mid";
}

export function NbaPropBot({
  payload,
  activeCheckedIds,
  parlayMode,
  onTogglePlay,
  onLoadParlayLegs,
  cloudSignedIn = false,
}: {
  payload: NbaPropsPayload;
  activeCheckedIds: Set<string>;
  parlayMode: boolean;
  onTogglePlay: (play: Omit<TrackedPlay, "addedAt" | "status">) => void;
  onLoadParlayLegs: (legs: Array<Omit<TrackedPlay, "addedAt" | "status">>) => void;
  cloudSignedIn?: boolean;
}) {
  const [mode, setMode] = useState<NbaBotMode>("cheatsheet");
  const [selectedDate, setSelectedDate] = useState<string>("ALL");
  const [cheatBucket, setCheatBucket] = useState<CheatBucket>("weak_def");

  // Visualizer ("Ask PropBot") state
  const allPlayers = useMemo(() => Object.values(payload.players), [payload.players]);
  const defaultProp = payload.props[0] || null;
  const [askInput, setAskInput] = useState<string>("");
  const [vizPlayerKey, setVizPlayerKey] = useState<string>(defaultProp?.playerKey || allPlayers[0]?.playerKey || "");
  const [vizMarket, setVizMarket] = useState<NbaPropMarket>(defaultProp?.market || "pts");
  const [vizLine, setVizLine] = useState<number>(defaultProp?.line ?? 19.5);
  const [vizTab, setVizTab] = useState<VizSubTab>("l10");

  // Full Scanner Filters (wired to SavedFilterBar scope="nba_props")
  const [scanMarkets, setScanMarkets] = useState<NbaPropMarket[]>(["pts", "reb", "ast", "tpm", "pra"]);
  const [scanSide, setScanSide] = useState<"OVER" | "UNDER">("OVER");
  const [scanPos, setScanPos] = useState<"ALL" | "G" | "F" | "C">("ALL");
  const [scanMinDvp, setScanMinDvp] = useState<number>(1);
  const [scanMaxDvp, setScanMaxDvp] = useState<number>(30);
  const [scanMinL10, setScanMinL10] = useState<number>(0);
  const [scanMinOdds, setScanMinOdds] = useState<number>(-400);
  const [scanMaxOdds, setScanMaxOdds] = useState<number>(300);
  const [scanDkOnly, setScanDkOnly] = useState<boolean>(false);
  const [scanSearch, setScanSearch] = useState<string>("");

  const savedStore = useSavedFiltersStore();
  const savedDefault = savedStore.defaults["nba_props"];
  const savedKey = savedDefault ? JSON.stringify(savedDefault) : "";
  const [appliedKey, setAppliedKey] = useState<string>("");

  const applyScannerConfig = (cfg: Record<string, unknown>) => {
    if (Array.isArray(cfg.scanMarkets)) setScanMarkets(cfg.scanMarkets as NbaPropMarket[]);
    if (cfg.scanSide === "OVER" || cfg.scanSide === "UNDER") setScanSide(cfg.scanSide);
    if (cfg.scanPos === "ALL" || cfg.scanPos === "G" || cfg.scanPos === "F" || cfg.scanPos === "C") setScanPos(cfg.scanPos);
    if (typeof cfg.scanMinDvp === "number") setScanMinDvp(cfg.scanMinDvp);
    if (typeof cfg.scanMaxDvp === "number") setScanMaxDvp(cfg.scanMaxDvp);
    if (typeof cfg.scanMinL10 === "number") setScanMinL10(cfg.scanMinL10);
    if (typeof cfg.scanMinOdds === "number") setScanMinOdds(cfg.scanMinOdds);
    if (typeof cfg.scanMaxOdds === "number") setScanMaxOdds(cfg.scanMaxOdds);
    if (typeof cfg.scanDkOnly === "boolean") setScanDkOnly(cfg.scanDkOnly);
  };

  if (savedKey && savedKey !== appliedKey) {
    setAppliedKey(savedKey);
    applyScannerConfig(savedDefault);
  }

  const resetScanner = () => {
    setScanMarkets(["pts", "reb", "ast", "tpm", "pra"]);
    setScanSide("OVER");
    setScanPos("ALL");
    setScanMinDvp(1);
    setScanMaxDvp(30);
    setScanMinL10(0);
    setScanMinOdds(-400);
    setScanMaxOdds(300);
    setScanDkOnly(false);
    setScanSearch("");
  };

  // Date-scoped props
  const dateProps = useMemo(
    () => (selectedDate === "ALL" ? payload.props : payload.props.filter((p) => p.date === selectedDate)),
    [payload.props, selectedDate]
  );

  // Open any prop row directly in the Hero Visualizer
  const openInVisualizer = (row: NbaPropRow) => {
    setVizPlayerKey(row.playerKey);
    setVizMarket(row.market);
    setVizLine(row.line);
    setVizTab("l10");
    setMode("visualizer");
  };

  // Handle "Ask PropBot" submission
  const handleAskSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = parseAskQuery(askInput, allPlayers);
    if (parsed.player) {
      setVizPlayerKey(parsed.player.playerKey);
      const nextMarket = parsed.market || vizMarket;
      setVizMarket(nextMarket);
      if (parsed.line !== null) {
        setVizLine(parsed.line);
      } else {
        const matchedRow = payload.props.find(
          (r) => r.playerKey === parsed.player?.playerKey && r.market === nextMarket
        );
        if (matchedRow) setVizLine(matchedRow.line);
        else {
          const avg = parsed.player.gameLog.length
            ? parsed.player.gameLog.slice(0, 10).reduce((a, g) => a + statFromLog(g, nextMarket), 0) /
              Math.min(10, parsed.player.gameLog.length)
            : 10;
          setVizLine(Math.max(0.5, Math.floor(avg) + 0.5));
        }
      }
      setMode("visualizer");
    }
  };

  // Autocomplete player matches while typing in "Ask PropBot"
  const askSuggestions = useMemo(() => {
    const q = askInput.trim().toLowerCase();
    if (q.length < 2) return [];
    const tokens = q.replace(/\d+(?:\.\d+)?\+?/g, "").trim().split(/\s+/).filter((t) => t.length >= 2);
    if (tokens.length === 0) return [];
    return allPlayers
      .filter((p) => tokens.some((t) => `${p.name} ${p.team}`.toLowerCase().includes(t)))
      .slice(0, 6);
  }, [askInput, allPlayers]);

  // Cheat Sheet Buckets (computed cleanly from dateProps)
  const cheatSheets = useMemo(() => {
    const dedupByPlayer = (rows: NbaPropRow[], limit = 15) => {
      const seen = new Set<string>();
      const out: NbaPropRow[] = [];
      for (const r of rows) {
        const k = `${r.athleteId}-${r.market}`;
        if (seen.has(k)) continue;
        seen.add(k);
        out.push(r);
        if (out.length >= limit) break;
      }
      return out;
    };

    const weakDef = dedupByPlayer(
      dateProps
        .filter((r) => r.oppDefRank >= 21 && (r.l10.pct ?? 0) >= 60 && r.overChance >= 57)
        .sort((a, b) => b.oppDefRank - a.oppDefRank || b.overChance - a.overChance || (b.l10.pct ?? 0) - (a.l10.pct ?? 0))
    );

    const highHit = dedupByPlayer(
      dateProps
        .filter((r) => (r.l10.pct ?? 0) >= 80 && (r.szn.pct ?? 0) >= 60)
        .sort((a, b) => (b.l10.pct ?? 0) - (a.l10.pct ?? 0) || b.overChance - a.overChance)
    );

    const evPlus = dedupByPlayer(
      dateProps
        .filter((r) => r.hasBookOdds && (r.overEdge ?? -99) >= 4.0 && r.overChance >= 55)
        .sort((a, b) => (b.overEdge ?? 0) - (a.overEdge ?? 0) || b.overChance - a.overChance)
    );

    const usageBoost = dedupByPlayer(
      dateProps
        .filter((r) => r.outTeammates.length > 0 && r.overChance >= 55)
        .sort((a, b) => b.overChance - a.overChance || (b.l10.pct ?? 0) - (a.l10.pct ?? 0))
    );

    const fadeUnder = dedupByPlayer(
      dateProps
        .filter((r) => r.oppDefRank <= 8 && (r.l10.pct ?? 100) <= 40 && r.underChance >= 60)
        .sort((a, b) => b.underChance - a.underChance || a.oppDefRank - b.oppDefRank)
    );

    return { weak_def: weakDef, high_hit: highHit, ev_plus: evPlus, usage_boost: usageBoost, fade_under: fadeUnder };
  }, [dateProps]);

  const activeCheatRows = cheatSheets[cheatBucket];

  // Live Visualizer calculations (dynamically responds to ANY custom Alt-Line!)
  const vizPlayer = payload.players[vizPlayerKey] || allPlayers[0] || null;
  const vizMatchedProp = useMemo(
    () =>
      vizPlayer
        ? payload.props.find((r) => r.playerKey === vizPlayer.playerKey && r.market === vizMarket) || null
        : null,
    [payload.props, vizPlayer, vizMarket]
  );

  const vizCalc = useMemo(() => {
    if (!vizPlayer) return null;
    const gl = vizPlayer.gameLog;
    const l10 = gl.slice(0, 10);
    const l5 = gl.slice(0, 5);
    const split = gl.filter((g) => g.isHome === vizPlayer.isHome).slice(0, 10);
    const h2h = vizPlayer.h2hLog.slice(0, 6);

    const hitStats = (arr: NbaGameLogEntry[]) => {
      if (!arr.length) return { hits: 0, total: 0, pct: 0, avg: 0 };
      const vals = arr.map((g) => statFromLog(g, vizMarket));
      const hits = vals.filter((v) => v > vizLine).length;
      return {
        hits,
        total: arr.length,
        pct: Math.round((1000 * hits) / arr.length) / 10,
        avg: Math.round((10 * vals.reduce((a, b) => a + b, 0)) / arr.length) / 10,
      };
    };

    const l10S = hitStats(l10);
    const l5S = hitStats(l5);
    const sznS = hitStats(gl);
    const splitS = hitStats(split);
    const h2hS = hitStats(h2h);

    const dvpKey =
      vizMarket === "pr" || vizMarket === "pa" || vizMarket === "ra"
        ? "pra"
        : vizMarket;
    const dvpRank = vizPlayer.oppDefense.dvpRanks[dvpKey] ?? 15;
    const dvpAllowed = vizPlayer.oppDefense.dvpAllowed[dvpKey] ?? 0;
    const defRank = vizPlayer.oppDefense.defRank ?? 15;
    const paceRank = vizPlayer.oppDefense.paceRank ?? 15;

    const dvpNorm = ((dvpRank - 1) / 29) * 100;
    const defNorm = ((defRank - 1) / 29) * 100;
    const paceNorm = ((30 - paceRank) / 29) * 100;
    const h2hNorm = h2hS.total >= 2 ? h2hS.pct : 50;
    const matchupScore = Math.round(
      Math.max(12, Math.min(96, 0.48 * dvpNorm + 0.22 * defNorm + 0.16 * paceNorm + 0.14 * h2hNorm))
    );
    const matchupLabel = matchupScore >= 64 ? "Favorable" : matchupScore <= 38 ? "Tough" : "Neutral";

    const dvpAdj = ((dvpRank - 15.5) / 14.5) * 6.5;
    const paceAdj = ((15.5 - paceRank) / 14.5) * 2.5;
    const usageBoost = vizPlayer.outTeammates.length > 0 && ["pts", "ast", "pra", "pr", "pa", "tpm"].includes(vizMarket) ? 3.5 : 0;

    const rawChance =
      0.40 * l10S.pct +
      0.24 * sznS.pct +
      0.14 * l5S.pct +
      0.12 * (splitS.total >= 3 ? splitS.pct : sznS.pct) +
      0.10 * (h2hS.total >= 2 ? h2hS.pct : sznS.pct) +
      dvpAdj +
      paceAdj +
      usageBoost;
    const chancePct = Math.round(Math.max(8, Math.min(93, 0.85 * rawChance + 7.5)) * 10) / 10;

    // Pick which series feeds the main chart
    const activeSeries =
      vizTab === "split" ? split : vizTab === "h2h" ? h2h : l10;
    const activeSplit =
      vizTab === "split" ? splitS : vizTab === "h2h" ? h2hS : l10S;
    const chartBars = [...activeSeries].reverse(); // chronological left -> right!
    const maxBarVal = Math.max(vizLine + 2, ...chartBars.map((g) => statFromLog(g, vizMarket)), 4);

    return {
      l10S,
      l5S,
      sznS,
      splitS,
      h2hS,
      dvpRank,
      dvpAllowed,
      defRank,
      paceRank,
      matchupScore,
      matchupLabel,
      chancePct,
      chartBars,
      activeSplit,
      maxBarVal,
    };
  }, [vizPlayer, vizMarket, vizLine, vizTab]);

  // Full Scanner Filtered Rows
  const scannerRows = useMemo(() => {
    const q = scanSearch.trim().toLowerCase();
    const mSet = new Set(scanMarkets);
    const filtered = dateProps.filter((r) => {
      if (!mSet.has(r.market)) return false;
      if (scanPos !== "ALL" && r.posGroup !== scanPos) return false;
      if (r.oppDefRank < scanMinDvp || r.oppDefRank > scanMaxDvp) return false;
      if (scanDkOnly && !r.hasBookOdds) return false;

      const l10Val = scanSide === "OVER" ? r.l10.pct ?? 0 : 100 - (r.l10.pct ?? 100);
      if (l10Val < scanMinL10) return false;

      const oddsVal = scanSide === "OVER" ? r.overOdds : r.underOdds;
      if (oddsVal !== null && (oddsVal < scanMinOdds || oddsVal > scanMaxOdds)) return false;

      if (q) {
        const hay = `${r.name} ${r.team} ${r.opponent} ${r.marketLabel}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      const aCh = scanSide === "OVER" ? a.overChance : a.underChance;
      const bCh = scanSide === "OVER" ? b.overChance : b.underChance;
      return bCh - aCh || (b.l10.pct ?? 0) - (a.l10.pct ?? 0);
    });
    return filtered.slice(0, 80);
  }, [dateProps, scanMarkets, scanPos, scanMinDvp, scanMaxDvp, scanDkOnly, scanSide, scanMinL10, scanMinOdds, scanMaxOdds, scanSearch]);

  const toPlayPayload = (r: NbaPropRow, side: "OVER" | "UNDER" = "OVER"): Omit<TrackedPlay, "addedAt" | "status"> => {
    const odds = side === "OVER" ? r.overOdds ?? r.fairOverOdds : r.underOdds ?? r.fairUnderOdds;
    const prob = side === "OVER" ? r.overChance / 100 : r.underChance / 100;
    return {
      id: `${r.id}-${side.toLowerCase()}`,
      sport: "NBA",
      gameId: r.gameId,
      date: r.date,
      matchup: `${r.team} ${r.isHome ? "vs" : "@"} ${r.opponent}`,
      market: "Player Prop",
      sideLabel: `${r.name} ${side} ${r.line} ${MARKET_LABEL_MAP[r.market]}`,
      odds,
      modelProb: prob,
      units: 1.0,
    };
  };

  // Hero target display (e.g. "20+" for 19.5, or "17.5+")
  const questTargetLabel = Number.isInteger(vizLine + 0.5)
    ? `${Math.round(vizLine + 0.5)}+`
    : `Over ${vizLine.toFixed(1)}`;

  return (
    <div className="nbap-root">
      {/* Top Banner + Mode Switcher + Ask PropBot Quick Bar */}
      <div className="panel nbap-hero-header">
        <div className="nbap-top-row">
          <div>
            <div className="nbap-kicker">NBA PLAYER PROP ENGINE · LIVE DRAFTKINGS LINES &amp; 30-TEAM DvP</div>
            <h2 className="section-title">🏀 NBA PropBot, Visualizer &amp; Daily Cheat Sheet</h2>
            <p className="section-sub">
              {payload.games.length} upcoming NBA games · {Object.keys(payload.players).length} active players ·{" "}
              {payload.props.length.toLocaleString()} scored props with 2-season H2H &amp; positional DvP
            </p>
          </div>

          <div className="nbap-mode-tabs">
            <button
              type="button"
              id="nba-mode-cheatsheet"
              className={`nbap-mode-btn ${mode === "cheatsheet" ? "active" : ""}`}
              onClick={() => setMode("cheatsheet")}
            >
              📋 Daily Cheat Sheet
            </button>
            <button
              type="button"
              id="nba-mode-visualizer"
              className={`nbap-mode-btn ${mode === "visualizer" ? "active" : ""}`}
              onClick={() => setMode("visualizer")}
            >
              🔍 Ask PropBot Visualizer
            </button>
            <button
              type="button"
              id="nba-mode-scanner"
              className={`nbap-mode-btn ${mode === "scanner" ? "active" : ""}`}
              onClick={() => setMode("scanner")}
            >
              📊 Full Props Scanner
            </button>
          </div>
        </div>

        {/* Always-accessible "Ask PropBot" Natural-Language Search Bar (Screenshots 1, 3, 4!) */}
        <form className="nbap-ask-form" onSubmit={handleAskSubmit}>
          <div className="nbap-ask-wrap">
            <span className="nbap-ask-icon">🔍</span>
            <input
              id="nba-ask-input"
              type="text"
              className="nbap-ask-input"
              placeholder='Ask PropBot: e.g. "Victor Wembanyama 25+ points" or "Jaylen Brown 3+ threes" or "Derrick White 5+ assists"...'
              value={askInput}
              onChange={(e) => setAskInput(e.target.value)}
            />
            <button type="submit" className="nbap-ask-submit">
              Ask PropBot ▸
            </button>
          </div>
          {askSuggestions.length > 0 && (
            <div className="nbap-ask-dropdown">
              {askSuggestions.map((p) => (
                <button
                  key={p.playerKey}
                  type="button"
                  className="nbap-ask-sug-item"
                  onClick={() => {
                    const parsed = parseAskQuery(askInput, [p]);
                    const mk = parsed.market || "pts";
                    const matched = payload.props.find((r) => r.playerKey === p.playerKey && r.market === mk);
                    setVizPlayerKey(p.playerKey);
                    setVizMarket(mk);
                    setVizLine(parsed.line ?? matched?.line ?? Math.max(0.5, Math.floor(p.seasonAvgs.pts) + 0.5));
                    setAskInput("");
                    setMode("visualizer");
                  }}
                >
                  <img src={p.headshot} alt={p.name} className="nbap-sug-img" />
                  <span>
                    <b>{p.name}</b> ({p.pos} · {p.team} {p.isHome ? "vs" : "@"} {p.opponent})
                  </span>
                  <span className="nbap-sug-avg">
                    {p.seasonAvgs.pts} PTS · {p.seasonAvgs.reb} REB · {p.seasonAvgs.ast} AST
                  </span>
                </button>
              ))}
            </div>
          )}
        </form>

        {/* Date Filter Pills */}
        <div className="nbap-date-strip">
          <button
            type="button"
            className={`cbb-pill-btn ${selectedDate === "ALL" ? "active" : ""}`}
            onClick={() => setSelectedDate("ALL")}
          >
            All {payload.dates.length} Days ({payload.games.length} Games)
          </button>
          {payload.dates.map((d) => {
            const cnt = payload.games.filter((g) => g.date === d).length;
            return (
              <button
                key={d}
                type="button"
                className={`cbb-pill-btn ${selectedDate === d ? "active" : ""}`}
                onClick={() => setSelectedDate(d)}
              >
                {d} ({cnt} {cnt === 1 ? "Game" : "Games"})
              </button>
            );
          })}
        </div>
      </div>

      {/* ======================== MODE 1: DAILY CHEAT SHEET ======================== */}
      {mode === "cheatsheet" && (
        <div className="panel nbap-cheat-panel">
          <div className="nbap-cheat-head">
            <div className="nbap-cheat-pills">
              {(
                [
                  { id: "weak_def", label: `🔥 Weak Defense Smash (${cheatSheets.weak_def.length})` },
                  { id: "high_hit", label: `🎯 High Hit-Rate Locks 80%+ (${cheatSheets.high_hit.length})` },
                  { id: "ev_plus", label: `💎 Best EV+ vs DraftKings (${cheatSheets.ev_plus.length})` },
                  { id: "usage_boost", label: `🚑 Injury Usage Boosts (${cheatSheets.usage_boost.length})` },
                  { id: "fade_under", label: `🧊 Tough Defense Unders (${cheatSheets.fade_under.length})` },
                ] as Array<{ id: CheatBucket; label: string }>
              ).map((b) => (
                <button
                  key={b.id}
                  type="button"
                  id={`nba-cheat-${b.id}`}
                  className={`nbap-cheat-pill ${cheatBucket === b.id ? "active" : ""}`}
                  onClick={() => setCheatBucket(b.id)}
                >
                  {b.label}
                </button>
              ))}
            </div>

            {activeCheatRows.length >= 2 && (
              <button
                type="button"
                className="nbap-load-parlay-btn"
                onClick={() =>
                  onLoadParlayLegs(
                    activeCheatRows
                      .slice(0, 3)
                      .map((r) => toPlayPayload(r, cheatBucket === "fade_under" ? "UNDER" : "OVER"))
                  )
                }
              >
                ⚡ Load Top 3 into Parlay Builder
              </button>
            )}
          </div>

          {activeCheatRows.length === 0 ? (
            <div className="cbb-empty-sug">
              No props match this cheat sheet bucket for the selected date — try &ldquo;All Days&rdquo; or another cheat sheet category.
            </div>
          ) : (
            <div className="nbap-cheat-grid">
              {activeCheatRows.map((r) => {
                const side: "OVER" | "UNDER" = cheatBucket === "fade_under" ? "UNDER" : "OVER";
                const playObj = toPlayPayload(r, side);
                const checked = activeCheckedIds.has(playObj.id);
                const dispChance = side === "OVER" ? r.overChance : r.underChance;
                const dispOdds = side === "OVER" ? r.overOdds : r.underOdds;
                const dispEdge = side === "OVER" ? r.overEdge : r.underEdge;
                const l10Hits = side === "OVER" ? r.l10.hits : r.l10.total - r.l10.hits;
                const l10Pct = r.l10.total > 0 ? Math.round((100 * l10Hits) / r.l10.total) : 0;

                return (
                  <div key={r.id} className="nbap-cheat-card">
                    <div className="nbap-cc-top">
                      <div className="nbap-cc-player" onClick={() => openInVisualizer(r)}>
                        <img src={r.headshot} alt={r.name} className="nbap-cc-img" />
                        <div>
                          <div className="nbap-cc-name">{r.name}</div>
                          <div className="nbap-cc-meta">
                            {r.pos} · {r.team} {r.isHome ? "vs" : "@"} {r.opponent} · {r.shortTime}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        className={`add-play-btn ${checked ? "added" : ""}`}
                        title={parlayMode ? "Add to Parlay Builder" : "Add to My Plays"}
                        onClick={() => onTogglePlay(playObj)}
                      >
                        {checked ? "✓" : "+"}
                      </button>
                    </div>

                    <div className="nbap-cc-prop-row" onClick={() => openInVisualizer(r)}>
                      <div>
                        <span className={`nbap-side-tag ${side.toLowerCase()}`}>{side}</span>{" "}
                        <strong className="nbap-cc-line">
                          {r.line} {r.marketLabel}
                        </strong>
                        <span className="nbap-cc-odds">
                          {dispOdds !== null ? `(${fmtOdds(dispOdds)} DK)` : `(Est ${fmtOdds(side === "OVER" ? r.fairOverOdds : r.fairUnderOdds)})`}
                        </span>
                      </div>
                      <div className="nbap-cc-chance">
                        <strong>{dispChance.toFixed(0)}%</strong>
                        <span>Chance</span>
                      </div>
                    </div>

                    <div className="nbap-cc-stats-strip">
                      <span className={`nbap-chip ${l10Pct >= 75 ? "good" : ""}`}>
                        L10: <b>{l10Hits}/{r.l10.total} ({l10Pct}%)</b>
                      </span>
                      <span className="nbap-chip">
                        Avg: <b>{r.l10.avg?.toFixed(1) ?? "—"}</b>
                      </span>
                      <span className={`nbap-chip dvp-${dvpToneClass(r.oppDefRank)}`}>
                        DvP: <b>#{r.oppDefRank} vs {r.posGroup}</b> ({r.oppDvpRankLabel})
                      </span>
                      <span className="nbap-chip">
                        Matchup: <b>{r.matchupScore}/100</b>
                      </span>
                      {dispEdge !== null && dispEdge > 0 && (
                        <span className="nbap-chip good">
                          Edge: <b>+{dispEdge.toFixed(1)}%</b>
                        </span>
                      )}
                    </div>

                    {r.outTeammates.length > 0 && (
                      <div className="nbap-cc-inj">
                        🚑 Boost: {r.outTeammates.map((t) => `${t.name} (${t.ppg} PPG)`).join(", ")} OUT
                      </div>
                    )}

                    <button
                      type="button"
                      className="nbap-open-viz-btn"
                      onClick={() => openInVisualizer(r)}
                    >
                      Open Chart, H2H &amp; Matchup Gauge ▸
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ======================== MODE 2: ASK PROPBOT VISUALIZER ======================== */}
      {mode === "visualizer" && vizPlayer && vizCalc && (
        <div className="nbap-viz-layout">
          {/* Quick Featured Player Pills */}
          <div className="nbap-quick-picks">
            <span className="nbap-qp-lbl">Quick Inspect:</span>
            {payload.props.slice(0, 8).map((r) => (
              <button
                key={r.id}
                type="button"
                className={`nbap-qp-chip ${vizPlayer.playerKey === r.playerKey && vizMarket === r.market ? "active" : ""}`}
                onClick={() => openInVisualizer(r)}
              >
                {r.name.split(" ").slice(-1)[0]} {r.line} {MARKET_OPTIONS.find((m) => m.key === r.market)?.short}
              </button>
            ))}
          </div>

          {/* Main Obsidian Hero Visualizer Card (Screenshots 1, 2, 3, 4 unified!) */}
          <div className="nbap-hero-card">
            {/* Player Identity + Matchup Box */}
            <div className="nbap-hero-top">
              <div className="nbap-hero-id">
                <img src={vizPlayer.headshot} alt={vizPlayer.name} className="nbap-hero-headshot" />
                <div>
                  <div className="nbap-hero-name-row">
                    <h3>{vizPlayer.name}</h3>
                    <span className="nbap-active-pill">
                      ● {vizPlayer.injuryStatus ? vizPlayer.injuryStatus.toUpperCase() : "ACTIVE"}
                    </span>
                  </div>
                  <div className="nbap-hero-bio">
                    {vizPlayer.pos} · {vizPlayer.team} {vizPlayer.jersey ? `#${vizPlayer.jersey}` : ""} ·{" "}
                    {[vizPlayer.height, vizPlayer.weight, vizPlayer.age ? `Age ${vizPlayer.age}` : ""].filter(Boolean).join(" · ")}
                  </div>
                  <div className="nbap-hero-avgs">
                    Season: <b>{vizPlayer.seasonAvgs.pts} PPG</b> · <b>{vizPlayer.seasonAvgs.reb} RPG</b> ·{" "}
                    <b>{vizPlayer.seasonAvgs.ast} APG</b> · <b>{vizPlayer.seasonAvgs.tpm} 3PM</b> · {vizPlayer.seasonAvgs.min} MIN
                  </div>
                </div>
              </div>

              <div className="nbap-matchup-pill-box">
                <div className="nbap-mpb-kicker">MATCHUP</div>
                <div className="nbap-mpb-logos">
                  <img src={vizPlayer.teamLogo} alt={vizPlayer.team} />
                  <span>{vizPlayer.isHome ? "vs" : "@"}</span>
                  <img src={vizPlayer.oppLogo} alt={vizPlayer.opponent} />
                </div>
                <div className="nbap-mpb-teams">
                  {vizPlayer.team} {vizPlayer.isHome ? "vs" : "@"} {vizPlayer.opponent}
                </div>
                <div className="nbap-mpb-time">{vizPlayer.timeLabel}</div>
              </div>
            </div>

            {/* Market Selector Pills + Interactive Alt-Line Slider */}
            <div className="nbap-viz-controls">
              <div className="nbap-mkt-pills">
                {MARKET_OPTIONS.map((m) => (
                  <button
                    key={m.key}
                    type="button"
                    className={`nbap-mkt-pill ${vizMarket === m.key ? "active" : ""}`}
                    onClick={() => {
                      setVizMarket(m.key);
                      const matched = payload.props.find(
                        (r) => r.playerKey === vizPlayer.playerKey && r.market === m.key
                      );
                      if (matched) {
                        setVizLine(matched.line);
                      } else {
                        const avg = vizPlayer.gameLog.length
                          ? vizPlayer.gameLog.slice(0, 10).reduce((a, g) => a + statFromLog(g, m.key), 0) /
                            Math.min(10, vizPlayer.gameLog.length)
                          : 5;
                        setVizLine(Math.max(0.5, Math.floor(avg) + 0.5));
                      }
                    }}
                  >
                    {m.short}
                  </button>
                ))}
              </div>

              <div className="nbap-alt-stepper">
                <span className="nbap-alt-lbl">Alt Line:</span>
                <button
                  type="button"
                  onClick={() => setVizLine((l) => Math.max(0.5, Math.round((l - 1) * 2) / 2))}
                >
                  −1
                </button>
                <button
                  type="button"
                  onClick={() => setVizLine((l) => Math.max(0.5, Math.round((l - 0.5) * 2) / 2))}
                >
                  −.5
                </button>
                <strong className="nbap-alt-val">{vizLine.toFixed(1)}</strong>
                <button
                  type="button"
                  onClick={() => setVizLine((l) => Math.round((l + 0.5) * 2) / 2)}
                >
                  +.5
                </button>
                <button
                  type="button"
                  onClick={() => setVizLine((l) => Math.round((l + 1) * 2) / 2)}
                >
                  +1
                </button>
              </div>
            </div>

            {/* THE QUEST Hero Callout + PropBot's Chance % (Screenshot 3!) */}
            <div className="nbap-quest-banner">
              <div>
                <div className="nbap-quest-kicker">THE TARGET · OVER {vizLine.toFixed(1)}</div>
                <div className="nbap-quest-main">
                  <span className="nbap-quest-num">{questTargetLabel}</span>
                  <span className="nbap-quest-stat">{MARKET_LABEL_MAP[vizMarket].toUpperCase()}</span>
                </div>
                <div className="nbap-quest-sub">
                  {vizMatchedProp && Math.abs(vizMatchedProp.line - vizLine) < 0.05 && vizMatchedProp.hasBookOdds
                    ? `DraftKings Live: Over ${fmtOdds(vizMatchedProp.overOdds)} · Under ${fmtOdds(vizMatchedProp.underOdds)} · Proj ${vizMatchedProp.projection.toFixed(1)}`
                    : `L10 Avg: ${vizCalc.l10S.avg.toFixed(1)} · Season Avg: ${vizCalc.sznS.avg.toFixed(1)} · L5 Avg: ${vizCalc.l5S.avg.toFixed(1)}`}
                </div>
              </div>

              <div className="nbap-quest-right">
                <div className="nbap-chance-hero">
                  <span className={`nbap-chance-big ${vizCalc.chancePct >= 60 ? "hot" : vizCalc.chancePct <= 42 ? "cold" : ""}`}>
                    {vizCalc.chancePct.toFixed(0)}%
                  </span>
                  <span className="nbap-chance-lbl">PropBot&apos;s Chance</span>
                </div>

                <button
                  type="button"
                  className={`nbap-track-hero-btn ${
                    activeCheckedIds.has(`nba-viz-${vizPlayer.playerKey}-${vizMarket}-${vizLine}`) ? "added" : ""
                  }`}
                  onClick={() =>
                    onTogglePlay({
                      id: `nba-viz-${vizPlayer.playerKey}-${vizMarket}-${vizLine}`,
                      sport: "NBA",
                      gameId: vizPlayer.gameId,
                      date: vizPlayer.date,
                      matchup: `${vizPlayer.team} ${vizPlayer.isHome ? "vs" : "@"} ${vizPlayer.opponent}`,
                      market: "Player Prop",
                      sideLabel: `${vizPlayer.name} OVER ${vizLine} ${MARKET_LABEL_MAP[vizMarket]}`,
                      odds: vizMatchedProp && Math.abs(vizMatchedProp.line - vizLine) < 0.05 ? vizMatchedProp.overOdds : -115,
                      modelProb: vizCalc.chancePct / 100,
                      units: 1.0,
                    })
                  }
                >
                  {activeCheckedIds.has(`nba-viz-${vizPlayer.playerKey}-${vizMarket}-${vizLine}`)
                    ? "✓ Added"
                    : parlayMode
                      ? "+ Add Leg to Parlay"
                      : "+ Track Prop"}
                </button>
              </div>
            </div>

            {/* Drill-Down Tabs Row (Screenshot 3!) */}
            <div className="nbap-viz-tabs">
              {(
                [
                  { id: "l10", label: `Last 10 (${vizCalc.l10S.hits}/${vizCalc.l10S.total})` },
                  {
                    id: "split",
                    label: `${vizPlayer.isHome ? "Home" : "Away"} (${vizCalc.splitS.hits}/${vizCalc.splitS.total})`,
                  },
                  { id: "h2h", label: `Head-to-Head vs ${vizPlayer.opponent} (${vizCalc.h2hS.total})` },
                  { id: "matchup", label: `Matchup Score (${vizCalc.matchupScore}/100)` },
                  {
                    id: "pos_vs",
                    label: `Last ${vizPlayer.last4PosVsOpp.length} ${posGroupFull(vizPlayer.posGroup)} vs ${vizPlayer.opponent}`,
                  },
                  { id: "why", label: "Injuries & Why" },
                ] as Array<{ id: VizSubTab; label: string }>
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={`nbap-vtab ${vizTab === t.id ? "active" : ""}`}
                  onClick={() => setVizTab(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {/* CHART VIEW: Last 10 / Home-Away / Head-to-Head Bar Chart (Screenshots 1, 3, 4!) */}
            {(vizTab === "l10" || vizTab === "split" || vizTab === "h2h") && (
              <div className="nbap-chart-panel">
                <div className="nbap-chart-head">
                  <span className="nbap-chart-title">
                    {vizTab === "l10"
                      ? `LAST ${vizCalc.chartBars.length} GAMES (${MARKET_LABEL_MAP[vizMarket].toUpperCase()})`
                      : vizTab === "split"
                        ? `${vizPlayer.isHome ? "HOME" : "AWAY"} GAMES (${MARKET_LABEL_MAP[vizMarket].toUpperCase()})`
                        : `HEAD-TO-HEAD VS ${vizPlayer.opponent} (2025–27)`}
                  </span>
                  <div className="nbap-chart-badges">
                    <span className="nbap-line-pill">LINE: {vizLine.toFixed(1)}</span>
                    <span className="nbap-hit-summary">
                      {questTargetLabel} in <b>{vizCalc.activeSplit.hits} of {vizCalc.activeSplit.total}</b> ({vizCalc.activeSplit.pct.toFixed(0)}%)
                    </span>
                  </div>
                </div>

                {vizCalc.chartBars.length === 0 ? (
                  <div className="cbb-empty-small">
                    No {vizTab === "h2h" ? `Head-to-Head games vs ${vizPlayer.opponent}` : "games"} found across the 2-season log.
                  </div>
                ) : (
                  <div className="nbap-bars-stage">
                    {/* Dotted Target Line */}
                    <div
                      className="nbap-target-line"
                      style={{
                        bottom: `${Math.min(92, Math.max(8, (vizLine / vizCalc.maxBarVal) * 100))}%`,
                      }}
                    />
                    {vizCalc.chartBars.map((g, i) => {
                      const val = statFromLog(g, vizMarket);
                      const hit = val > vizLine;
                      const hPct = Math.max(8, Math.min(98, (val / vizCalc.maxBarVal) * 100));
                      return (
                        <div key={`${g.eventId}-${i}`} className="nbap-bar-col">
                          <div className="nbap-bar-track">
                            <div
                              className={`nbap-bar-fill ${hit ? "hit" : "miss"}`}
                              style={{ height: `${hPct}%` }}
                              title={`${g.date} ${g.isHome ? "vs" : "@"} ${g.opp}: ${val} ${MARKET_LABEL_MAP[vizMarket]} (${g.min} MIN)`}
                            >
                              <span className="nbap-bar-val">{val}</span>
                            </div>
                          </div>
                          <span className="nbap-bar-opp">
                            {g.isHome ? "vs" : "@"} {g.opp}
                          </span>
                          <span className="nbap-bar-dt">{g.date.slice(5)}</span>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Compact H2H Table beneath H2H chart (Screenshot 4!) */}
                {vizTab === "h2h" && vizPlayer.h2hLog.length > 0 && (
                  <div className="table-scroll" style={{ marginTop: 12 }}>
                    <table className="cbb-mini-table">
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th>Matchup</th>
                          <th>MIN</th>
                          <th>PTS</th>
                          <th>REB</th>
                          <th>AST</th>
                          <th>3PM</th>
                          <th>PRA</th>
                        </tr>
                      </thead>
                      <tbody>
                        {vizPlayer.h2hLog.map((g, i) => (
                          <tr key={`h2h-${g.eventId}-${i}`}>
                            <td>{g.date}</td>
                            <td>
                              {g.isHome ? "vs" : "@"} {g.opp} ({g.result})
                            </td>
                            <td>{g.min}</td>
                            <td><b>{g.pts}</b></td>
                            <td>{g.reb}</td>
                            <td>{g.ast}</td>
                            <td>{g.tpm}</td>
                            <td>{g.pts + g.reb + g.ast}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* MATCHUP SCORE GAUGE & 3 CONTEXT CARDS (Screenshot 2: Breanna Stewart style!) */}
            {vizTab === "matchup" && (
              <div className="nbap-matchup-view">
                <div className={`nbap-gauge-banner tone-${vizCalc.matchupLabel.toLowerCase()}`}>
                  <div className="nbap-gauge-svg-wrap">
                    <svg viewBox="0 0 120 72" className="nbap-gauge-svg">
                      <path
                        d="M 14 62 A 46 46 0 0 1 106 62"
                        fill="none"
                        stroke="rgba(148,163,184,0.22)"
                        strokeWidth="10"
                        strokeLinecap="round"
                      />
                      <path
                        d="M 14 62 A 46 46 0 0 1 106 62"
                        fill="none"
                        stroke={
                          vizCalc.matchupScore >= 64
                            ? "#10b981"
                            : vizCalc.matchupScore <= 38
                              ? "#ef4444"
                              : "#38bdf8"
                        }
                        strokeWidth="10"
                        strokeLinecap="round"
                        strokeDasharray="145"
                        strokeDashoffset={145 - (145 * vizCalc.matchupScore) / 100}
                      />
                    </svg>
                    <div className="nbap-gauge-num">
                      <strong>{vizCalc.matchupScore}</strong>
                      <span>OF 100</span>
                    </div>
                  </div>
                  <div>
                    <div className="nbap-gauge-kicker">MATCHUP SCORE</div>
                    <div className={`nbap-gauge-verdict tone-${vizCalc.matchupLabel.toLowerCase()}`}>
                      {vizCalc.matchupLabel}
                    </div>
                    <div className="nbap-gauge-sub">
                      in tonight&apos;s matchup {vizPlayer.isHome ? "vs" : "@"} {vizPlayer.oppName}
                    </div>
                  </div>
                </div>

                <div className="nbap-ctx-grid">
                  <div className="nbap-ctx-card">
                    <div className="nbap-ctx-kicker">
                      {MARKET_OPTIONS.find((m) => m.key === vizMarket)?.short} ALLOWED TO {vizPlayer.posGroup}
                    </div>
                    <div className="nbap-ctx-val">{vizCalc.dvpAllowed.toFixed(1)}</div>
                    <div className={`nbap-ctx-rank dvp-${dvpToneClass(vizCalc.dvpRank)}`}>
                      {vizCalc.dvpRank >= 16
                        ? `${ordinal(31 - vizCalc.dvpRank)} Most Allowed`
                        : `${ordinal(vizCalc.dvpRank)} Fewest Allowed`}
                    </div>
                  </div>

                  <div className="nbap-ctx-card">
                    <div className="nbap-ctx-kicker">OPP DEF RATING</div>
                    <div className="nbap-ctx-val">{vizPlayer.oppDefense.defRating.toFixed(1)}</div>
                    <div className={`nbap-ctx-rank dvp-${dvpToneClass(vizCalc.defRank)}`}>
                      {vizCalc.defRank >= 16
                        ? `${ordinal(31 - vizCalc.defRank)} Worst D`
                        : `${ordinal(vizCalc.defRank)} Best D`}
                    </div>
                  </div>

                  <div className="nbap-ctx-card">
                    <div className="nbap-ctx-kicker">OPP PACE</div>
                    <div className="nbap-ctx-val">{vizPlayer.oppDefense.pace.toFixed(1)}</div>
                    <div className={`nbap-ctx-rank ${vizCalc.paceRank <= 10 ? "dvp-weak" : "dvp-mid"}`}>
                      {vizCalc.paceRank <= 15
                        ? `${ordinal(vizCalc.paceRank)} Fastest`
                        : `${ordinal(31 - vizCalc.paceRank)} Slowest`}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* LAST 4 SAME-POSITION PLAYERS VS OPPONENT (Screenshot 4: Jarrett Allen style!) */}
            {vizTab === "pos_vs" && (
              <div className="nbap-posvs-panel">
                <div className="nbap-chart-head">
                  <span className="nbap-chart-title">
                    LAST {vizPlayer.last4PosVsOpp.length} {posGroupFull(vizPlayer.posGroup).toUpperCase()} VS {vizPlayer.opponent}
                  </span>
                  <span className={`nbap-chip dvp-${dvpToneClass(vizCalc.dvpRank)}`}>
                    {vizPlayer.opponent} DvP Rank: #{vizCalc.dvpRank}/30 vs {vizPlayer.posGroup}
                  </span>
                </div>
                {vizPlayer.last4PosVsOpp.length === 0 ? (
                  <div className="cbb-empty-small">No recent positional box scores available.</div>
                ) : (
                  <div className="nbap-posvs-grid">
                    {vizPlayer.last4PosVsOpp.map((p, idx) => {
                      const val =
                        vizMarket === "pts"
                          ? p.pts
                          : vizMarket === "reb"
                            ? p.reb
                            : vizMarket === "ast"
                              ? p.ast
                              : vizMarket === "tpm"
                                ? p.tpm
                                : vizMarket === "blk"
                                  ? p.blk
                                  : vizMarket === "stl"
                                    ? p.stl
                                    : p.pra;
                      const hit = val > vizLine;
                      return (
                        <div key={`${p.name}-${idx}`} className={`nbap-posvs-card ${hit ? "hit" : "miss"}`}>
                          <div className="nbap-posvs-val">{val}</div>
                          <div className="nbap-posvs-name">{p.name}</div>
                          <div className="nbap-posvs-meta">
                            {p.team} · {p.pos} · {p.min}m · {p.date.slice(5)}
                          </div>
                          <div className="nbap-posvs-line">
                            {p.pts}P / {p.reb}R / {p.ast}A / {p.tpm} 3PM
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* INJURIES & WHY BREAKDOWN */}
            {vizTab === "why" && (
              <div className="nbap-why-panel">
                <div className="nbap-why-row">
                  <b>Hit-Rate Foundation:</b> {vizPlayer.name} has cleared {questTargetLabel}{" "}
                  {MARKET_LABEL_MAP[vizMarket]} in <b>{vizCalc.l10S.hits} of his last {vizCalc.l10S.total}</b>{" "}
                  ({vizCalc.l10S.pct.toFixed(0)}%, avg {vizCalc.l10S.avg.toFixed(1)}) and{" "}
                  <b>{vizCalc.sznS.hits}/{vizCalc.sznS.total}</b> ({vizCalc.sznS.pct.toFixed(0)}%) on the season.
                </div>
                <div className="nbap-why-row">
                  <b>Opponent Matchup ({vizCalc.matchupScore}/100 {vizCalc.matchupLabel}):</b>{" "}
                  {vizPlayer.oppName} ranks <b>#{vizCalc.dvpRank}/30</b> against {posGroupFull(vizPlayer.posGroup)} in{" "}
                  {MARKET_LABEL_MAP[vizMarket]} ({vizCalc.dvpAllowed.toFixed(1)}/game allowed), with a{" "}
                  <b>{vizPlayer.oppDefense.defRating.toFixed(1)}</b> Def Rating (#{vizCalc.defRank}) and{" "}
                  <b>{vizPlayer.oppDefense.pace.toFixed(1)}</b> Pace (#{vizCalc.paceRank}).
                </div>
                <div className="nbap-why-row">
                  <b>Teammate Injury Usage Context:</b>{" "}
                  {vizPlayer.outTeammates.length > 0
                    ? `${vizPlayer.outTeammates.map((t) => `${t.name} (${t.ppg} PPG, ${t.apg} APG)`).join(" & ")} ruled OUT/Doubtful — boosting usage & opportunity for ${vizPlayer.name}.`
                    : `No major high-usage teammates currently ruled OUT for ${vizPlayer.team}.`}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ======================== MODE 3: FULL PROPS SCANNER ======================== */}
      {mode === "scanner" && (
        <div className="panel nbap-scanner-panel">
          <div className="nbap-scan-filters">
            <div className="nbap-mkt-pills">
              {MARKET_OPTIONS.map((m) => {
                const active = scanMarkets.includes(m.key);
                return (
                  <button
                    key={m.key}
                    type="button"
                    className={`nbap-mkt-pill ${active ? "active" : ""}`}
                    onClick={() =>
                      setScanMarkets((prev) =>
                        prev.includes(m.key)
                          ? prev.length > 1
                            ? prev.filter((x) => x !== m.key)
                            : prev
                          : [...prev, m.key]
                      )
                    }
                  >
                    {m.short}
                  </button>
                );
              })}
            </div>

            <div className="rules-grid">
              <div className="rule-field">
                <span>Side</span>
                <div className="cbb-period-switch">
                  <button
                    type="button"
                    className={`cbb-period-btn ${scanSide === "OVER" ? "active" : ""}`}
                    onClick={() => setScanSide("OVER")}
                  >
                    Over
                  </button>
                  <button
                    type="button"
                    className={`cbb-period-btn ${scanSide === "UNDER" ? "active" : ""}`}
                    onClick={() => setScanSide("UNDER")}
                  >
                    Under
                  </button>
                </div>
              </div>

              <label className="rule-field">
                <span>Position</span>
                <select
                  className="cbb-conf-select"
                  value={scanPos}
                  onChange={(e) => setScanPos(e.target.value as "ALL" | "G" | "F" | "C")}
                >
                  <option value="ALL">All Pos</option>
                  <option value="G">Guards (G)</option>
                  <option value="F">Forwards (F)</option>
                  <option value="C">Centers (C)</option>
                </select>
              </label>

              <label className="rule-field">
                <span>Opp DvP Rank ({scanMinDvp}–{scanMaxDvp})</span>
                <div className="nbap-range-pair">
                  <input
                    type="range"
                    min={1}
                    max={30}
                    value={scanMinDvp}
                    onChange={(e) => setScanMinDvp(Math.min(Number(e.target.value), scanMaxDvp))}
                  />
                  <input
                    type="range"
                    min={1}
                    max={30}
                    value={scanMaxDvp}
                    onChange={(e) => setScanMaxDvp(Math.max(Number(e.target.value), scanMinDvp))}
                  />
                </div>
              </label>

              <label className="rule-field">
                <span>Min L10 %</span>
                <input
                  type="number"
                  className="rule-input"
                  value={scanMinL10}
                  min={0}
                  max={100}
                  step={10}
                  onChange={(e) => setScanMinL10(Number(e.target.value) || 0)}
                />
              </label>

              <label className="rule-field">
                <span>Min Odds</span>
                <input
                  type="number"
                  className="rule-input"
                  value={scanMinOdds}
                  onChange={(e) => setScanMinOdds(Number(e.target.value) || -500)}
                />
              </label>

              <label className="rule-field">
                <span>Max Odds</span>
                <input
                  type="number"
                  className="rule-input"
                  value={scanMaxOdds}
                  onChange={(e) => setScanMaxOdds(Number(e.target.value) || 500)}
                />
              </label>

              <label className="rule-field nbap-dk-check">
                <input
                  type="checkbox"
                  checked={scanDkOnly}
                  onChange={(e) => setScanDkOnly(e.target.checked)}
                />
                <span>Live DK Only</span>
              </label>

              <input
                type="text"
                className="cbb-search-input"
                placeholder="Filter player or team..."
                value={scanSearch}
                onChange={(e) => setScanSearch(e.target.value)}
              />
            </div>

            <SavedFilterBar
              scope="nba_props"
              currentConfig={{
                scanMarkets,
                scanSide,
                scanPos,
                scanMinDvp,
                scanMaxDvp,
                scanMinL10,
                scanMinOdds,
                scanMaxOdds,
                scanDkOnly,
              }}
              onApplyConfig={applyScannerConfig}
              onResetDefaults={resetScanner}
              cloudSignedIn={cloudSignedIn}
            />
          </div>

          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Player</th>
                  <th>Matchup</th>
                  <th>Prop</th>
                  <th>Odds</th>
                  <th>Chance</th>
                  <th>Edge</th>
                  <th>L10</th>
                  <th>Season</th>
                  <th>H2H</th>
                  <th>DvP</th>
                  <th>Matchup</th>
                  <th>+</th>
                </tr>
              </thead>
              <tbody>
                {scannerRows.map((r) => {
                  const playObj = toPlayPayload(r, scanSide);
                  const checked = activeCheckedIds.has(playObj.id);
                  const odds = scanSide === "OVER" ? r.overOdds : r.underOdds;
                  const chance = scanSide === "OVER" ? r.overChance : r.underChance;
                  const edge = scanSide === "OVER" ? r.overEdge : r.underEdge;
                  const l10Hits = scanSide === "OVER" ? r.l10.hits : r.l10.total - r.l10.hits;
                  const l10Pct = r.l10.total > 0 ? Math.round((100 * l10Hits) / r.l10.total) : 0;
                  const sznHits = scanSide === "OVER" ? r.szn.hits : r.szn.total - r.szn.hits;
                  const sznPct = r.szn.total > 0 ? Math.round((100 * sznHits) / r.szn.total) : 0;

                  return (
                    <tr key={r.id} className="nbap-scan-row">
                      <td>
                        <button
                          type="button"
                          className="nbap-scan-player-btn"
                          onClick={() => openInVisualizer(r)}
                        >
                          <img src={r.headshot} alt={r.name} className="nbap-scan-img" />
                          <span>
                            <b>{r.name}</b> <small>{r.pos} · {r.team}</small>
                          </span>
                        </button>
                      </td>
                      <td>
                        {r.isHome ? "vs" : "@"} {r.opponent}
                      </td>
                      <td>
                        <b>
                          {scanSide} {r.line}
                        </b>{" "}
                        {MARKET_OPTIONS.find((m) => m.key === r.market)?.short}
                      </td>
                      <td className="mono">{odds !== null ? fmtOdds(odds) : "Est"}</td>
                      <td className={chance >= 62 ? "pos" : ""}>
                        <b>{chance.toFixed(0)}%</b>
                      </td>
                      <td className={(edge ?? 0) > 0 ? "pos" : ""}>
                        {edge !== null ? `${edge >= 0 ? "+" : ""}${edge.toFixed(1)}%` : "—"}
                      </td>
                      <td className={l10Pct >= 75 ? "pos" : ""}>
                        {l10Hits}/{r.l10.total} ({l10Pct}%)
                      </td>
                      <td>
                        {sznHits}/{r.szn.total} ({sznPct}%)
                      </td>
                      <td>
                        {r.h2h.total > 0 ? `${r.h2h.hits}/${r.h2h.total}` : "—"}
                      </td>
                      <td>
                        <span className={`nbap-chip dvp-${dvpToneClass(r.oppDefRank)}`}>
                          #{r.oppDefRank}
                        </span>
                      </td>
                      <td>
                        <b>{r.matchupScore}</b>/100
                      </td>
                      <td>
                        <button
                          type="button"
                          className={`add-play-btn ${checked ? "added" : ""}`}
                          onClick={() => onTogglePlay(playObj)}
                        >
                          {checked ? "✓" : "+"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
