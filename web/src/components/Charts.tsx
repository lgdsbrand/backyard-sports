"use client";

import React from "react";
import type {
  CalibrationBin,
  CategoryAblationRow,
  ConfidenceTierRow,
  CumulativeUnitsPoint,
  SeasonBreakdownRow,
  SelectionCurvePoint,
} from "@/lib/types";

export function SeasonLogLossChart({ data }: { data: SeasonBreakdownRow[] }) {
  if (!data.length) return null;
  const W = 620;
  const H = 260;
  const pad = { top: 24, right: 24, bottom: 38, left: 54 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const allVals = data.flatMap((d) => [
    d.ensembleLogLoss,
    d.eloLogLoss,
    d.baselineLogLoss,
  ]);
  const minY = Math.floor((Math.min(...allVals) - 0.004) * 100) / 100;
  const maxY = Math.ceil((Math.max(...allVals) + 0.004) * 100) / 100;

  const xPos = (i: number) =>
    pad.left + (data.length === 1 ? plotW / 2 : (i / (data.length - 1)) * plotW);
  const yPos = (v: number) =>
    pad.top + ((maxY - v) / Math.max(maxY - minY, 0.001)) * plotH;

  const makePath = (getter: (d: SeasonBreakdownRow) => number) =>
    data
      .map((d, i) => `${i === 0 ? "M" : "L"}${xPos(i).toFixed(1)},${yPos(getter(d)).toFixed(1)}`)
      .join(" ");

  const yTicks = 4;
  const ticks = Array.from({ length: yTicks + 1 }, (_, i) => minY + ((maxY - minY) * i) / yTicks);

  const ytdIdx = data.findIndex((d) => d.isCurrentYTD);

  return (
    <div>
      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0f52ba" }} />
          NHLML Ensemble (lower is better)
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0284c7" }} />
          Elo Only
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#94a3b8" }} />
          Home-Ice Baseline
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg" role="img" aria-label="Season by season Log-Loss chart">
        {ytdIdx >= 0 && (
          <rect
            x={xPos(ytdIdx) - 32}
            y={pad.top}
            width={56}
            height={plotH}
            fill="#e8f0fe"
            opacity="0.55"
            rx="4"
          />
        )}
        {ticks.map((t, idx) => (
          <g key={idx}>
            <line
              x1={pad.left}
              x2={W - pad.right}
              y1={yPos(t)}
              y2={yPos(t)}
              stroke="#e2e8f0"
              strokeWidth="1"
            />
            <text
              x={pad.left - 8}
              y={yPos(t) + 4}
              textAnchor="end"
              fontSize="10.5"
              fill="#64748b"
              fontFamily="var(--font-mono)"
            >
              {t.toFixed(3)}
            </text>
          </g>
        ))}

        <path
          d={makePath((d) => d.baselineLogLoss)}
          fill="none"
          stroke="#94a3b8"
          strokeWidth="1.8"
          strokeDasharray="4 4"
        />
        <path
          d={makePath((d) => d.eloLogLoss)}
          fill="none"
          stroke="#0284c7"
          strokeWidth="2"
          opacity="0.75"
        />
        <path
          d={makePath((d) => d.ensembleLogLoss)}
          fill="none"
          stroke="#0f52ba"
          strokeWidth="2.8"
        />

        {data.map((d, i) => (
          <g key={d.season}>
            <circle cx={xPos(i)} cy={yPos(d.baselineLogLoss)} r="3" fill="#94a3b8" />
            <circle cx={xPos(i)} cy={yPos(d.eloLogLoss)} r="3.2" fill="#0284c7" />
            <circle
              cx={xPos(i)}
              cy={yPos(d.ensembleLogLoss)}
              r="4.5"
              fill="#0f52ba"
              stroke="#ffffff"
              strokeWidth="1.5"
            />
            <text
              x={xPos(i)}
              y={yPos(d.ensembleLogLoss) + 15}
              textAnchor="middle"
              fontSize="10"
              fontWeight="600"
              fill="#0b192c"
              fontFamily="var(--font-mono)"
            >
              {d.ensembleLogLoss.toFixed(3)}
            </text>
            <text
              x={xPos(i)}
              y={H - 14}
              textAnchor="middle"
              fontSize="10.5"
              fontWeight={d.isCurrentYTD ? "700" : "500"}
              fill={d.isCurrentYTD ? "#0f52ba" : "#475569"}
            >
              {d.season}
              {d.isCurrentYTD ? "*" : ""}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}

export function CalibrationChart({ bins }: { bins: CalibrationBin[] }) {
  if (!bins.length) return null;
  const W = 500;
  const H = 260;
  const pad = { top: 20, right: 24, bottom: 38, left: 48 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const minP = 20;
  const maxP = 85;
  const xPos = (v: number) => pad.left + ((v - minP) / (maxP - minP)) * plotW;
  const yPos = (v: number) => pad.top + ((maxP - v) / (maxP - minP)) * plotH;

  const ticks = [25, 40, 55, 70, 80];
  const pathD = bins
    .map((b, i) => `${i === 0 ? "M" : "L"}${xPos(b.predictedMean).toFixed(1)},${yPos(b.actualRate).toFixed(1)}`)
    .join(" ");

  return (
    <div>
      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0f52ba" }} />
          Observed Win%
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#94a3b8" }} />
          Perfect Calibration (y = x)
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg" role="img" aria-label="Probability calibration chart">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.left} x2={W - pad.right} y1={yPos(t)} y2={yPos(t)} stroke="#e2e8f0" strokeWidth="1" />
            <line x1={xPos(t)} x2={xPos(t)} y1={pad.top} y2={H - pad.bottom} stroke="#f1f5f9" strokeWidth="1" />
            <text x={pad.left - 8} y={yPos(t) + 3.5} textAnchor="end" fontSize="10" fill="#64748b" fontFamily="var(--font-mono)">
              {t}%
            </text>
            <text x={xPos(t)} y={H - 16} textAnchor="middle" fontSize="10" fill="#64748b" fontFamily="var(--font-mono)">
              {t}%
            </text>
          </g>
        ))}

        {/* Perfect calibration diagonal */}
        <line
          x1={xPos(25)}
          y1={yPos(25)}
          x2={xPos(80)}
          y2={yPos(80)}
          stroke="#94a3b8"
          strokeWidth="1.6"
          strokeDasharray="5 4"
        />

        <path d={pathD} fill="none" stroke="#0f52ba" strokeWidth="2.4" />
        {bins.map((b) => {
          const r = Math.max(3.8, Math.min(8.5, Math.sqrt(b.count) * 0.24));
          return (
            <g key={b.binLabel}>
              <circle
                cx={xPos(b.predictedMean)}
                cy={yPos(b.actualRate)}
                r={r}
                fill="#0f52ba"
                fillOpacity="0.88"
                stroke="#ffffff"
                strokeWidth="1.5"
              />
              <title>{`${b.binLabel}: Predicted ${b.predictedMean}%, Actual ${b.actualRate}% (n=${b.count})`}</title>
            </g>
          );
        })}
        <text x={pad.left + plotW / 2} y={H - 2} textAnchor="middle" fontSize="10.5" fill="#475569">
          Predicted Home Win Probability
        </text>
      </svg>
    </div>
  );
}

export function ConfidenceTiersChart({ tiers }: { tiers: ConfidenceTierRow[] }) {
  if (!tiers.length) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px", marginTop: "6px" }}>
      {tiers.map((t) => {
        const predW = Math.min(100, Math.max(0, t.avgPredicted));
        const actW = Math.min(100, Math.max(0, t.actualWinRate));
        return (
          <div key={t.tier}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: "12.5px",
                marginBottom: "4px",
              }}
            >
              <span style={{ fontWeight: 600, color: "#0b192c" }}>{t.tier}</span>
              <span className="mono" style={{ color: "#475569", fontSize: "12px" }}>
                Actual <strong style={{ color: "#0d8a55" }}>{t.actualWinRate.toFixed(1)}%</strong> · Pred{" "}
                {t.avgPredicted.toFixed(1)}% · n={t.games.toLocaleString()}
              </span>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
              <div style={{ height: "8px", background: "#eef2f7", borderRadius: "4px", overflow: "hidden" }}>
                <div
                  style={{
                    width: `${actW}%`,
                    height: "100%",
                    background: "#0f52ba",
                    borderRadius: "4px",
                  }}
                />
              </div>
              <div style={{ height: "4px", background: "#eef2f7", borderRadius: "4px", overflow: "hidden" }}>
                <div
                  style={{
                    width: `${predW}%`,
                    height: "100%",
                    background: "#94a3b8",
                    borderRadius: "4px",
                  }}
                />
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function CategoryAblationChart({ rows }: { rows: CategoryAblationRow[] }) {
  if (!rows.length) return null;
  const maxVal = Math.max(
    10,
    ...rows.flatMap((r) => [Math.abs(r.standaloneGain5yr), Math.abs(r.standaloneGain2026)])
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      <div className="chart-legend" style={{ marginBottom: 2 }}>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0f52ba" }} />
          5-Yr Standalone Gain (milli-nats)
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0284c7" }} />
          2026–27 YTD Standalone Gain
        </span>
      </div>
      {rows.map((r) => {
        const isGoalie = r.category.includes("Starting Goalie");
        const w5 = Math.max(2, (Math.max(0, r.standaloneGain5yr) / maxVal) * 100);
        const w26 = Math.max(2, (Math.max(0, r.standaloneGain2026) / maxVal) * 100);
        return (
          <div
            key={r.category}
            style={{
              padding: isGoalie ? "10px 12px" : "4px 2px",
              borderRadius: "8px",
              background: isGoalie ? "#f0f7ff" : "transparent",
              border: isGoalie ? "1px solid #bfdbfe" : "none",
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "8px",
                marginBottom: "5px",
                fontSize: "12.5px",
              }}
            >
              <span style={{ fontWeight: isGoalie ? 700 : 600, color: isGoalie ? "#0f52ba" : "#0b192c" }}>
                {r.category}{" "}
                <span style={{ fontWeight: 400, color: "#64748b", fontSize: "11px" }}>
                  ({r.featureCount} stats)
                </span>
              </span>
              <span className="mono" style={{ fontSize: "11.5px", color: "#475569" }}>
                5yr: <strong>{r.standaloneGain5yr >= 0 ? "+" : ""}{r.standaloneGain5yr.toFixed(2)}</strong> · 26–27:{" "}
                <strong>{r.standaloneGain2026 >= 0 ? "+" : ""}{r.standaloneGain2026.toFixed(2)}</strong> · Unique:{" "}
                <span style={{ color: r.uniqueGain2026 > 0 ? "#0d8a55" : "#64748b", fontWeight: 600 }}>
                  {r.uniqueGain2026 >= 0 ? "+" : ""}{r.uniqueGain2026.toFixed(2)}
                </span>
              </span>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
              <div style={{ height: "7px", background: "#e2e8f0", borderRadius: "4px", overflow: "hidden" }}>
                <div
                  style={{
                    width: `${w5}%`,
                    height: "100%",
                    background: isGoalie ? "#0f52ba" : "#334155",
                    borderRadius: "4px",
                  }}
                />
              </div>
              <div style={{ height: "5px", background: "#e2e8f0", borderRadius: "4px", overflow: "hidden" }}>
                <div
                  style={{
                    width: `${w26}%`,
                    height: "100%",
                    background: isGoalie ? "#0284c7" : "#38bdf8",
                    borderRadius: "4px",
                  }}
                />
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function SelectionCurveChart({ curve }: { curve: SelectionCurvePoint[] }) {
  if (curve.length < 2) return null;
  const W = 580;
  const H = 250;
  const pad = { top: 20, right: 20, bottom: 38, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vals = curve.map((c) => c.logLoss5yr);
  const minY = Math.min(...vals) - 0.002;
  const maxY = Math.max(...vals) + 0.002;
  const maxStep = curve[curve.length - 1].step;

  const xPos = (s: number) => pad.left + (s / Math.max(maxStep, 1)) * plotW;
  const yPos = (v: number) => pad.top + ((maxY - v) / Math.max(maxY - minY, 0.001)) * plotH;

  const pathD = curve
    .map((c, i) => `${i === 0 ? "M" : "L"}${xPos(c.step).toFixed(1)},${yPos(c.logLoss5yr).toFixed(1)}`)
    .join(" ");

  const yTicks = 4;
  const ticks = Array.from({ length: yTicks + 1 }, (_, i) => minY + ((maxY - minY) * i) / yTicks);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg" role="img" aria-label="Forward feature selection curve">
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={pad.left} x2={W - pad.right} y1={yPos(t)} y2={yPos(t)} stroke="#e2e8f0" strokeWidth="1" />
          <text x={pad.left - 8} y={yPos(t) + 3.5} textAnchor="end" fontSize="10" fill="#64748b" fontFamily="var(--font-mono)">
            {t.toFixed(4)}
          </text>
        </g>
      ))}
      <path d={pathD} fill="none" stroke="#0f52ba" strokeWidth="2.5" />
      {curve.map((pt) => {
        const isGoalie = pt.category.includes("Goalie");
        return (
          <g key={pt.step}>
            <circle
              cx={xPos(pt.step)}
              cy={yPos(pt.logLoss5yr)}
              r={isGoalie ? 5.5 : 3.8}
              fill={isGoalie ? "#0d8a55" : "#0f52ba"}
              stroke="#ffffff"
              strokeWidth="1.5"
            />
            <title>{`Step ${pt.step}: ${pt.label} (${pt.category}) -> 5yr LL ${pt.logLoss5yr.toFixed(5)} (-${pt.deltaMilliNats} mn)`}</title>
            {pt.step % 2 === 0 && (
              <text x={xPos(pt.step)} y={H - 14} textAnchor="middle" fontSize="10" fill="#64748b" fontFamily="var(--font-mono)">
                {pt.step}
              </text>
            )}
          </g>
        );
      })}
      <text x={pad.left + plotW / 2} y={H - 1} textAnchor="middle" fontSize="10.5" fill="#475569">
        Selected Feature Count (Walk-Forward Forward Selection on 2021–2025)
      </text>
    </svg>
  );
}

export function CumulativeUnitsChart({ data }: { data: CumulativeUnitsPoint[] }) {
  if (data.length < 2) return null;
  const W = 680;
  const H = 250;
  const pad = { top: 20, right: 24, bottom: 34, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vals = data.flatMap((d) => [d.suggestedUnits, d.mlUnits, d.ouUnits, 0]);
  const minY = Math.floor(Math.min(...vals) - 2);
  const maxY = Math.ceil(Math.max(...vals) + 2);

  const xPos = (i: number) => pad.left + (i / Math.max(data.length - 1, 1)) * plotW;
  const yPos = (v: number) => pad.top + ((maxY - v) / Math.max(maxY - minY, 1)) * plotH;

  const makePath = (getter: (d: CumulativeUnitsPoint) => number) =>
    data
      .map((d, i) => `${i === 0 ? "M" : "L"}${xPos(i).toFixed(1)},${yPos(getter(d)).toFixed(1)}`)
      .join(" ");

  const yTicks = 4;
  const ticks = Array.from({ length: yTicks + 1 }, (_, i) => minY + ((maxY - minY) * i) / yTicks);
  const labelStep = Math.max(1, Math.floor(data.length / 6));

  return (
    <div>
      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0d8a55" }} />
          Suggested Plays (Units)
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#0f52ba" }} />
          All Moneyline (1u flat)
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: "#b45309" }} />
          All Over/Under (1u flat)
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg" role="img" aria-label="Cumulative net units profit curve">
        {ticks.map((t, i) => (
          <g key={i}>
            <line
              x1={pad.left}
              x2={W - pad.right}
              y1={yPos(t)}
              y2={yPos(t)}
              stroke="#e2e8f0"
              strokeWidth="1"
            />
            <text
              x={pad.left - 8}
              y={yPos(t) + 3.5}
              textAnchor="end"
              fontSize="10"
              fill="#64748b"
              fontFamily="var(--font-mono)"
            >
              {t >= 0 ? `+${t.toFixed(0)}u` : `${t.toFixed(0)}u`}
            </text>
          </g>
        ))}

        {/* Zero baseline */}
        <line
          x1={pad.left}
          x2={W - pad.right}
          y1={yPos(0)}
          y2={yPos(0)}
          stroke="#64748b"
          strokeWidth="1.2"
          strokeDasharray="4 4"
        />

        <path d={makePath((d) => d.ouUnits)} fill="none" stroke="#b45309" strokeWidth="1.8" opacity="0.8" />
        <path d={makePath((d) => d.mlUnits)} fill="none" stroke="#0f52ba" strokeWidth="2.1" opacity="0.85" />
        <path d={makePath((d) => d.suggestedUnits)} fill="none" stroke="#0d8a55" strokeWidth="2.8" />

        {data.map((d, i) => {
          const isLast = i === data.length - 1;
          const isStep = i === 0 || (i % labelStep === 0 && i < data.length - Math.ceil(labelStep * 0.65));
          if (!isLast && !isStep) return null;
          return (
            <text
              key={d.date}
              x={xPos(i)}
              y={H - 12}
              textAnchor="middle"
              fontSize="10"
              fill="#64748b"
              fontFamily="var(--font-mono)"
            >
              {d.date.slice(5)}
            </text>
          );
        })}
      </svg>
    </div>
  );
}

