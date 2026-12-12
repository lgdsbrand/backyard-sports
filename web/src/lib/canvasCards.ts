import type { PredictedGame } from "./types";

export type SportTag = "NHL" | "SOCCER" | "CBB" | "NBA" | "TENNIS";

export type SinglePlayMarket =
  | "Moneyline"
  | "Over/Under"
  | "Spread"
  | "BTTS 2+"
  | "Player Prop"
  | "1X2"
  | "BTTS"
  | "1H Moneyline"
  | "1H Spread"
  | "1H Total"
  | "Total Sets"
  | "Player Wins a Set"
  | "Both Win a Set"
  | "Set 1 Winner";

export interface ParlayLeg {
  id: string;
  sport?: SportTag;
  gameId: number | string;
  date: string;
  matchup: string;
  market: SinglePlayMarket;
  sideLabel: string;
  odds: number | null;
  modelProb: number | null;
  status?: "PENDING" | "WIN" | "LOSS" | "PUSH";
  actualSummary?: string;
}

export interface TrackedPlay {
  id: string;
  sport?: SportTag | "MULTI";
  gameId: number | string;
  date: string;
  matchup: string;
  market: SinglePlayMarket | "Parlay";
  sideLabel: string;
  odds: number | null;
  modelProb: number | null;
  units: number;
  status: "PENDING" | "WIN" | "LOSS" | "PUSH";
  addedAt: string;
  legs?: ParlayLeg[];
  actualSummary?: string;
  autoGraded?: boolean;
  manualOverride?: boolean;
}

export interface SnapshotCardOptions {
  showOdds: boolean;
  showSuggestedFooter: boolean;
  aspect: "post" | "story";
}

export function americanToDecimal(odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? 1 + o / 100 : 1 + 100 / Math.abs(o);
}

export function decimalToAmerican(dec: number): number {
  if (!Number.isFinite(dec) || dec <= 1.005) return -10000;
  if (dec >= 2.0) return Math.round((dec - 1) * 100);
  return -Math.round(100 / (dec - 1));
}

export function calcParlayOdds(legs: ParlayLeg[]): number | null {
  if (legs.length === 0) return null;
  const combinedDec = legs.reduce((acc, leg) => acc * americanToDecimal(leg.odds), 1);
  return decimalToAmerican(combinedDec);
}

export function calcParlayModelProb(legs: ParlayLeg[]): number | null {
  if (legs.length === 0) return null;
  if (legs.some((l) => l.modelProb === null || l.modelProb === undefined)) return null;
  const combined = legs.reduce((acc, leg) => acc * ((leg.modelProb ?? 50) / 100), 1);
  return Math.round(combined * 1000) / 10;
}

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "—";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function calcWinProfit(stake: number, odds: number | null | undefined): number {
  const o = odds && odds !== 0 ? odds : -110;
  return o > 0 ? stake * (o / 100) : stake * (100 / Math.abs(o));
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

export function renderDailySnapshotCanvas(
  games: PredictedGame[],
  dateLabel: string,
  options: SnapshotCardOptions
): HTMLCanvasElement {
  const dpr = 2;
  const W = 1080;
  const padX = 56;
  const innerW = W - padX * 2;

  const rowH = options.showOdds ? 92 : 76;
  const rowGap = 12;
  const headerH = 152;
  const footerH = 74;

  const topPicks = options.showSuggestedFooter
    ? [...games]
        .filter((g) => g.confidence >= 60 || (g.btts2 && g.btts2.prob >= 65))
        .sort((a, b) => b.confidence - a.confidence)
        .slice(0, 3)
    : [];
  const suggestedBlockH = topPicks.length > 0 ? 114 : 0;

  const contentH =
    headerH +
    Math.max(games.length, 1) * (rowH + rowGap) +
    suggestedBlockH +
    footerH +
    28;
  const H = options.aspect === "story" ? Math.max(1920, contentH + 80) : Math.max(640, contentH);

  const canvas = document.createElement("canvas");
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  if (!ctx) return canvas;
  ctx.scale(dpr, dpr);

  // Background deep rink navy gradient
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, "#091526");
  bg.addColorStop(0.55, "#0e1f38");
  bg.addColorStop(1, "#081221");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Subtle top accent line
  const topBar = ctx.createLinearGradient(0, 0, W, 0);
  topBar.addColorStop(0, "#38bdf8");
  topBar.addColorStop(0.5, "#0f52ba");
  topBar.addColorStop(1, "#10b981");
  ctx.fillStyle = topBar;
  ctx.fillRect(0, 0, W, 7);

  // Header Brand Pill
  drawRoundedRect(ctx, padX, 38, 92, 34, 8);
  ctx.fillStyle = "#173052";
  ctx.fill();
  ctx.strokeStyle = "rgba(125, 211, 252, 0.35)";
  ctx.lineWidth = 1.5;
  ctx.stroke();

  ctx.fillStyle = "#7dd3fc";
  ctx.font = "700 16px system-ui, -apple-system, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("NHLML", padX + 46, 61);

  // Right date pill
  const isCompletedDay = games.length > 0 && games.every((g) => g.isCompleted);
  const badgeText = isCompletedDay
    ? `${dateLabel.toUpperCase()} · FINAL RESULTS`
    : `${dateLabel.toUpperCase()} · ${games.length} GAMES`;
  ctx.font = "700 14px ui-monospace, SFMono-Regular, monospace";
  const badgeW = ctx.measureText(badgeText).width + 32;
  drawRoundedRect(ctx, W - padX - badgeW, 38, badgeW, 34, 8);
  ctx.fillStyle = isCompletedDay ? "rgba(16, 185, 129, 0.16)" : "rgba(56, 189, 248, 0.14)";
  ctx.fill();
  ctx.strokeStyle = isCompletedDay ? "rgba(52, 211, 153, 0.45)" : "rgba(56, 189, 248, 0.35)";
  ctx.lineWidth = 1.2;
  ctx.stroke();
  ctx.fillStyle = isCompletedDay ? "#6ee7b7" : "#bae6fd";
  ctx.textAlign = "center";
  ctx.fillText(badgeText, W - padX - badgeW / 2, 60);

  // Title & Subtitle
  ctx.textAlign = "left";
  ctx.fillStyle = "#ffffff";
  ctx.font = "800 36px system-ui, -apple-system, sans-serif";
  ctx.fillText(
    isCompletedDay ? "Daily NHL Model Recap" : "Daily NHL Win Probabilities",
    padX,
    114
  );

  ctx.fillStyle = "#94a3b8";
  ctx.font = "500 16px system-ui, -apple-system, sans-serif";
  ctx.fillText(
    "5-Year Walk-Forward Ensemble · Starting Goalie Adjusted · DraftKings Lines",
    padX,
    140
  );

  // Render Each Game Row
  let curY = headerH + 10;

  if (games.length === 0) {
    drawRoundedRect(ctx, padX, curY, innerW, 90, 12);
    ctx.fillStyle = "rgba(255, 255, 255, 0.05)";
    ctx.fill();
    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 18px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No games scheduled for this date.", W / 2, curY + 52);
    curY += 106;
  }

  for (const g of games) {
    const homeFav = g.homeWinProb >= 50;
    drawRoundedRect(ctx, padX, curY, innerW, rowH, 12);
    ctx.fillStyle = "rgba(255, 255, 255, 0.055)";
    ctx.fill();
    ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
    ctx.lineWidth = 1;
    ctx.stroke();

    const topRowY = curY + 34;

    // Away Team & Win%
    ctx.textAlign = "left";
    ctx.fillStyle = !homeFav ? "#ffffff" : "#cbd5e1";
    ctx.font = !homeFav
      ? "800 22px system-ui, -apple-system, sans-serif"
      : "600 20px system-ui, -apple-system, sans-serif";
    ctx.fillText(g.awayTeam, padX + 20, topRowY);

    ctx.fillStyle = !homeFav ? "#34d399" : "#94a3b8";
    ctx.font = "700 20px ui-monospace, SFMono-Regular, monospace";
    ctx.fillText(`${g.awayWinProb.toFixed(1)}%`, padX + 94, topRowY);

    // Center Split Probability Bar
    const barX = padX + 195;
    const barW = 335;
    const barY = curY + 19;
    const barH = 16;

    drawRoundedRect(ctx, barX, barY, barW, barH, 8);
    ctx.fillStyle = "rgba(255, 255, 255, 0.08)";
    ctx.fill();

    const awayFillW = Math.max(8, (g.awayWinProb / 100) * barW);
    drawRoundedRect(ctx, barX, barY, awayFillW, barH, 8);
    ctx.fillStyle = !homeFav ? "#ef4444" : "#475569";
    ctx.fill();

    const homeFillX = barX + awayFillW + 2;
    const homeFillW = Math.max(8, barW - awayFillW - 2);
    drawRoundedRect(ctx, homeFillX, barY, homeFillW, barH, 8);
    ctx.fillStyle = homeFav ? "#38bdf8" : "#475569";
    ctx.fill();

    // Home Win% & Team
    ctx.textAlign = "right";
    ctx.fillStyle = homeFav ? "#38bdf8" : "#94a3b8";
    ctx.font = "700 20px ui-monospace, SFMono-Regular, monospace";
    ctx.fillText(`${g.homeWinProb.toFixed(1)}%`, barX + barW + 96, topRowY);

    ctx.fillStyle = homeFav ? "#ffffff" : "#cbd5e1";
    ctx.font = homeFav
      ? "800 22px system-ui, -apple-system, sans-serif"
      : "600 20px system-ui, -apple-system, sans-serif";
    ctx.fillText(g.homeTeam, barX + barW + 170, topRowY);

    // Right Column: Pick / Result Pill
    const rightPillX = W - padX - 208;
    const rightPillW = 190;
    drawRoundedRect(ctx, rightPillX, curY + 13, rightPillW, 32, 7);

    if (g.isCompleted && g.outcome) {
      const hit = g.outcome.mlResult === "HIT";
      ctx.fillStyle = hit ? "rgba(16, 185, 129, 0.22)" : "rgba(239, 68, 68, 0.22)";
      ctx.fill();
      ctx.fillStyle = hit ? "#6ee7b7" : "#fca5a5";
      ctx.textAlign = "center";
      ctx.font = "700 14px ui-monospace, SFMono-Regular, monospace";
      ctx.fillText(
        `${g.outcome.awayGoals}-${g.outcome.homeGoals} · ML ${g.outcome.mlResult}`,
        rightPillX + rightPillW / 2,
        curY + 34
      );
    } else {
      ctx.fillStyle = "rgba(56, 189, 248, 0.16)";
      ctx.fill();
      ctx.fillStyle = "#e0f2fe";
      ctx.textAlign = "center";
      ctx.font = "700 14px ui-monospace, SFMono-Regular, monospace";
      ctx.fillText(
        `PICK: ${g.predictedWinner} (${g.confidence.toFixed(1)}%)`,
        rightPillX + rightPillW / 2,
        curY + 34
      );
    }

    // Second Sub-Row: Odds, Goalies, O/U, BTTS 2+
    if (options.showOdds) {
      const subY = curY + 70;
      ctx.textAlign = "left";
      ctx.fillStyle = "#94a3b8";
      ctx.font = "500 13.5px ui-monospace, SFMono-Regular, monospace";
      const mlTxt = g.vegas
        ? `DK ML: ${g.awayTeam} ${fmtOdds(g.vegas.awayML)} / ${g.homeTeam} ${fmtOdds(g.vegas.homeML)}`
        : `Fair: ${g.awayFairOdds} / ${g.homeFairOdds}`;
      const ouTxt = `O/U ${g.totals.line} (Proj ${g.totals.projectedTotal.toFixed(1)})`;
      const bttsTxt = `BTTS 2+: ${g.btts2.prob.toFixed(0)}%`;
      ctx.fillText(`${mlTxt}   •   ${ouTxt}   •   ${bttsTxt}`, padX + 20, subY);

      ctx.textAlign = "right";
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "500 13px system-ui, -apple-system, sans-serif";
      const gText = `${g.awayGoalie.name}${g.awayGoalie.isBackup ? " (BKP)" : ""} vs ${g.homeGoalie.name}${g.homeGoalie.isBackup ? " (BKP)" : ""}`;
      ctx.fillText(gText, W - padX - 18, subY);
    }

    curY += rowH + rowGap;
  }

  // Optional Top Model Signals Footer Box
  if (topPicks.length > 0) {
    curY += 8;
    drawRoundedRect(ctx, padX, curY, innerW, 92, 12);
    ctx.fillStyle = "rgba(16, 185, 129, 0.09)";
    ctx.fill();
    ctx.strokeStyle = "rgba(52, 211, 153, 0.3)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.fillStyle = "#6ee7b7";
    ctx.font = "700 13px ui-monospace, SFMono-Regular, monospace";
    ctx.fillText("TOP MODEL SIGNALS FOR THIS SLATE", padX + 20, curY + 28);

    const colW = (innerW - 40) / topPicks.length;
    topPicks.forEach((g, idx) => {
      const cx = padX + 20 + idx * colW;
      ctx.fillStyle = "#ffffff";
      ctx.font = "700 17px system-ui, -apple-system, sans-serif";
      ctx.fillText(`${g.predictedWinner} ML (${g.confidence.toFixed(1)}%)`, cx, curY + 56);
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "500 13px ui-monospace, SFMono-Regular, monospace";
      const bTag = g.btts2.prob >= 65 ? ` · BTTS 2+ ${g.btts2.prob.toFixed(0)}%` : "";
      ctx.fillText(
        `${g.awayTeam}@${g.homeTeam} · Grade ${g.confidenceGrade}${bTag}`,
        cx,
        curY + 76
      );
    });
    curY += 104;
  }

  // Footer
  ctx.textAlign = "left";
  ctx.fillStyle = "#64748b";
  ctx.font = "500 13.5px ui-monospace, SFMono-Regular, monospace";
  ctx.fillText("Generated by NHLML · lgdsbrand/NHLML", padX, H - 28);

  ctx.textAlign = "right";
  ctx.fillStyle = "#7dd3fc";
  ctx.font = "600 13.5px ui-monospace, SFMono-Regular, monospace";
  ctx.fillText("Walk-Forward Ensemble · Starting Goalie Adjusted", W - padX, H - 28);

  return canvas;
}

export function renderMyPlaysCanvas(
  plays: TrackedPlay[],
  unitSize: number | null,
  titleDate: string
): HTMLCanvasElement {
  const dpr = 2;
  const W = 1080;
  const padX = 56;
  const innerW = W - padX * 2;
  const baseRowH = 74;
  const legLineH = 22;
  const rowGap = 10;
  const headerH = 148;
  const footerH = 112;

  const getRowH = (p: TrackedPlay) =>
    p.legs && p.legs.length > 0 ? baseRowH + p.legs.length * legLineH + 10 : baseRowH;

  const totalRowsH =
    plays.length > 0
      ? plays.reduce((sum, p) => sum + getRowH(p) + rowGap, 0)
      : baseRowH + rowGap;
  const H = Math.max(540, headerH + totalRowsH + footerH + 30);

  const canvas = document.createElement("canvas");
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  if (!ctx) return canvas;
  ctx.scale(dpr, dpr);

  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, "#0b192c");
  bg.addColorStop(1, "#07111f");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  ctx.fillStyle = "#10b981";
  ctx.fillRect(0, 0, W, 7);

  // Header
  drawRoundedRect(ctx, padX, 36, 178, 34, 8);
  ctx.fillStyle = "#173052";
  ctx.fill();
  ctx.fillStyle = "#7dd3fc";
  ctx.font = "700 14px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("BACKYARD SPORTS", padX + 89, 58);

  ctx.textAlign = "right";
  ctx.fillStyle = "#94a3b8";
  ctx.font = "600 15px ui-monospace, monospace";
  ctx.fillText(`${titleDate.toUpperCase()} · ${plays.length} PLAYS`, W - padX, 58);

  ctx.textAlign = "left";
  ctx.fillStyle = "#ffffff";
  ctx.font = "800 34px system-ui, -apple-system, sans-serif";
  ctx.fillText("My Backyard Sports Plays", padX, 114);

  let curY = headerH;
  let totalRiskU = 0;
  let totalPotentialWinU = 0;

  for (const p of plays) {
    const rowH = getRowH(p);
    totalRiskU += p.units;
    totalPotentialWinU += calcWinProfit(p.units, p.odds);

    drawRoundedRect(ctx, padX, curY, innerW, rowH, 10);
    ctx.fillStyle = p.legs?.length
      ? "rgba(56, 189, 248, 0.09)"
      : "rgba(255, 255, 255, 0.06)";
    ctx.fill();
    ctx.strokeStyle = p.legs?.length
      ? "rgba(56, 189, 248, 0.32)"
      : "rgba(148, 163, 184, 0.16)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Left: Market tag + Play label
    ctx.textAlign = "left";
    ctx.fillStyle = "#7dd3fc";
    ctx.font = "700 11.5px ui-monospace, monospace";
    const sportPrefix = p.sport ? `[${p.sport}] ` : "";
    const metaHeader = p.legs?.length
      ? `${sportPrefix}${p.legs.length}-LEG PARLAY · ${p.matchup} (${p.date})`
      : `${sportPrefix}${p.market.toUpperCase()} · ${p.matchup} (${p.date})`;
    ctx.fillText(metaHeader, padX + 18, curY + 26);

    ctx.fillStyle = "#ffffff";
    ctx.font = "800 21px system-ui, -apple-system, sans-serif";
    ctx.fillText(`${p.sideLabel}  (${fmtOdds(p.odds)})`, padX + 18, curY + 55);

    if (p.legs && p.legs.length > 0) {
      ctx.font = "500 13.5px ui-monospace, SFMono-Regular, monospace";
      ctx.fillStyle = "#cbd5e1";
      p.legs.forEach((leg, lIdx) => {
        const legY = curY + baseRowH + 4 + lIdx * legLineH;
        const lSport = leg.sport ? `[${leg.sport}] ` : "";
        const legTxt = `• ${lSport}${leg.sideLabel} (${fmtOdds(leg.odds)}) — ${leg.matchup}`;
        ctx.fillText(legTxt, padX + 26, legY);
      });
    }

    // Right: Stake + Status
    ctx.textAlign = "right";
    const stakeTxt =
      unitSize !== null
        ? `${p.units.toFixed(1)}u ($${Math.round(p.units * unitSize).toLocaleString()})`
        : `${p.units.toFixed(1)}u`;
    const winTxt =
      unitSize !== null
        ? `To Win $${Math.round(calcWinProfit(p.units * unitSize, p.odds)).toLocaleString()}`
        : `To Win ${calcWinProfit(p.units, p.odds).toFixed(2)}u`;

    ctx.fillStyle = "#34d399";
    ctx.font = "700 17px ui-monospace, monospace";
    ctx.fillText(stakeTxt, W - padX - 18, curY + 32);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "500 13.5px ui-monospace, monospace";
    ctx.fillText(
      p.status !== "PENDING" ? `${p.status} · ${winTxt}` : winTxt,
      W - padX - 18,
      curY + 55
    );

    curY += rowH + rowGap;
  }

  // Summary Bar
  curY += 12;
  drawRoundedRect(ctx, padX, curY, innerW, 56, 10);
  ctx.fillStyle = "rgba(16, 185, 129, 0.14)";
  ctx.fill();
  ctx.textAlign = "left";
  ctx.fillStyle = "#ffffff";
  ctx.font = "700 16px ui-monospace, monospace";
  const riskSum =
    unitSize !== null
      ? `TOTAL RISK: ${totalRiskU.toFixed(1)}u ($${Math.round(totalRiskU * unitSize).toLocaleString()})`
      : `TOTAL RISK: ${totalRiskU.toFixed(1)}u`;
  ctx.fillText(riskSum, padX + 20, curY + 34);

  ctx.textAlign = "right";
  ctx.fillStyle = "#6ee7b7";
  const winSum =
    unitSize !== null
      ? `EST. TO WIN: +${totalPotentialWinU.toFixed(2)}u (+$${Math.round(totalPotentialWinU * unitSize).toLocaleString()})`
      : `EST. TO WIN: +${totalPotentialWinU.toFixed(2)}u`;
  ctx.fillText(winSum, W - padX - 20, curY + 34);

  ctx.textAlign = "left";
  ctx.fillStyle = "#64748b";
  ctx.font = "500 13px ui-monospace, monospace";
  ctx.fillText("Tracked with Backyard Sports Analytics", padX, H - 22);

  return canvas;
}

export function formatPlaysShareText(plays: TrackedPlay[], unitSize: number | null): string {
  if (!plays.length) return "No Backyard Sports plays tracked yet.";
  const lines = ["🏆 My Backyard Sports Plays:"];
  let totalU = 0;
  for (const p of plays) {
    totalU += p.units;
    const stake =
      unitSize !== null
        ? `${p.units.toFixed(1)}u ($${Math.round(p.units * unitSize)})`
        : `${p.units.toFixed(1)}u`;
    const statusTag = p.status !== "PENDING" ? ` [${p.status}]` : "";
    const sportTag = p.sport ? `[${p.sport}] ` : "";
    if (p.legs && p.legs.length > 0) {
      lines.push(`• ${sportTag}${p.sideLabel} (${fmtOdds(p.odds)}) | ${stake}${statusTag}`);
      p.legs.forEach((leg, i) => {
        const prefix = i === p.legs!.length - 1 ? "   └─" : "   ├─";
        const lTag = leg.sport ? `[${leg.sport}] ` : "";
        lines.push(`${prefix} ${lTag}${leg.sideLabel} (${fmtOdds(leg.odds)}) · ${leg.matchup}`);
      });
    } else {
      lines.push(`• ${sportTag}${p.sideLabel} (${fmtOdds(p.odds)}) — ${p.matchup} | ${stake}${statusTag}`);
    }
  }
  lines.push(
    unitSize !== null
      ? `Total Risk: ${totalU.toFixed(1)}u ($${Math.round(totalU * unitSize)})`
      : `Total Risk: ${totalU.toFixed(1)}u`
  );
  return lines.join("\n");
}

export function formatDailySnapshotText(games: PredictedGame[], dateLabel: string): string {
  const lines = [`🏒 NHLML Daily Win Probabilities — ${dateLabel}`];
  for (const g of games) {
    const line = g.isCompleted && g.outcome
      ? `• ${g.awayTeam} ${g.outcome.awayGoals}–${g.outcome.homeGoals} ${g.homeTeam} | Model Pick: ${g.predictedWinner} (${g.confidence.toFixed(1)}%) [${g.outcome.mlResult}]`
      : `• ${g.awayTeam} (${g.awayWinProb.toFixed(1)}%) @ ${g.homeTeam} (${g.homeWinProb.toFixed(1)}%) | Pick: ${g.predictedWinner} | O/U ${g.totals.line} (Proj ${g.totals.projectedTotal.toFixed(1)})`;
    lines.push(line);
  }
  return lines.join("\n");
}
