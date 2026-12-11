"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { User } from "@supabase/supabase-js";
import type { BackyardTheme, SyncStatus } from "@/lib/useBackyardAccount";

export function ProfileHeaderControls({
  theme,
  onSetTheme,
  user,
  displayName,
  unitInputStr,
  onUnitInputChange,
  playsCount,
  syncStatus,
  onOpenAuthModal,
  onSignOut,
  onUpdateDisplayName,
  isTrackerPage = false,
}: {
  theme: BackyardTheme;
  onSetTheme: (next: BackyardTheme) => void;
  user: User | null;
  displayName: string;
  unitInputStr: string;
  onUnitInputChange: (raw: string) => void;
  playsCount: number;
  syncStatus: SyncStatus;
  onOpenAuthModal: () => void;
  onSignOut: () => Promise<void>;
  onUpdateDisplayName?: (nextName: string) => Promise<void>;
  isTrackerPage?: boolean;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState(displayName);
  const [savingName, setSavingName] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
        setEditingName(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false);
        setEditingName(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [menuOpen]);

  const greetingName = displayName.trim().split(/\s+/)[0] || displayName || "Member";

  const handleSaveNameInline = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onUpdateDisplayName) return;
    setSavingName(true);
    try {
      await onUpdateDisplayName(nameDraft.trim());
      setEditingName(false);
    } finally {
      setSavingName(false);
    }
  };

  return (
    <div className="by-top-utility-row" ref={containerRef}>
      {/* Light / Dark Mode Segmented Buttons */}
      <div
        className="by-theme-seg"
        role="group"
        aria-label="Color theme"
      >
        <button
          id="btn-theme-light"
          type="button"
          className={`by-theme-seg-btn ${theme === "light" ? "active" : ""}`}
          onClick={() => onSetTheme("light")}
          aria-pressed={theme === "light"}
          title="Light Mode"
        >
          ☀️ Light
        </button>
        <button
          id="btn-theme-dark"
          type="button"
          className={`by-theme-seg-btn ${theme === "dark" ? "active" : ""}`}
          onClick={() => onSetTheme("dark")}
          aria-pressed={theme === "dark"}
          title="Dark Mode"
        >
          🌙 Dark
        </button>
      </div>

      {/* Top-Right Profile / Hi, {Name} Button + Small Rectangle Dropdown */}
      <div className="by-profile-wrap">
        <button
          id="btn-profile-menu"
          type="button"
          className={`by-profile-btn ${user ? "signed-in" : ""} ${menuOpen ? "open" : ""}`}
          onClick={() => {
            setMenuOpen((v) => !v);
            setEditingName(false);
          }}
          aria-expanded={menuOpen}
          aria-haspopup="dialog"
        >
          {user ? (
            <>
              <span className="nav-live-dot" />
              <span>Hi, {greetingName}</span>
            </>
          ) : (
            <>
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                <circle cx="12" cy="7" r="4" />
              </svg>
              <span>Profile</span>
            </>
          )}
          <span className="by-profile-caret" aria-hidden="true">
            {menuOpen ? "▴" : "▾"}
          </span>
        </button>

        {menuOpen && (
          <div
            id="profile-dropdown-box"
            className="by-profile-popover"
            role="dialog"
            aria-label="Profile menu"
          >
            {/* Account Header Strip */}
            {user ? (
              <div className="by-pop-user-head">
                <div className="by-pop-user-row">
                  <div className="by-pop-user-info">
                    <div className="by-pop-greeting">Hi, {displayName}</div>
                    <div className="by-pop-email">{user.email}</div>
                  </div>
                  <span className={`sync-pill sync-${syncStatus}`}>
                    {syncStatus === "syncing"
                      ? "Syncing"
                      : syncStatus === "error"
                        ? "Local"
                        : "Synced"}
                  </span>
                </div>

                {onUpdateDisplayName && !editingName && (
                  <button
                    type="button"
                    className="by-pop-edit-name-link"
                    onClick={() => {
                      setNameDraft(displayName);
                      setEditingName(true);
                    }}
                  >
                    Edit display name
                  </button>
                )}

                {editingName && (
                  <form className="by-pop-name-form" onSubmit={handleSaveNameInline}>
                    <input
                      type="text"
                      value={nameDraft}
                      onChange={(e) => setNameDraft(e.target.value)}
                      placeholder="Your name"
                      maxLength={32}
                      autoFocus
                    />
                    <button type="submit" disabled={savingName}>
                      {savingName ? "…" : "Save"}
                    </button>
                  </form>
                )}
              </div>
            ) : (
              <div className="by-pop-guest-head">
                <div className="by-pop-guest-note">
                  Sign in to remember your unit size &amp; sync plays across devices.
                </div>
                <button
                  id="btn-popover-signin"
                  type="button"
                  className="by-pop-signin-btn"
                  onClick={() => {
                    setMenuOpen(false);
                    onOpenAuthModal();
                  }}
                >
                  Sign In / Create Account
                </button>
              </div>
            )}

            <div className="by-pop-divider" />

            {/* Unit Size Entry Box */}
            <div className="by-pop-unit-section">
              <label htmlFor="unit-size-input" className="by-pop-unit-label">
                <span>Unit Size</span>
                {user && <span className="by-pop-unit-saved">Auto-saved</span>}
              </label>
              <div className="by-pop-unit-input-wrap">
                <span className="by-pop-unit-dollar">$</span>
                <input
                  id="unit-size-input"
                  type="text"
                  inputMode="decimal"
                  className="by-pop-unit-input"
                  placeholder="Enter unit..."
                  value={unitInputStr}
                  onChange={(e) => onUnitInputChange(e.target.value)}
                />
              </div>
            </div>

            <div className="by-pop-divider" />

            {/* Tracker Page Button */}
            <div className="by-pop-actions">
              <Link
                id="btn-open-tracker"
                href="/tracker"
                className={`by-pop-tracker-btn ${isTrackerPage ? "active" : ""}`}
                onClick={() => setMenuOpen(false)}
              >
                <span className="by-pop-btn-left">
                  <svg
                    width="15"
                    height="15"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.1"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
                    <line x1="16" y1="2" x2="16" y2="6" />
                    <line x1="8" y1="2" x2="8" y2="6" />
                    <line x1="3" y1="10" x2="21" y2="10" />
                  </svg>
                  <span>Tracker</span>
                </span>
                <span className="by-pop-count-chip">
                  {playsCount} {playsCount === 1 ? "play" : "plays"}
                </span>
              </Link>

              {/* Sign Out Button (when signed in) */}
              {user && (
                <button
                  id="btn-profile-signout"
                  type="button"
                  className="by-pop-signout-btn"
                  onClick={() => {
                    setMenuOpen(false);
                    void onSignOut();
                  }}
                >
                  Sign Out
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
