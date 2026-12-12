"use client";

import React, { useMemo, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { AuthProfileModal } from "@/components/AuthProfileModal";
import { ProfileHeaderControls } from "@/components/ProfileHeaderControls";
import type { TrackedPlay } from "@/lib/canvasCards";
import { useBackyardAccount } from "@/lib/useBackyardAccount";

type PeriodKey = "all" | "today" | "week" | "month" | "year";
type DisplayMode = "both" | "units" | "dollars";

const MONTH_NAMES = [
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

const MONTH_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function pad2(n: number): string {
  return n < 10 ? `0${n}` : `${n}`;
}

function toIsoDate(year: number, monthIdx0: number, day: number): string {
  return `${year}-${pad2(monthIdx0 + 1)}-${pad2(day)}`;
}

function parseIsoDate(iso: string): { year: number; month: number; day: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!m) return null;
  return {
    year: Number(m[1]),
    month: Number(m[2]) - 1,
    day: Number(m[3]),
  };
}

function getLocalTodayIso(): string {
  const now = new Date();
  return toIsoDate(now.getFullYear(), now.getMonth(), now.getDate());
}

function formatReadableDate(iso: string): string {
  const p = parseIsoDate(iso);
  if (!p) return iso;
  return `${MONTH_SHORT[p.month]} ${p.day}, ${p.year}`;
}

function calcWinProfitUnits(units: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? units * (o / 100) : units * (100 / Math.abs(o));
}

function getPlayNetUnits(play: TrackedPlay): number | null {
  if (play.status === "WIN") return calcWinProfitUnits(play.units, play.odds);
  if (play.status === "LOSS") return -play.units;
  if (play.status === "PUSH") return 0;
  return null;
}

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function fmtSignedUnits(val: number): string {
  if (Math.abs(val) < 0.005) return "0.00u";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}u`;
}

function fmtSignedDollars(val: number, compact = false): string {
  if (Math.abs(val) < 0.005) return "$0";
  const sign = val > 0 ? "+" : "-";
  const abs = Math.abs(val);
  if (compact) {
    return abs >= 100
      ? `${sign}$${Math.round(abs).toLocaleString()}`
      : `${sign}$${abs.toFixed(2).replace(/\.00$/, "")}`;
  }
  return `${sign}$${abs.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

interface BucketStats {
  total: number;
  wins: number;
  losses: number;
  pushes: number;
  pending: number;
  gradedRiskU: number;
  netU: number;
  roi: number | null;
}

function summarizePlays(list: TrackedPlay[]): BucketStats {
  let wins = 0;
  let losses = 0;
  let pushes = 0;
  let pending = 0;
  let gradedRiskU = 0;
  let netU = 0;

  for (const p of list) {
    if (p.status === "WIN") {
      wins += 1;
      gradedRiskU += p.units;
      netU += calcWinProfitUnits(p.units, p.odds);
    } else if (p.status === "LOSS") {
      losses += 1;
      gradedRiskU += p.units;
      netU -= p.units;
    } else if (p.status === "PUSH") {
      pushes += 1;
    } else {
      pending += 1;
    }
  }

  return {
    total: list.length,
    wins,
    losses,
    pushes,
    pending,
    gradedRiskU,
    netU,
    roi: gradedRiskU > 0 ? (netU / gradedRiskU) * 100 : null,
  };
}

function getWeekBounds(todayIso: string): { startIso: string; endIso: string } {
  const p = parseIsoDate(todayIso);
  if (!p) return { startIso: "", endIso: "" };
  const d = new Date(p.year, p.month, p.day);
  const dow = d.getDay(); // 0 = Sun
  const start = new Date(p.year, p.month, p.day - dow);
  const end = new Date(p.year, p.month, p.day + (6 - dow));
  return {
    startIso: toIsoDate(start.getFullYear(), start.getMonth(), start.getDate()),
    endIso: toIsoDate(end.getFullYear(), end.getMonth(), end.getDate()),
  };
}

function normalizePlayDate(play: TrackedPlay): string {
  if (play.date && /^\d{4}-\d{2}-\d{2}/.test(play.date)) {
    return play.date.slice(0, 10);
  }
  if (play.addedAt && /^\d{4}-\d{2}-\d{2}/.test(play.addedAt)) {
    return play.addedAt.slice(0, 10);
  }
  return "";
}

export default function BetTrackerPage() {
  const account = useBackyardAccount();
  const [authModalOpen, setAuthModalOpen] = useState(false);

  // SSR-safe local today date
  const todayIso = useSyncExternalStore(
    () => () => {},
    () => getLocalTodayIso(),
    () => "2026-12-11"
  );

  const todayParts = useMemo(
    () => parseIsoDate(todayIso) ?? { year: 2026, month: 11, day: 11 },
    [todayIso]
  );

  // Calendar view month/year state (null means follow today's month/year)
  const [viewCursor, setViewCursor] = useState<{ year: number; month: number } | null>(
    null
  );
  const viewYear = viewCursor?.year ?? todayParts.year;
  const viewMonth = viewCursor?.month ?? todayParts.month;

  // Filters
  const [activePeriod, setActivePeriod] = useState<PeriodKey>("all");
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [sportFilter, setSportFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [displayMode, setDisplayMode] = useState<DisplayMode>("both");

  // Group all plays by YYYY-MM-DD
  const playsByDate = useMemo(() => {
    const map = new Map<string, TrackedPlay[]>();
    for (const p of account.trackedPlays) {
      const iso = normalizePlayDate(p);
      if (!iso) continue;
      const arr = map.get(iso);
      if (arr) arr.push(p);
      else map.set(iso, [p]);
    }
    return map;
  }, [account.trackedPlays]);

  const statsByDate = useMemo(() => {
    const map = new Map<string, BucketStats>();
    for (const [iso, list] of playsByDate.entries()) {
      map.set(iso, summarizePlays(list));
    }
    return map;
  }, [playsByDate]);

  // Period Summaries: Today / This Week / This Month / This Year / All-Time
  const weekBounds = useMemo(() => getWeekBounds(todayIso), [todayIso]);
  const currentMonthPrefix = `${todayParts.year}-${pad2(todayParts.month + 1)}`;
  const currentYearPrefix = `${todayParts.year}-`;

  const periodStats = useMemo(() => {
    const todayPlays: TrackedPlay[] = [];
    const weekPlays: TrackedPlay[] = [];
    const monthPlays: TrackedPlay[] = [];
    const yearPlays: TrackedPlay[] = [];

    for (const p of account.trackedPlays) {
      const d = normalizePlayDate(p);
      if (!d) continue;
      if (d === todayIso) todayPlays.push(p);
      if (weekBounds.startIso && d >= weekBounds.startIso && d <= weekBounds.endIso) {
        weekPlays.push(p);
      }
      if (d.startsWith(currentMonthPrefix)) monthPlays.push(p);
      if (d.startsWith(currentYearPrefix)) yearPlays.push(p);
    }

    return {
      today: summarizePlays(todayPlays),
      week: summarizePlays(weekPlays),
      month: summarizePlays(monthPlays),
      year: summarizePlays(yearPlays),
      all: summarizePlays(account.trackedPlays),
    };
  }, [
    account.trackedPlays,
    todayIso,
    weekBounds.startIso,
    weekBounds.endIso,
    currentMonthPrefix,
    currentYearPrefix,
  ]);

  // Calendar grid (rows of 7 days + weekly summary stats)
  const calendarWeeks = useMemo(() => {
    const firstDayDow = new Date(viewYear, viewMonth, 1).getDay();
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const totalCells = Math.ceil((firstDayDow + daysInMonth) / 7) * 7;

    const weeks: Array<{
      weekIdx: number;
      days: Array<{
        iso: string;
        dayNum: number;
        inMonth: boolean;
        stats: BucketStats | null;
      }>;
      weekStats: BucketStats;
    }> = [];

    for (let i = 0; i < totalCells; i += 7) {
      const rowDays: Array<{
        iso: string;
        dayNum: number;
        inMonth: boolean;
        stats: BucketStats | null;
      }> = [];
      const rowPlays: TrackedPlay[] = [];

      for (let dOffset = 0; dOffset < 7; dOffset++) {
        const cellDate = new Date(viewYear, viewMonth, 1 - firstDayDow + i + dOffset);
        const iso = toIsoDate(
          cellDate.getFullYear(),
          cellDate.getMonth(),
          cellDate.getDate()
        );
        const inMonth = cellDate.getMonth() === viewMonth;
        const dayStats = statsByDate.get(iso) ?? null;
        if (inMonth) {
          const dayList = playsByDate.get(iso);
          if (dayList) rowPlays.push(...dayList);
        }
        rowDays.push({
          iso,
          dayNum: cellDate.getDate(),
          inMonth,
          stats: dayStats,
        });
      }

      weeks.push({
        weekIdx: i / 7,
        days: rowDays,
        weekStats: summarizePlays(rowPlays),
      });
    }

    return weeks;
  }, [viewYear, viewMonth, statsByDate, playsByDate]);

  // Displayed Month summary
  const displayedMonthPrefix = `${viewYear}-${pad2(viewMonth + 1)}`;
  const displayedMonthStats = useMemo(() => {
    const list = account.trackedPlays.filter((p) =>
      normalizePlayDate(p).startsWith(displayedMonthPrefix)
    );
    return summarizePlays(list);
  }, [account.trackedPlays, displayedMonthPrefix]);

  // 12-Month Breakdown for displayed year
  const yearlyMonths = useMemo(() => {
    const byMonth: TrackedPlay[][] = Array.from({ length: 12 }, () => []);
    const allYearPlays: TrackedPlay[] = [];
    for (const p of account.trackedPlays) {
      const parsed = parseIsoDate(normalizePlayDate(p));
      if (!parsed || parsed.year !== viewYear) continue;
      byMonth[parsed.month].push(p);
      allYearPlays.push(p);
    }
    return {
      months: byMonth.map((list, idx) => ({
        monthIdx: idx,
        label: MONTH_SHORT[idx],
        stats: summarizePlays(list),
      })),
      yearTotal: summarizePlays(allYearPlays),
    };
  }, [account.trackedPlays, viewYear]);

  // Filtered Bet History List
  const filteredPlays = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return account.trackedPlays
      .filter((p) => {
        const d = normalizePlayDate(p);
        if (selectedDate) {
          if (d !== selectedDate) return false;
        } else if (activePeriod === "today") {
          if (d !== todayIso) return false;
        } else if (activePeriod === "week") {
          if (!weekBounds.startIso || d < weekBounds.startIso || d > weekBounds.endIso) {
            return false;
          }
        } else if (activePeriod === "month") {
          if (!d.startsWith(currentMonthPrefix)) return false;
        } else if (activePeriod === "year") {
          if (!d.startsWith(currentYearPrefix)) return false;
        }

        if (sportFilter !== "ALL" && (p.sport || "NHL") !== sportFilter) return false;
        if (statusFilter !== "ALL" && p.status !== statusFilter) return false;

        if (q) {
          const hay = `${p.matchup} ${p.sideLabel} ${p.market} ${p.sport || ""} ${
            p.actualSummary || ""
          } ${p.legs?.map((l) => `${l.matchup} ${l.sideLabel}`).join(" ") || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        const da = normalizePlayDate(a);
        const db = normalizePlayDate(b);
        if (da !== db) return db.localeCompare(da);
        return (b.addedAt || "").localeCompare(a.addedAt || "");
      });
  }, [
    account.trackedPlays,
    selectedDate,
    activePeriod,
    todayIso,
    weekBounds.startIso,
    weekBounds.endIso,
    currentMonthPrefix,
    currentYearPrefix,
    sportFilter,
    statusFilter,
    searchQuery,
  ]);

  const filteredSummary = useMemo(() => summarizePlays(filteredPlays), [filteredPlays]);

  const goPrevMonth = () => {
    if (viewMonth === 0) setViewCursor({ year: viewYear - 1, month: 11 });
    else setViewCursor({ year: viewYear, month: viewMonth - 1 });
  };

  const goNextMonth = () => {
    if (viewMonth === 11) setViewCursor({ year: viewYear + 1, month: 0 });
    else setViewCursor({ year: viewYear, month: viewMonth + 1 });
  };

  const jumpToToday = () => {
    setViewCursor({ year: todayParts.year, month: todayParts.month });
    setSelectedDate(null);
    setActivePeriod("all");
  };

  const renderPrimaryNet = (netU: number, hasGraded: boolean, compact = false) => {
    if (!hasGraded) return "—";
    if (displayMode === "dollars" && account.unitSize) {
      return fmtSignedDollars(netU * account.unitSize, compact);
    }
    if (displayMode === "units" || !account.unitSize) {
      return fmtSignedUnits(netU);
    }
    return fmtSignedDollars(netU * account.unitSize, compact);
  };

  const renderSecondaryNet = (netU: number, hasGraded: boolean) => {
    if (!hasGraded) return null;
    if (displayMode === "both" && account.unitSize) {
      return fmtSignedUnits(netU);
    }
    return null;
  };

  const periodCards: Array<{
    key: PeriodKey;
    label: string;
    sublabel: string;
    stats: BucketStats;
  }> = [
    {
      key: "today",
      label: "Today",
      sublabel: formatReadableDate(todayIso),
      stats: periodStats.today,
    },
    {
      key: "week",
      label: "This Week",
      sublabel:
        weekBounds.startIso && weekBounds.endIso
          ? `${formatReadableDate(weekBounds.startIso).replace(/, \d{4}/, "")} – ${formatReadableDate(weekBounds.endIso).replace(/, \d{4}/, "")}`
          : "Sun – Sat",
      stats: periodStats.week,
    },
    {
      key: "month",
      label: "This Month",
      sublabel: `${MONTH_NAMES[todayParts.month]} ${todayParts.year}`,
      stats: periodStats.month,
    },
    {
      key: "year",
      label: "This Year",
      sublabel: `${todayParts.year} YTD`,
      stats: periodStats.year,
    },
    {
      key: "all",
      label: "All-Time",
      sublabel: `${periodStats.all.total} tracked plays`,
      stats: periodStats.all,
    },
  ];

  const activeFilterLabel = selectedDate
    ? formatReadableDate(selectedDate)
    : activePeriod === "today"
      ? `Today (${formatReadableDate(todayIso)})`
      : activePeriod === "week"
        ? "This Week"
        : activePeriod === "month"
          ? `${MONTH_NAMES[todayParts.month]} ${todayParts.year}`
          : activePeriod === "year"
            ? `${todayParts.year}`
            : "All Plays";

  return (
    <div className="by-shell">
      {/* Matching Expanded Backyard Sports Header */}
      <header className="site-header by-hero-header">
        <div className="header-inner">
          <div className="header-top by-hero-top">
            <Link href="/" className="brand-block by-hero-brand tracker-brand-link">
              <div className="brand-mark by-brand-mark by-hero-mark">BS</div>
              <div>
                <div className="by-brand-eyebrow">
                  BACKYARD SPORTS · PERSONAL BET TRACKER &amp; P&amp;L CALENDAR
                </div>
                <h1 className="brand-title by-hero-title">Bet Tracker</h1>
                <div className="brand-sub by-hero-sub">
                  Daily, Weekly, Monthly &amp; Yearly Profit Calendar · Auto-Graded Bet History
                </div>
              </div>
            </Link>

            <div className="by-header-right-col">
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
                isTrackerPage
              />

              <div className="by-header-actions-row">
                <Link href="/" className="by-back-home-btn" id="btn-back-to-sports">
                  ← Back to Sports
                </Link>
              </div>
            </div>
          </div>
        </div>
      </header>

      <main className="main-container tracker-page">
        {/* Guest Sync Nudge Banner */}
        {!account.user && (
          <div className="tracker-guest-banner">
            <div>
              <strong>Local Guest Mode</strong> — Your My Plays are saved on this browser. Sign
              in to cloud-sync your Bet Tracker &amp; Unit Size across every device.
            </div>
            <button
              type="button"
              className="btn-primary"
              onClick={() => setAuthModalOpen(true)}
            >
              Sign In to Sync
            </button>
          </div>
        )}

        {/* Top Bar: Unit Display Toggle & Quick Unit Notice */}
        <div className="tracker-top-strip">
          <div className="tracker-top-left">
            <h2 className="tracker-section-title">Performance Breakdown</h2>
            <span className="tracker-unit-pill">
              {account.unitSize
                ? `1u = $${account.unitSize.toLocaleString()}`
                : "Set Unit Size ($) in Profile menu to see dollar P&L"}
            </span>
          </div>

          <div className="tracker-display-toggle" role="group" aria-label="Display format">
            <button
              type="button"
              className={displayMode === "both" ? "active" : ""}
              onClick={() => setDisplayMode("both")}
            >
              $ &amp; Units
            </button>
            <button
              type="button"
              className={displayMode === "units" ? "active" : ""}
              onClick={() => setDisplayMode("units")}
            >
              Units
            </button>
            <button
              type="button"
              className={displayMode === "dollars" ? "active" : ""}
              onClick={() => setDisplayMode("dollars")}
            >
              Dollars ($)
            </button>
          </div>
        </div>

        {/* 5 Period KPI Cards: Today / Week / Month / Year / All-Time */}
        <section className="tracker-period-grid" aria-label="Performance periods">
          {periodCards.map((card) => {
            const hasGraded =
              card.stats.wins + card.stats.losses + card.stats.pushes > 0;
            const toneClass = !hasGraded
              ? "tone-flat"
              : card.stats.netU > 0.005
                ? "tone-pos"
                : card.stats.netU < -0.005
                  ? "tone-neg"
                  : "tone-flat";
            const isSelected = !selectedDate && activePeriod === card.key;

            return (
              <button
                key={card.key}
                id={`period-card-${card.key}`}
                type="button"
                className={`tracker-period-card ${isSelected ? "selected" : ""}`}
                onClick={() => {
                  setSelectedDate(null);
                  setActivePeriod(card.key);
                }}
              >
                <div className="tracker-period-head">
                  <span className="tracker-period-label">{card.label}</span>
                  <span className="tracker-period-sub">{card.sublabel}</span>
                </div>

                <div className={`tracker-period-main ${toneClass}`}>
                  {renderPrimaryNet(card.stats.netU, hasGraded)}
                </div>

                <div className="tracker-period-secondary">
                  {renderSecondaryNet(card.stats.netU, hasGraded) ? (
                    <span className={`tracker-period-units ${toneClass}`}>
                      {renderSecondaryNet(card.stats.netU, hasGraded)}
                    </span>
                  ) : (
                    <span className="tracker-period-units tone-flat">
                      {account.unitSize ? "No graded bets" : "Units mode"}
                    </span>
                  )}
                  {card.stats.roi !== null && (
                    <span className={`tracker-period-roi ${toneClass}`}>
                      {card.stats.roi >= 0 ? "+" : ""}
                      {card.stats.roi.toFixed(1)}% ROI
                    </span>
                  )}
                </div>

                <div className="tracker-period-foot">
                  <span>
                    {card.stats.wins}-{card.stats.losses}
                    {card.stats.pushes > 0 ? `-${card.stats.pushes}` : ""}
                  </span>
                  {card.stats.pending > 0 && (
                    <span className="tracker-pending-chip">
                      {card.stats.pending} pending
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </section>

        {/* Interactive Monthly P&L Calendar with Weekly Totals Column */}
        <section className="panel tracker-cal-panel" aria-label="Monthly profit calendar">
          <div className="tracker-cal-header">
            <div className="tracker-cal-nav">
              <button
                id="btn-cal-prev"
                type="button"
                className="btn-secondary tracker-cal-nav-btn"
                onClick={goPrevMonth}
                aria-label="Previous month"
              >
                ‹
              </button>
              <h3 className="tracker-cal-title">
                {MONTH_NAMES[viewMonth]} {viewYear}
              </h3>
              <button
                id="btn-cal-next"
                type="button"
                className="btn-secondary tracker-cal-nav-btn"
                onClick={goNextMonth}
                aria-label="Next month"
              >
                ›
              </button>
              <button
                id="btn-cal-today"
                type="button"
                className="btn-secondary tracker-cal-today-btn"
                onClick={jumpToToday}
              >
                Today
              </button>
            </div>

            <div className="tracker-cal-month-summary">
              <span className="tracker-cal-ms-lbl">Month Total:</span>
              <strong
                className={
                  displayedMonthStats.wins + displayedMonthStats.losses === 0
                    ? "tone-flat"
                    : displayedMonthStats.netU > 0.005
                      ? "tone-pos"
                      : displayedMonthStats.netU < -0.005
                        ? "tone-neg"
                        : "tone-flat"
                }
              >
                {displayedMonthStats.wins +
                  displayedMonthStats.losses +
                  displayedMonthStats.pushes >
                0
                  ? `${fmtSignedUnits(displayedMonthStats.netU)}${
                      account.unitSize
                        ? ` (${fmtSignedDollars(displayedMonthStats.netU * account.unitSize)})`
                        : ""
                    }`
                  : "0.00u"}
              </strong>
              <span className="tracker-cal-ms-rec">
                ({displayedMonthStats.wins}-{displayedMonthStats.losses}
                {displayedMonthStats.pushes > 0 ? `-${displayedMonthStats.pushes}` : ""})
              </span>
            </div>
          </div>

          <div className="tracker-cal-scroll">
            <div className="tracker-cal-grid">
              {WEEKDAYS.map((wd) => (
                <div key={wd} className="tracker-cal-dow">
                  {wd}
                </div>
              ))}
              <div className="tracker-cal-dow tracker-cal-dow-week">Week</div>

              {calendarWeeks.map((week) => {
                const wkGraded =
                  week.weekStats.wins +
                    week.weekStats.losses +
                    week.weekStats.pushes >
                  0;
                const wkTone = !wkGraded
                  ? "cal-empty"
                  : week.weekStats.netU > 0.005
                    ? "cal-win"
                    : week.weekStats.netU < -0.005
                      ? "cal-loss"
                      : "cal-even";

                return (
                  <React.Fragment key={week.weekIdx}>
                    {week.days.map((cell) => {
                      const s = cell.stats;
                      const hasPlays = Boolean(s && s.total > 0);
                      const hasGraded = Boolean(
                        s && s.wins + s.losses + s.pushes > 0
                      );
                      const cellTone = !hasPlays
                        ? "cal-empty"
                        : !hasGraded
                          ? "cal-pending"
                          : s!.netU > 0.005
                            ? "cal-win"
                            : s!.netU < -0.005
                              ? "cal-loss"
                              : "cal-even";
                      const isToday = cell.iso === todayIso;
                      const isSelected = selectedDate === cell.iso;

                      return (
                        <button
                          key={cell.iso}
                          type="button"
                          className={`tracker-cal-cell ${cellTone} ${
                            cell.inMonth ? "" : "out-month"
                          } ${isToday ? "is-today" : ""} ${
                            isSelected ? "is-selected" : ""
                          }`}
                          onClick={() => {
                            if (!cell.inMonth) {
                              const parsed = parseIsoDate(cell.iso);
                              if (parsed) {
                                setViewCursor({
                                  year: parsed.year,
                                  month: parsed.month,
                                });
                              }
                            }
                            setSelectedDate((prev) =>
                              prev === cell.iso ? null : cell.iso
                            );
                          }}
                        >
                          <div className="tracker-cal-day-top">
                            <span className="tracker-cal-day-num">{cell.dayNum}</span>
                            {isToday && <span className="tracker-today-dot">Today</span>}
                          </div>

                          {hasPlays && s && (
                            <div className="tracker-cal-day-body">
                              {hasGraded ? (
                                <>
                                  <div className="tracker-cal-net-main">
                                    {renderPrimaryNet(s.netU, true, true)}
                                  </div>
                                  {renderSecondaryNet(s.netU, true) && (
                                    <div className="tracker-cal-net-sub">
                                      {renderSecondaryNet(s.netU, true)}
                                    </div>
                                  )}
                                  <div className="tracker-cal-rec">
                                    {s.wins}W-{s.losses}L
                                    {s.pending > 0 ? ` · ${s.pending}P` : ""}
                                  </div>
                                </>
                              ) : (
                                <div className="tracker-cal-pending-lbl">
                                  {s.pending} pending
                                </div>
                              )}
                            </div>
                          )}
                        </button>
                      );
                    })}

                    {/* Weekly Total Column Cell */}
                    <div className={`tracker-cal-week-cell ${wkTone}`}>
                      <span className="tracker-wk-lbl">Wk {week.weekIdx + 1}</span>
                      {wkGraded ? (
                        <>
                          <strong className="tracker-wk-main">
                            {renderPrimaryNet(week.weekStats.netU, true, true)}
                          </strong>
                          {renderSecondaryNet(week.weekStats.netU, true) && (
                            <span className="tracker-wk-sub">
                              {renderSecondaryNet(week.weekStats.netU, true)}
                            </span>
                          )}
                          <span className="tracker-wk-rec">
                            {week.weekStats.wins}-{week.weekStats.losses}
                          </span>
                        </>
                      ) : week.weekStats.pending > 0 ? (
                        <span className="tracker-wk-rec">
                          {week.weekStats.pending} pend
                        </span>
                      ) : (
                        <span className="tracker-wk-rec">—</span>
                      )}
                    </div>
                  </React.Fragment>
                );
              })}
            </div>
          </div>
        </section>

        {/* Yearly 12-Month Breakdown Strip */}
        <section className="panel tracker-year-panel" aria-label="Yearly breakdown">
          <div className="tracker-year-head">
            <div className="tracker-cal-nav">
              <button
                type="button"
                className="btn-secondary tracker-cal-nav-btn"
                onClick={() => setViewCursor({ year: viewYear - 1, month: viewMonth })}
                aria-label="Previous year"
              >
                ‹
              </button>
              <h3 className="tracker-cal-title">{viewYear} Monthly Summary</h3>
              <button
                type="button"
                className="btn-secondary tracker-cal-nav-btn"
                onClick={() => setViewCursor({ year: viewYear + 1, month: viewMonth })}
                aria-label="Next year"
              >
                ›
              </button>
            </div>

            <div className="tracker-cal-month-summary">
              <span className="tracker-cal-ms-lbl">{viewYear} Total:</span>
              <strong
                className={
                  yearlyMonths.yearTotal.wins + yearlyMonths.yearTotal.losses === 0
                    ? "tone-flat"
                    : yearlyMonths.yearTotal.netU > 0.005
                      ? "tone-pos"
                      : yearlyMonths.yearTotal.netU < -0.005
                        ? "tone-neg"
                        : "tone-flat"
                }
              >
                {yearlyMonths.yearTotal.wins +
                  yearlyMonths.yearTotal.losses +
                  yearlyMonths.yearTotal.pushes >
                0
                  ? `${fmtSignedUnits(yearlyMonths.yearTotal.netU)}${
                      account.unitSize
                        ? ` (${fmtSignedDollars(
                            yearlyMonths.yearTotal.netU * account.unitSize
                          )})`
                        : ""
                    }`
                  : "0.00u"}
              </strong>
              <span className="tracker-cal-ms-rec">
                ({yearlyMonths.yearTotal.wins}-{yearlyMonths.yearTotal.losses})
              </span>
            </div>
          </div>

          <div className="tracker-year-grid">
            {yearlyMonths.months.map((m) => {
              const hasGraded = m.stats.wins + m.stats.losses + m.stats.pushes > 0;
              const tone = !hasGraded
                ? m.stats.pending > 0
                  ? "cal-pending"
                  : "cal-empty"
                : m.stats.netU > 0.005
                  ? "cal-win"
                  : m.stats.netU < -0.005
                    ? "cal-loss"
                    : "cal-even";
              const isCurrentView = m.monthIdx === viewMonth;

              return (
                <button
                  key={m.label}
                  type="button"
                  className={`tracker-year-tile ${tone} ${
                    isCurrentView ? "is-active-month" : ""
                  }`}
                  onClick={() => {
                    setViewCursor({ year: viewYear, month: m.monthIdx });
                    setSelectedDate(null);
                  }}
                >
                  <span className="tracker-yt-month">{m.label}</span>
                  <strong className="tracker-yt-val">
                    {hasGraded
                      ? renderPrimaryNet(m.stats.netU, true, true)
                      : m.stats.pending > 0
                        ? `${m.stats.pending}P`
                        : "—"}
                  </strong>
                  {hasGraded && renderSecondaryNet(m.stats.netU, true) && (
                    <span className="tracker-yt-sub">
                      {renderSecondaryNet(m.stats.netU, true)}
                    </span>
                  )}
                  {hasGraded && (
                    <span className="tracker-yt-rec">
                      {m.stats.wins}-{m.stats.losses}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </section>

        {/* Full Bet History List */}
        <section className="panel tracker-history-panel" aria-label="Bet history list">
          <div className="tracker-history-head">
            <div>
              <h3 className="tracker-cal-title">
                Play History ({filteredPlays.length})
              </h3>
              <div className="tracker-history-sub">
                Showing: <strong>{activeFilterLabel}</strong>
                {filteredSummary.wins + filteredSummary.losses > 0 && (
                  <>
                    {" "}
                    · {filteredSummary.wins}-{filteredSummary.losses}
                    {filteredSummary.pushes > 0 ? `-${filteredSummary.pushes}` : ""} ·{" "}
                    <span
                      className={
                        filteredSummary.netU > 0.005
                          ? "tone-pos"
                          : filteredSummary.netU < -0.005
                            ? "tone-neg"
                            : ""
                      }
                    >
                      {fmtSignedUnits(filteredSummary.netU)}
                      {account.unitSize
                        ? ` (${fmtSignedDollars(
                            filteredSummary.netU * account.unitSize
                          )})`
                        : ""}
                    </span>
                  </>
                )}
              </div>
            </div>

            <div className="tracker-history-filters">
              {(selectedDate || activePeriod !== "all") && (
                <button
                  type="button"
                  className="tracker-clear-chip"
                  onClick={() => {
                    setSelectedDate(null);
                    setActivePeriod("all");
                  }}
                >
                  {activeFilterLabel} ×
                </button>
              )}

              <input
                type="text"
                className="search-input tracker-search-input"
                placeholder="Search team, player, market..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />

              <select
                className="pp-select"
                value={sportFilter}
                onChange={(e) => setSportFilter(e.target.value)}
                aria-label="Filter by sport"
              >
                <option value="ALL">All Sports</option>
                <option value="NHL">NHL</option>
                <option value="CBB">CBB</option>
                <option value="SOCCER">Soccer</option>
                <option value="NBA">NBA</option>
                <option value="TENNIS">Tennis</option>
                <option value="MULTI">Multi-Sport Parlay</option>
              </select>

              <select
                className="pp-select"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                aria-label="Filter by outcome"
              >
                <option value="ALL">All Outcomes</option>
                <option value="WIN">Win</option>
                <option value="LOSS">Loss</option>
                <option value="PUSH">Push</option>
                <option value="PENDING">Pending</option>
              </select>
            </div>
          </div>

          {filteredPlays.length === 0 ? (
            <div className="tracker-empty-state">
              <div className="tracker-empty-title">No plays match this filter yet</div>
              <p>
                Add moneylines, spreads, totals, player props, or parlays from NHL or Soccer
                using the <strong>+</strong> buttons and they will automatically appear and
                grade right here.
              </p>
              <Link href="/" className="btn-primary">
                ← Browse Today&apos;s Games
              </Link>
            </div>
          ) : (
            <div className="tracker-history-list">
              {filteredPlays.map((play) => {
                const netU = getPlayNetUnits(play);
                const netDollars =
                  netU !== null && account.unitSize ? netU * account.unitSize : null;
                const sportBadge = play.sport || "NHL";
                const isParlay = play.market === "Parlay" && (play.legs?.length ?? 0) > 0;

                return (
                  <div
                    key={play.id}
                    className={`tracker-play-row status-${play.status.toLowerCase()} ${
                      isParlay ? "is-parlay-row" : ""
                    }`}
                  >
                    <div className="tracker-play-status-col">
                      <button
                        type="button"
                        className={`status-cycle-btn status-${play.status.toLowerCase()}`}
                        onClick={() => account.handleCyclePlayStatus(play.id)}
                        title="Click to manually cycle outcome (Pending / Win / Loss / Push)"
                      >
                        {play.status}
                      </button>
                      {play.autoGraded && (
                        <span className="auto-graded-chip" title="Auto-graded from box score">
                          Auto
                        </span>
                      )}
                    </div>

                    <div className="tracker-play-main-col">
                      <div className="tracker-play-meta">
                        <span className="tracker-play-date">
                          {formatReadableDate(normalizePlayDate(play))}
                        </span>
                        <span
                          className={`sport-tag sport-${sportBadge.toLowerCase()}`}
                        >
                          {sportBadge}
                        </span>
                        <span className="tpl-mkt">{play.market}</span>
                        <span className="tracker-play-matchup">{play.matchup}</span>
                      </div>

                      <div className="tracker-play-side">
                        <strong>{play.sideLabel}</strong>
                        <span className="tracker-play-odds">{fmtOdds(play.odds)}</span>
                        {play.modelProb !== null && play.modelProb !== undefined && (
                          <span className="tracker-play-prob">
                            Model {play.modelProb.toFixed(1)}%
                          </span>
                        )}
                      </div>

                      {play.actualSummary && (
                        <div className="auto-grade-summary">{play.actualSummary}</div>
                      )}

                      {isParlay && play.legs && (
                        <ul className="parlay-legs-sublist">
                          {play.legs.map((leg) => (
                            <li key={leg.id} className="parlay-sub-leg">
                              <span>
                                <strong>{leg.sideLabel}</strong> ({leg.matchup} ·{" "}
                                {fmtOdds(leg.odds)})
                              </span>
                              {leg.status && leg.status !== "PENDING" && (
                                <span
                                  className={`leg-grade-dot leg-${leg.status.toLowerCase()}`}
                                >
                                  {leg.status}
                                </span>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="tracker-play-numbers-col">
                      <div className="tracker-play-risk">
                        <span className="tracker-num-lbl">Risk</span>
                        <div className="tracked-unit-edit">
                          <input
                            type="number"
                            min={0.1}
                            step={0.5}
                            value={play.units}
                            aria-label="Units risked"
                            onChange={(e) => {
                              const v = Number(e.target.value);
                              if (Number.isFinite(v) && v > 0) {
                                account.handleUpdatePlayUnits(play.id, v);
                              }
                            }}
                          />
                          <span>u</span>
                        </div>
                        {account.unitSize && (
                          <span className="tracker-risk-dollars">
                            ${(play.units * account.unitSize).toFixed(0)}
                          </span>
                        )}
                      </div>

                      <div className="tracker-play-pnl">
                        <span className="tracker-num-lbl">Result</span>
                        {netU !== null ? (
                          <>
                            <strong
                              className={
                                netU > 0.005
                                  ? "tone-pos"
                                  : netU < -0.005
                                    ? "tone-neg"
                                    : "tone-flat"
                              }
                            >
                              {netDollars !== null
                                ? fmtSignedDollars(netDollars)
                                : fmtSignedUnits(netU)}
                            </strong>
                            {netDollars !== null && (
                              <span
                                className={`tracker-pnl-sub ${
                                  netU > 0.005
                                    ? "tone-pos"
                                    : netU < -0.005
                                      ? "tone-neg"
                                      : "tone-flat"
                                }`}
                              >
                                {fmtSignedUnits(netU)}
                              </span>
                            )}
                          </>
                        ) : (
                          <span className="tracker-pnl-pending">
                            To win {fmtSignedUnits(calcWinProfitUnits(play.units, play.odds))}
                            {account.unitSize
                              ? ` (${fmtSignedDollars(
                                  calcWinProfitUnits(play.units, play.odds) *
                                    account.unitSize
                                )})`
                              : ""}
                          </span>
                        )}
                      </div>

                      <button
                        type="button"
                        className="tracked-remove-btn"
                        title="Remove play"
                        onClick={() => account.handleRemovePlay(play.id)}
                      >
                        ×
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </main>

      {/* Sign In / Create Account Modal */}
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
