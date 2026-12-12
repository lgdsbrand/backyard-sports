"use client";

import React, { useMemo, useState } from "react";
import type { User } from "@supabase/supabase-js";
import type { TrackedPlay } from "@/lib/canvasCards";
import { getSupabaseClient, isSupabaseConfigured } from "@/lib/supabase";

type AuthMode = "signin" | "signup" | "magic";

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function calcWinProfit(stake: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? stake * (o / 100) : stake * (100 / Math.abs(o));
}

export function AuthProfileModal({
  open,
  onClose,
  user,
  username,
  unitInputStr,
  unitSize,
  plays,
  syncStatus,
  onSaveProfile,
  onCyclePlayStatus,
  onRemovePlay,
  onSignOut,
}: {
  open: boolean;
  onClose: () => void;
  user: User | null;
  username: string;
  unitInputStr: string;
  unitSize: number | null;
  plays: TrackedPlay[];
  syncStatus: "idle" | "syncing" | "synced" | "error";
  onSaveProfile: (patch: { username: string; unitInput: string }) => Promise<void>;
  onCyclePlayStatus: (id: string) => void;
  onRemovePlay: (id: string) => void;
  onSignOut: () => Promise<void>;
}) {
  const [authMode, setAuthMode] = useState<AuthMode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [signupName, setSignupName] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Profile editor fields (when logged in)
  const [draftName, setDraftName] = useState(username);
  const [draftUnit, setDraftUnit] = useState(unitInputStr);
  const [profileTab, setProfileTab] = useState<"ledger" | "settings">("ledger");
  const [filterDate, setFilterDate] = useState<string>("ALL");
  const [filterSport, setFilterSport] = useState<string>("ALL");
  const [filterStatus, setFilterStatus] = useState<string>("ALL");

  // Sync local draft fields when modal opens or external props update
  const [lastSyncedKey, setLastSyncedKey] = useState("");
  const currentKey = `${open}-${username}-${unitInputStr}`;
  if (open && currentKey !== lastSyncedKey) {
    setLastSyncedKey(currentKey);
    setDraftName(username);
    setDraftUnit(unitInputStr);
  }

  // Daily breakdown & KPI calculations
  const ledgerStats = useMemo(() => {
    let wins = 0;
    let losses = 0;
    let pushes = 0;
    let pending = 0;
    let gradedRiskU = 0;
    let gradedNetU = 0;

    const byDate = new Map<
      string,
      { date: string; total: number; wins: number; losses: number; pushes: number; pending: number; riskU: number; netU: number }
    >();

    for (const p of plays) {
      const d = p.date || "Unknown";
      const bucket = byDate.get(d) || {
        date: d,
        total: 0,
        wins: 0,
        losses: 0,
        pushes: 0,
        pending: 0,
        riskU: 0,
        netU: 0,
      };
      bucket.total += 1;
      bucket.riskU += p.units;

      if (p.status === "WIN") {
        const profit = calcWinProfit(p.units, p.odds);
        wins += 1;
        gradedRiskU += p.units;
        gradedNetU += profit;
        bucket.wins += 1;
        bucket.netU += profit;
      } else if (p.status === "LOSS") {
        losses += 1;
        gradedRiskU += p.units;
        gradedNetU -= p.units;
        bucket.losses += 1;
        bucket.netU -= p.units;
      } else if (p.status === "PUSH") {
        pushes += 1;
        bucket.pushes += 1;
      } else {
        pending += 1;
        bucket.pending += 1;
      }

      byDate.set(d, bucket);
    }

    const days = Array.from(byDate.values()).sort((a, b) => b.date.localeCompare(a.date));
    const roiPct = gradedRiskU > 0 ? (gradedNetU / gradedRiskU) * 100 : 0;
    return { wins, losses, pushes, pending, gradedRiskU, gradedNetU, roiPct, days };
  }, [plays]);

  const filteredPlays = useMemo(() => {
    return plays.filter((p) => {
      if (filterDate !== "ALL" && p.date !== filterDate) return false;
      if (filterSport !== "ALL" && (p.sport || "NHL") !== filterSport) return false;
      if (filterStatus !== "ALL" && p.status !== filterStatus) return false;
      return true;
    });
  }, [plays, filterDate, filterSport, filterStatus]);

  if (!open) return null;

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    const sb = getSupabaseClient();
    if (!sb) {
      setMsg({
        kind: "err",
        text: "Supabase env vars are not set in this preview environment yet. Once deployed on Vercel with your Supabase URL & Publishable Key, sign-in works immediately.",
      });
      return;
    }

    setBusy(true);
    try {
      if (authMode === "signin") {
        const { error } = await sb.auth.signInWithPassword({
          email: email.trim(),
          password,
        });
        if (error) {
          setMsg({ kind: "err", text: error.message });
        } else {
          setMsg({ kind: "ok", text: "Signed in! Syncing your profile & plays..." });
          setTimeout(() => {
            setMsg(null);
            onClose();
          }, 700);
        }
      } else if (authMode === "signup") {
        const { error } = await sb.auth.signUp({
          email: email.trim(),
          password,
          options: {
            data: {
              username: signupName.trim() || email.trim().split("@")[0],
            },
          },
        });
        if (error) {
          setMsg({ kind: "err", text: error.message });
        } else {
          setMsg({
            kind: "ok",
            text: "Account created! Check your inbox if email confirmation is enabled, or you're now signed in.",
          });
        }
      } else {
        const { error } = await sb.auth.signInWithOtp({
          email: email.trim(),
          options: {
            emailRedirectTo:
              typeof window !== "undefined" ? window.location.origin : undefined,
          },
        });
        if (error) {
          setMsg({ kind: "err", text: error.message });
        } else {
          setMsg({
            kind: "ok",
            text: "Magic sign-in link sent! Check your email inbox to sign in with 1 click.",
          });
        }
      }
    } finally {
      setBusy(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setMsg(null);
    const sb = getSupabaseClient();
    if (!sb) {
      setMsg({
        kind: "err",
        text: "Supabase is not configured in this local environment.",
      });
      return;
    }
    setBusy(true);
    const { error } = await sb.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: typeof window !== "undefined" ? window.location.origin : undefined,
      },
    });
    if (error) {
      setMsg({ kind: "err", text: error.message });
      setBusy(false);
    }
  };

  const handleProfileSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await onSaveProfile({
        username: draftName.trim(),
        unitInput: draftUnit.replace(/[^0-9.]/g, ""),
      });
      setMsg({ kind: "ok", text: "Profile & Unit Size saved to your account!" });
    } catch {
      setMsg({ kind: "err", text: "Could not save profile right now." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={user ? "Backyard Sports Profile & Daily Ledger" : "Sign In to Backyard Sports"}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className={`modal-card ${user ? "modal-wide" : "auth-modal-narrow"}`}>
        {/* ==================== LOGGED-OUT SIGN IN / SIGN UP VIEW ==================== */}
        {!user ? (
          <>
            <div className="modal-head">
              <div>
                <h2 className="panel-title">Backyard Sports Account</h2>
                <p className="panel-sub">
                  Sign in to save your Unit Size, track daily plays across devices, and auto-grade your history
                </p>
              </div>
              <button type="button" className="modal-close-btn" onClick={onClose} aria-label="Close">
                ✕
              </button>
            </div>

            {!isSupabaseConfigured && (
              <div className="auth-env-notice">
                <strong>Local Preview Mode:</strong> Cloud sign-in activates automatically on your Vercel deployment where{" "}
                <code>NEXT_PUBLIC_SUPABASE_URL</code> and <code>NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY</code> are set.
              </div>
            )}

            <div className="auth-mode-tabs">
              <button
                type="button"
                className={authMode === "signin" ? "active" : ""}
                onClick={() => {
                  setAuthMode("signin");
                  setMsg(null);
                }}
              >
                Sign In
              </button>
              <button
                type="button"
                className={authMode === "signup" ? "active" : ""}
                onClick={() => {
                  setAuthMode("signup");
                  setMsg(null);
                }}
              >
                Create Account
              </button>
              <button
                type="button"
                className={authMode === "magic" ? "active" : ""}
                onClick={() => {
                  setAuthMode("magic");
                  setMsg(null);
                }}
              >
                Magic Link
              </button>
            </div>

            <form className="auth-form" onSubmit={handleAuthSubmit}>
              {authMode === "signup" && (
                <label className="auth-field">
                  <span>Display Name</span>
                  <input
                    type="text"
                    placeholder="e.g. CoachMike"
                    value={signupName}
                    onChange={(e) => setSignupName(e.target.value)}
                  />
                </label>
              )}

              <label className="auth-field">
                <span>Email Address</span>
                <input
                  type="email"
                  required
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>

              {authMode !== "magic" && (
                <label className="auth-field">
                  <span>Password</span>
                  <input
                    type="password"
                    required
                    minLength={6}
                    placeholder="Min 6 characters"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
              )}

              {msg && (
                <div className={`auth-feedback ${msg.kind}`}>
                  {msg.text}
                </div>
              )}

              <button
                type="submit"
                className="action-btn-primary"
                disabled={busy}
                style={{ width: "100%", padding: "10px" }}
              >
                {busy
                  ? "Working..."
                  : authMode === "signin"
                  ? "Sign In"
                  : authMode === "signup"
                  ? "Create Free Account"
                  : "Send 1-Click Magic Link"}
              </button>
            </form>

            <div className="auth-divider">
              <span>or</span>
            </div>

            <button
              type="button"
              className="action-btn-secondary"
              style={{ width: "100%", padding: "9px" }}
              disabled={busy}
              onClick={handleGoogleSignIn}
            >
              Continue with Google
            </button>

            <p className="auth-guest-footnote">
              Any plays or Unit Size you already added as a guest will automatically merge into your account when you sign in.
            </p>
          </>
        ) : (
          /* ==================== LOGGED-IN PROFILE & DAILY PLAY LEDGER ==================== */
          <>
            <div className="modal-head">
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  <h2 className="panel-title">
                    {username || user.email?.split("@")[0]}&apos;s Profile &amp; Play History
                  </h2>
                  <span className={`sync-pill sync-${syncStatus}`}>
                    {syncStatus === "syncing"
                      ? "Syncing..."
                      : syncStatus === "error"
                      ? "Offline Cache"
                      : "● Cloud Synced"}
                  </span>
                </div>
                <p className="panel-sub">
                  {user.email} · Unit Size &amp; daily plays sync automatically across all your devices
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <button
                  type="button"
                  className="action-btn-secondary"
                  onClick={async () => {
                    await onSignOut();
                    onClose();
                  }}
                >
                  Sign Out
                </button>
                <button type="button" className="modal-close-btn" onClick={onClose} aria-label="Close">
                  ✕
                </button>
              </div>
            </div>

            {/* Profile Sub-Tabs */}
            <div className="pp-modal-nav" style={{ padding: 0 }}>
              <button
                type="button"
                className={profileTab === "ledger" ? "active" : ""}
                onClick={() => setProfileTab("ledger")}
              >
                Daily Play History &amp; ROI ({plays.length})
              </button>
              <button
                type="button"
                className={profileTab === "settings" ? "active" : ""}
                onClick={() => setProfileTab("settings")}
              >
                Profile &amp; Default Unit Size
              </button>
            </div>

            {profileTab === "ledger" ? (
              <div className="profile-ledger-body">
                {/* All-Time Performance KPI Strip */}
                <div className="profile-kpi-grid">
                  <div className="plays-sum-item">
                    <span className="plays-sum-lbl">All-Time Record</span>
                    <strong className="mono">
                      {ledgerStats.wins}-{ledgerStats.losses}
                      {ledgerStats.pushes > 0 ? `-${ledgerStats.pushes}` : ""}
                    </strong>
                  </div>
                  <div className="plays-sum-item">
                    <span className="plays-sum-lbl">Net Units</span>
                    <strong
                      className="mono"
                      style={{ color: ledgerStats.gradedNetU >= 0 ? "#0d8a55" : "#b91c1c" }}
                    >
                      {ledgerStats.gradedNetU >= 0 ? "+" : ""}
                      {ledgerStats.gradedNetU.toFixed(2)}u
                      {unitSize !== null
                        ? ` (${ledgerStats.gradedNetU >= 0 ? "+" : "-"}$${Math.abs(
                            Math.round(ledgerStats.gradedNetU * unitSize)
                          ).toLocaleString()})`
                        : ""}
                    </strong>
                  </div>
                  <div className="plays-sum-item">
                    <span className="plays-sum-lbl">ROI</span>
                    <strong
                      className="mono"
                      style={{ color: ledgerStats.roiPct >= 0 ? "#0d8a55" : "#b91c1c" }}
                    >
                      {ledgerStats.roiPct >= 0 ? "+" : ""}
                      {ledgerStats.roiPct.toFixed(1)}%
                    </strong>
                  </div>
                  <div className="plays-sum-item">
                    <span className="plays-sum-lbl">Pending Plays</span>
                    <strong className="mono">{ledgerStats.pending}</strong>
                  </div>
                </div>

                {/* Daily Breakdown Table */}
                {ledgerStats.days.length > 0 && (
                  <div className="table-wrap profile-daily-table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th className="num">Plays</th>
                          <th className="num">W-L-P</th>
                          <th className="num">Risked</th>
                          <th className="num">Net Units</th>
                          {unitSize !== null && <th className="num">Net $</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {ledgerStats.days.map((d) => (
                          <tr
                            key={d.date}
                            style={{ cursor: "pointer" }}
                            className={filterDate === d.date ? "dvp-matrix-row selected" : ""}
                            onClick={() =>
                              setFilterDate((prev) => (prev === d.date ? "ALL" : d.date))
                            }
                          >
                            <td className="mono" style={{ fontWeight: 700 }}>{d.date}</td>
                            <td className="num mono">
                              {d.total} {d.pending > 0 ? `(${d.pending} live)` : ""}
                            </td>
                            <td className="num mono">
                              {d.wins}-{d.losses}{d.pushes > 0 ? `-${d.pushes}` : ""}
                            </td>
                            <td className="num mono">{d.riskU.toFixed(1)}u</td>
                            <td
                              className="num mono"
                              style={{
                                fontWeight: 700,
                                color: d.netU >= 0 ? "#0d8a55" : "#b91c1c",
                              }}
                            >
                              {d.netU >= 0 ? "+" : ""}{d.netU.toFixed(2)}u
                            </td>
                            {unitSize !== null && (
                              <td
                                className="num mono"
                                style={{
                                  fontWeight: 700,
                                  color: d.netU >= 0 ? "#0d8a55" : "#b91c1c",
                                }}
                              >
                                {d.netU >= 0 ? "+" : "-"}$
                                {Math.abs(Math.round(d.netU * unitSize)).toLocaleString()}
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* History Filter Row */}
                <div className="profile-filter-bar">
                  <select
                    className="pp-select"
                    value={filterDate}
                    onChange={(e) => setFilterDate(e.target.value)}
                  >
                    <option value="ALL">All Dates ({ledgerStats.days.length})</option>
                    {ledgerStats.days.map((d) => (
                      <option key={d.date} value={d.date}>
                        {d.date} ({d.total})
                      </option>
                    ))}
                  </select>
                  <select
                    className="pp-select"
                    value={filterSport}
                    onChange={(e) => setFilterSport(e.target.value)}
                  >
                    <option value="ALL">All Sports</option>
                    <option value="NHL">NHL</option>
                    <option value="CBB">CBB</option>
                    <option value="SOCCER">Soccer</option>
                    <option value="NBA">NBA</option>
                    <option value="TENNIS">Tennis</option>
                    <option value="MULTI">Cross-Sport Parlays</option>
                  </select>
                  <select
                    className="pp-select"
                    value={filterStatus}
                    onChange={(e) => setFilterStatus(e.target.value)}
                  >
                    <option value="ALL">All Statuses</option>
                    <option value="PENDING">Pending</option>
                    <option value="WIN">Wins</option>
                    <option value="LOSS">Losses</option>
                    <option value="PUSH">Pushes</option>
                  </select>
                </div>

                {/* Filtered Play History List */}
                <div className="plays-list-scroll" style={{ maxHeight: "260px" }}>
                  {filteredPlays.length === 0 ? (
                    <div style={{ textAlign: "center", padding: "24px", color: "var(--text-muted)", fontSize: "13px" }}>
                      No plays match these filters yet.
                    </div>
                  ) : (
                    filteredPlays.map((p) => (
                      <div key={p.id} className="tracked-play-row">
                        <div className="tracked-play-main">
                          <div className="tracked-play-top">
                            {p.sport && (
                              <span className={`sport-tag-pill sport-${p.sport.toLowerCase()}`}>
                                {p.sport}
                              </span>
                            )}
                            <span className="cat-badge">
                              {p.legs?.length ? `${p.legs.length}-LEG PARLAY` : p.market}
                            </span>
                            <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                              {p.date} · {p.matchup}
                            </span>
                            {p.actualSummary && (
                              <span className="mono auto-grade-summary">· {p.actualSummary}</span>
                            )}
                          </div>
                          <div className="tracked-play-title">
                            {p.sideLabel}{" "}
                            <span className="mono" style={{ color: "#0f52ba" }}>
                              ({fmtOdds(p.odds)})
                            </span>
                          </div>
                        </div>
                        <div className="tracked-play-controls">
                          <span className="mono" style={{ fontSize: "12px", fontWeight: 700 }}>
                            {p.units.toFixed(1)}u
                          </span>
                          <button
                            type="button"
                            className={`status-cycle-btn status-${p.status.toLowerCase()}`}
                            onClick={() => onCyclePlayStatus(p.id)}
                          >
                            {p.status}
                          </button>
                          <button
                            type="button"
                            className="remove-play-btn"
                            onClick={() => onRemovePlay(p.id)}
                            aria-label="Delete play"
                          >
                            ✕
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            ) : (
              <form className="auth-form" onSubmit={handleProfileSave} style={{ marginTop: "8px" }}>
                <label className="auth-field">
                  <span>Display Name</span>
                  <input
                    type="text"
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                    placeholder="Your display name"
                  />
                </label>

                <label className="auth-field">
                  <span>Saved Default Unit Size ($)</span>
                  <input
                    type="text"
                    inputMode="decimal"
                    value={draftUnit}
                    onChange={(e) => setDraftUnit(e.target.value.replace(/[^0-9.]/g, ""))}
                    placeholder="e.g. 50"
                  />
                  <small style={{ color: "var(--text-muted)", fontSize: "11.5px" }}>
                    Automatically pre-fills your Unit Size across every sport and device whenever you sign in.
                  </small>
                </label>

                {msg && <div className={`auth-feedback ${msg.kind}`}>{msg.text}</div>}

                <button type="submit" className="action-btn-primary" disabled={busy}>
                  {busy ? "Saving..." : "Save Profile Settings"}
                </button>
              </form>
            )}
          </>
        )}
      </div>
    </div>
  );
}
