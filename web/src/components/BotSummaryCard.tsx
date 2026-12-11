"use client";

import React, { useState } from "react";
import type { GameBotSummary } from "@/lib/botSummary";

export function BotSummaryNeonButton({
  id,
  open,
  tone = "lean",
  alertCount = 0,
  onClick,
}: {
  id?: string;
  open: boolean;
  tone?: "strong" | "lean" | "caution";
  alertCount?: number;
  onClick: () => void;
}) {
  return (
    <button
      id={id}
      type="button"
      className={`bot-neon-btn tone-${tone} ${open ? "is-open" : ""}`}
      onClick={onClick}
      aria-expanded={open}
    >
      <span className="bot-neon-beam" aria-hidden="true" />
      <span className="bot-neon-inner">
        <span className="bot-neon-spark" aria-hidden="true">
          ✦
        </span>
        <span>{open ? "Hide Bot Summary" : "Bot Summary"}</span>
        {!open && alertCount > 0 && (
          <span className={`bot-neon-dot dot-${tone}`} aria-hidden="true" />
        )}
      </span>
    </button>
  );
}

export function BotSummaryCard({
  summary,
  defaultExpanded = false,
  compact = false,
}: {
  summary: GameBotSummary;
  defaultExpanded?: boolean;
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);

  return (
    <div
      className={`bot-summary-card bot-summary-reveal tone-${summary.verdictTone} ${
        compact ? "is-compact" : ""
      }`}
    >
      <div className="bot-sum-head">
        <div className="bot-sum-title-row">
          <span className="bot-sum-badge">🤖 Bot Summary</span>
          <span className="bot-sum-headline">{summary.headline}</span>
        </div>
        <button
          type="button"
          className="bot-sum-toggle"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          {expanded ? "Hide Notes ▴" : "Full Notes ▾"}
        </button>
      </div>

      {summary.alerts.length > 0 && (
        <div className="bot-sum-alerts">
          {summary.alerts.map((a) => (
            <span key={a.id} className={`bot-alert-pill alert-${a.tone}`}>
              <span aria-hidden="true">{a.icon}</span>
              <span>{a.label}</span>
            </span>
          ))}
        </div>
      )}

      <p className="bot-sum-para">{summary.paragraph}</p>

      <div className="bot-sum-foot">
        <span className={`bot-verdict-pill verdict-${summary.verdictTone}`}>
          {summary.verdictLabel}
        </span>
      </div>

      {expanded && summary.bullets.length > 0 && (
        <div className="bot-sum-bullets">
          {summary.bullets.map((b) => (
            <div key={b.category} className="bot-bullet-row">
              <span className="bot-bullet-cat">{b.category}</span>
              <span className="bot-bullet-txt">{b.text}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
