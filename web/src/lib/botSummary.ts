import type { EuroInjuryItem, EuroMatchup } from "./soccerTypes";
import type { PredictedGame, PropInjuryItem, TeamLast10Game } from "./types";

export interface BotAlertPill {
  id: string;
  tone: "danger" | "warn" | "good" | "info";
  icon: string;
  label: string;
}

export interface BotDetailBullet {
  category: string;
  text: string;
}

export interface GameBotSummary {
  sport: "NHL" | "SOCCER";
  headline: string;
  verdictTone: "strong" | "lean" | "caution";
  verdictLabel: string;
  alerts: BotAlertPill[];
  paragraph: string;
  bullets: BotDetailBullet[];
}

function toPct(val: number | null | undefined): number {
  if (val === null || val === undefined || !Number.isFinite(val)) return 0;
  return val <= 1 ? val * 100 : val;
}

function fmtOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined) return "";
  return odds > 0 ? `+${odds}` : `${odds}`;
}

function summarizeNhlLast5(games: TeamLast10Game[] | undefined): {
  n: number;
  wins: number;
  losses: number;
  avgGf: number;
  avgGa: number;
  overs: number;
  recordStr: string;
} {
  const l5 = (games || []).slice(0, 5);
  if (l5.length === 0) {
    return { n: 0, wins: 0, losses: 0, avgGf: 0, avgGa: 0, overs: 0, recordStr: "—" };
  }
  const wins = l5.filter((g) => g.won).length;
  const losses = l5.length - wins;
  const avgGf = l5.reduce((acc, g) => acc + g.teamGoals, 0) / l5.length;
  const avgGa = l5.reduce((acc, g) => acc + g.oppGoals, 0) / l5.length;
  const overs = l5.filter((g) => g.ouResult === "O").length;
  return {
    n: l5.length,
    wins,
    losses,
    avgGf,
    avgGa,
    overs,
    recordStr: `${wins}-${losses}`,
  };
}

function shortStatus(status: string): string {
  const s = (status || "").toLowerCase();
  if (s.includes("day-to-day") || s.includes("dtd") || s.includes("questionable")) return "DTD";
  if (s.includes("injured reserve") || s.includes("ir")) return "IR";
  if (s.includes("out")) return "Out";
  return status || "Out";
}

function formatShortPlayerName(full: string): string {
  const parts = (full || "").trim().split(/\s+/);
  if (parts.length < 2) return full;
  return `${parts[0][0]}. ${parts.slice(1).join(" ")}`;
}

/* ============================================================================
   NHL BOT SUMMARY ENGINE
   ============================================================================ */

export function buildNhlBotSummary(
  game: PredictedGame,
  injuries?: { away: PropInjuryItem[]; home: PropInjuryItem[] }
): GameBotSummary {
  const alerts: BotAlertPill[] = [];
  const homeFav = game.predictedWinner === game.homeTeam;
  const favTeam = game.predictedWinner;
  const dogTeam = homeFav ? game.awayTeam : game.homeTeam;
  const favProb = homeFav ? game.homeWinProb : game.awayWinProb;
  const favMl = homeFav ? game.vegas?.homeML : game.vegas?.awayML;

  const awayL5 = summarizeNhlLast5(game.details?.awayLast10);
  const homeL5 = summarizeNhlLast5(game.details?.homeLast10);

  // 1. Key Injuries & Specialty Impact
  const awayInjs = injuries?.away || [];
  const homeInjs = injuries?.home || [];

  const pickKeyInjuries = (list: PropInjuryItem[], team: string) =>
    list
      .filter((i) => i.impact?.isKeyPlayer)
      .sort((a, b) => {
        const score = (x: PropInjuryItem) =>
          (x.impact?.ptsPg ?? 0) * 3 +
          (x.impact?.sogPg ?? 0) * 0.6 +
          (x.impact?.toiPg ?? 0) * 0.1 +
          (x.position === "G" ? 2.5 : 0);
        return score(b) - score(a);
      })
      .map((i) => ({ ...i, team }));

  const awayKeys = pickKeyInjuries(awayInjs, game.awayTeam);
  const homeKeys = pickKeyInjuries(homeInjs, game.homeTeam);
  const allKeyInjs = [...awayKeys, ...homeKeys];

  for (const ki of allKeyInjs.slice(0, 2)) {
    const statSnippet = ki.impact?.ptsPg
      ? `${ki.impact.ptsPg.toFixed(2)} Pts/g`
      : ki.impact?.toiPg
        ? `${ki.impact.toiPg.toFixed(1)} TOI`
        : ki.impact?.savePct
          ? `${ki.impact.savePct.toFixed(3)} SV%`
          : ki.impact?.category || ki.position;
    alerts.push({
      id: `inj-${ki.team}-${ki.name}`,
      tone: shortStatus(ki.status) === "DTD" ? "warn" : "danger",
      icon: "🩺",
      label: `${ki.team} ${formatShortPlayerName(ki.name)} (${shortStatus(ki.status)}) · ${ki.impact?.specialty || ki.position} (${statSnippet})`,
    });
  }

  // 2. Fatigue / Back-to-Back Detection
  const awayB2B = Boolean(game.context?.awayB2B);
  const homeB2B = Boolean(game.context?.homeB2B);
  const b2bTeams: string[] = [];
  if (awayB2B) b2bTeams.push(game.awayTeam);
  if (homeB2B) b2bTeams.push(game.homeTeam);

  if (awayB2B && !homeB2B) {
    alerts.push({
      id: "b2b-away",
      tone: "warn",
      icon: "🔋",
      label: `${game.awayTeam} on B2B (Tired Legs) vs Rested ${game.homeTeam}`,
    });
  } else if (homeB2B && !awayB2B) {
    alerts.push({
      id: "b2b-home",
      tone: "warn",
      icon: "🔋",
      label: `${game.homeTeam} on B2B (Tired Legs) vs Rested ${game.awayTeam}`,
    });
  } else if (awayB2B && homeB2B) {
    alerts.push({
      id: "b2b-both",
      tone: "warn",
      icon: "🔋",
      label: `Both Teams on B2B — Watch Fatigue / Late Goals`,
    });
  }

  // 3. Starting Goalie Matchup & Backup Alerts
  const ag = game.awayGoalie;
  const hg = game.homeGoalie;
  const svDiff = (hg?.savePct2Yr ?? 0.905) - (ag?.savePct2Yr ?? 0.905);
  if (ag?.isBackup || hg?.isBackup) {
    const bkpTeam = ag?.isBackup && hg?.isBackup ? "Both Teams" : ag?.isBackup ? game.awayTeam : game.homeTeam;
    alerts.push({
      id: "goalie-bkp",
      tone: "warn",
      icon: "🥅",
      label: `Backup Goalie Alert (${bkpTeam})`,
    });
  } else if (Math.abs(svDiff) >= 0.012) {
    const edgeTeam = svDiff > 0 ? game.homeTeam : game.awayTeam;
    const edgeG = svDiff > 0 ? hg : ag;
    alerts.push({
      id: "goalie-edge",
      tone: "good",
      icon: "🥅",
      label: `Goalie Edge: ${edgeTeam} ${formatShortPlayerName(edgeG.name)} (${edgeG.savePct2Yr.toFixed(3)} SV%)`,
    });
  }

  // 4. Last 5 Hot/Cold Form Pill
  if (homeL5.n >= 4 && homeL5.wins >= 4) {
    alerts.push({
      id: "form-home-hot",
      tone: "good",
      icon: "🔥",
      label: `${game.homeTeam} ${homeL5.recordStr} L5 (${homeL5.avgGf.toFixed(1)} GF/g)`,
    });
  } else if (awayL5.n >= 4 && awayL5.wins >= 4) {
    alerts.push({
      id: "form-away-hot",
      tone: "good",
      icon: "🔥",
      label: `${game.awayTeam} ${awayL5.recordStr} L5 (${awayL5.avgGf.toFixed(1)} GF/g)`,
    });
  } else if (homeL5.n >= 4 && homeL5.wins <= 1) {
    alerts.push({
      id: "form-home-cold",
      tone: "info",
      icon: "❄️",
      label: `${game.homeTeam} ${homeL5.recordStr} L5 (${homeL5.avgGa.toFixed(1)} GA/g)`,
    });
  } else if (awayL5.n >= 4 && awayL5.wins <= 1) {
    alerts.push({
      id: "form-away-cold",
      tone: "info",
      icon: "❄️",
      label: `${game.awayTeam} ${awayL5.recordStr} L5 (${awayL5.avgGa.toFixed(1)} GA/g)`,
    });
  }

  // Build Natural-Language Summary Sentences
  const sentences: string[] = [];

  // Sentence 1: Model outcome & totals
  const mlEdgeStr =
    game.mlEdge !== null && game.mlEdge >= 2.0
      ? ` (+${game.mlEdge.toFixed(1)}% edge vs Vegas ${fmtOdds(favMl)})`
      : favMl !== null && favMl !== undefined
        ? ` (Vegas ${fmtOdds(favMl)})`
        : "";
  const totalPickProb =
    game.totals.pick === "OVER" ? game.totals.overProb : game.totals.underProb;
  sentences.push(
    `Model favors ${favTeam} at ${favProb.toFixed(1)}%${mlEdgeStr} and projects ${game.totals.projectedTotal.toFixed(2)} total goals against the ${game.totals.line} line (${game.totals.pick} ${totalPickProb.toFixed(0)}%${game.btts2.prob >= 65 ? `, BTTS 2+ ${game.btts2.prob.toFixed(0)}%` : ""}).`
  );

  // Sentence 2: Starting Goalies + Last 5 Form & Key Stats
  const goalieTxt = `In net, ${game.awayTeam} projects ${ag.name}${ag.isBackup ? " (backup)" : ""} (${ag.savePct2Yr.toFixed(3)} SV%) against ${game.homeTeam}'s ${hg.name}${hg.isBackup ? " (backup)" : ""} (${hg.savePct2Yr.toFixed(3)} SV%).`;
  const formTxt =
    awayL5.n > 0 && homeL5.n > 0
      ? ` Over the last 5 games, ${game.awayTeam} is ${awayL5.recordStr} (${awayL5.avgGf.toFixed(1)} GF / ${awayL5.avgGa.toFixed(1)} GA) while ${game.homeTeam} is ${homeL5.recordStr} (${homeL5.avgGf.toFixed(1)} GF / ${homeL5.avgGa.toFixed(1)} GA), with 5v5 xG% at ${game.context.awayXgPct.toFixed(1)}% vs ${game.context.homeXgPct.toFixed(1)}%.`
      : "";
  sentences.push(goalieTxt + formTxt);

  // Sentence 3: Key Injuries & Category Impact
  if (allKeyInjs.length > 0) {
    const top1 = allKeyInjs[0];
    const second = allKeyInjs.find((x) => x.team !== top1.team) || allKeyInjs[1];
    const part1 = `${top1.team}'s ${top1.name} (${shortStatus(top1.status)}, ${top1.impact?.specialty}) is sidelined — ${top1.impact?.impactNote}`;
    const part2 = second
      ? ` Also note ${second.team}'s ${second.name} (${shortStatus(second.status)}, ${second.impact?.specialty}) affecting ${second.impact?.category.toLowerCase()}.`
      : "";
    sentences.push(part1 + part2);
  } else if (awayInjs.length + homeInjs.length > 0) {
    sentences.push(
      `No top-line impact skaters are listed out (${awayInjs.length} ${game.awayTeam} / ${homeInjs.length} ${game.homeTeam} depth absences), keeping core scoring and defensive rotations intact.`
    );
  }

  // Sentence 4: B2B Fatigue / Rest Advantage
  if (awayB2B && !homeB2B) {
    sentences.push(
      `Fatigue flag: ${game.awayTeam} is on the second half of a back-to-back (0 days rest vs ${game.homeTeam}'s ${game.context.homeRestDays}d rest), which often creates tired legs late and boosts ${game.homeTeam} / Over upside.`
    );
  } else if (homeB2B && !awayB2B) {
    sentences.push(
      `Fatigue flag: ${game.homeTeam} is playing on zero rest (back-to-back vs ${game.awayTeam}'s ${game.context.awayRestDays}d rest) — watch for heavy legs in the 3rd period and consider ${game.awayTeam} or live-betting caution.`
    );
  } else if (awayB2B && homeB2B) {
    sentences.push(
      `Both squads are on back-to-backs (0 days rest), raising sloppy-defense variance and backup-goalie risk.`
    );
  }

  // Determine Headline & Verdict Tone
  const favOnB2B = (homeFav && homeB2B) || (!homeFav && awayB2B);
  const favHasKeyOut = allKeyInjs.some((k) => k.team === favTeam);
  let verdictTone: "strong" | "lean" | "caution" = "lean";
  let verdictLabel = `Bot Lean: ${favTeam} ML · ${game.totals.pick} ${game.totals.line}`;

  if (favOnB2B || (favHasKeyOut && favProb < 58)) {
    verdictTone = "caution";
    verdictLabel = favOnB2B
      ? `Bot Caution: ${favTeam} on B2B — Check Lineups / Live`
      : `Bot Caution: Key ${favTeam} Injury — Watch ${dogTeam} / Total`;
  } else if (
    game.confidenceScore >= 70 &&
    game.mlEdge !== null &&
    game.mlEdge >= 2.5
  ) {
    verdictTone = "strong";
    verdictLabel = `Bot Strong Lean: ${favTeam} ML (${favProb.toFixed(0)}%)`;
  } else if (game.totals.edge !== null && game.totals.edge >= 3.5) {
    verdictTone = "strong";
    verdictLabel = `Bot Lean: ${game.totals.pick} ${game.totals.line} (${totalPickProb.toFixed(0)}%)`;
  }

  let headline = `${favTeam} projected ${favProb.toFixed(0)}% · Total ${game.totals.projectedTotal.toFixed(1)}`;
  if (b2bTeams.length === 1) {
    headline = `${favTeam} Edge · Watch ${b2bTeams[0]} B2B Fatigue`;
  } else if (allKeyInjs.length > 0) {
    headline = `${favTeam} Edge · ${allKeyInjs[0].team} Missing ${formatShortPlayerName(allKeyInjs[0].name)}`;
  } else if (ag.isBackup || hg.isBackup) {
    headline = `${favTeam} (${favProb.toFixed(0)}%) · Backup Goalie Matchup`;
  }

  const bullets: BotDetailBullet[] = [
    {
      category: "Model & Odds",
      text: `${favTeam} ${favProb.toFixed(1)}% (${game.confidenceGrade} · ${game.confidenceScore}/100) vs Vegas ${fmtOdds(favMl) || "—"}. Projected total ${game.totals.projectedTotal.toFixed(2)} vs ${game.totals.line} (${game.totals.pick} ${totalPickProb.toFixed(1)}%), BTTS 2+ ${game.btts2.prob.toFixed(1)}%.`,
    },
    {
      category: "Goalies & Last 5",
      text: `${game.awayTeam}: ${ag.name} (${ag.savePct2Yr.toFixed(3)} SV%, ${ag.gsax60ThisYr >= 0 ? "+" : ""}${ag.gsax60ThisYr.toFixed(2)} GSAx/60), L5 ${awayL5.recordStr} (${awayL5.avgGf.toFixed(1)} GF). ${game.homeTeam}: ${hg.name} (${hg.savePct2Yr.toFixed(3)} SV%, ${hg.gsax60ThisYr >= 0 ? "+" : ""}${hg.gsax60ThisYr.toFixed(2)} GSAx/60), L5 ${homeL5.recordStr} (${homeL5.avgGf.toFixed(1)} GF).`,
    },
    {
      category: "Injuries & Impact",
      text:
        allKeyInjs.length > 0
          ? allKeyInjs
              .slice(0, 3)
              .map(
                (i) =>
                  `${i.team} ${i.name} (${shortStatus(i.status)} — ${i.impact?.specialty}): ${i.impact?.impactNote}`
              )
              .join(" ")
          : `No high-impact skater absences flagged (${awayInjs.length} ${game.awayTeam}, ${homeInjs.length} ${game.homeTeam} listed).`,
    },
    {
      category: "Fatigue & Venue",
      text: `Rest: ${game.awayTeam} ${game.context.awayRestDays}d${awayB2B ? " (B2B — tired legs risk)" : ""} vs ${game.homeTeam} ${game.context.homeRestDays}d${homeB2B ? " (B2B — tired legs risk)" : ""}. Indoor arena (${game.venue || "NHL Rink"}) — no weather impact.`,
    },
  ];

  return {
    sport: "NHL",
    headline,
    verdictTone,
    verdictLabel,
    alerts: alerts.slice(0, 4),
    paragraph: sentences.join(" "),
    bullets,
  };
}

/* ============================================================================
   SOCCER BOT SUMMARY ENGINE (7 EUROPEAN LEAGUES)
   ============================================================================ */

export function buildSoccerBotSummary(m: EuroMatchup): GameBotSummary {
  const alerts: BotAlertPill[] = [];
  const pred = m.prediction;
  const homeP = toPct(pred.home_win_prob);
  const drawP = toPct(pred.draw_prob);
  const awayP = toPct(pred.away_win_prob);
  const o25P = toPct(pred.over_25_prob);
  const bttsP = toPct(pred.btts_prob);

  const favSide =
    homeP >= awayP && homeP >= drawP
      ? { team: m.home_team, prob: homeP, ml: m.vegas?.home_ml }
      : awayP >= homeP && awayP >= drawP
        ? { team: m.away_team, prob: awayP, ml: m.vegas?.away_ml }
        : { team: "Draw", prob: drawP, ml: m.vegas?.draw_ml };

  const hp = m.home_profile;
  const ap = m.away_profile;
  const hForm = (hp?.last5 || []).join("-") || "—";
  const aForm = (ap?.last5 || []).join("-") || "—";
  const hWins5 = (hp?.last5 || []).filter((x) => x === "W").length;
  const aWins5 = (ap?.last5 || []).filter((x) => x === "W").length;

  // 1. Live Outdoor Weather Alert
  const w = m.weather;
  if (w && w.impact_level === "high") {
    alerts.push({
      id: "soc-weather-high",
      tone: "danger",
      icon: w.condition.includes("Snow")
        ? "❄️"
        : w.condition.includes("Rain") || w.condition.includes("Storm")
          ? "🌧️"
          : "💨",
      label: `Weather Alert: ${w.condition} (${w.temp_f}°F, ${w.wind_mph} mph) — Stay Away / Lean Under`,
    });
  } else if (w && w.impact_level === "moderate") {
    alerts.push({
      id: "soc-weather-mod",
      tone: "warn",
      icon: w.precip_prob >= 60 || w.condition.includes("Rain") ? "🌧️" : "💨",
      label: `${w.condition} (${w.temp_f}°F, ${w.wind_mph} mph) — Slight Under / Direct Play`,
    });
  } else if (w) {
    alerts.push({
      id: "soc-weather-clear",
      tone: "info",
      icon: "☀️",
      label: `${w.condition} · ${w.temp_f}°F, ${w.wind_mph} mph`,
    });
  }

  // 2. Fatigue / Short Rest / Rotation Risk
  const hRest = m.home_stakes?.rest_days;
  const aRest = m.away_stakes?.rest_days;
  const hRot = m.home_stakes?.rotation_risk;
  const aRot = m.away_stakes?.rotation_risk;
  const fatigueNotes: string[] = [];

  if ((hRest !== null && hRest !== undefined && hRest <= 3.5) || hRot === "High") {
    fatigueNotes.push(
      `${m.home_team} (${hRest !== null && hRest !== undefined ? `${hRest.toFixed(1)}d rest` : "short turnaround"}${hRot === "High" ? ", High rotation risk" : ""})`
    );
    alerts.push({
      id: "soc-fat-home",
      tone: "warn",
      icon: "🔋",
      label: `${m.home_team} Short Rest${hRot === "High" ? " · High Rotation Risk" : ""}`,
    });
  }
  if ((aRest !== null && aRest !== undefined && aRest <= 3.5) || aRot === "High") {
    fatigueNotes.push(
      `${m.away_team} (${aRest !== null && aRest !== undefined ? `${aRest.toFixed(1)}d rest` : "short turnaround"}${aRot === "High" ? ", High rotation risk" : ""})`
    );
    alerts.push({
      id: "soc-fat-away",
      tone: "warn",
      icon: "🔋",
      label: `${m.away_team} Short Rest${aRot === "High" ? " · High Rotation Risk" : ""}`,
    });
  }

  // 3. Injuries / Starting XI Status
  const hInjs: EuroInjuryItem[] = m.injuries?.home || [];
  const aInjs: EuroInjuryItem[] = m.injuries?.away || [];
  const totalInjs = hInjs.length + aInjs.length;
  if (totalInjs > 0) {
    const first = hInjs[0]
      ? { team: m.home_abbr || m.home_team, item: hInjs[0] }
      : { team: m.away_abbr || m.away_team, item: aInjs[0] };
    alerts.push({
      id: "soc-inj",
      tone: "danger",
      icon: "🩺",
      label: `${first.team} Missing ${formatShortPlayerName(first.item.name)} (${first.item.position || first.item.status})`,
    });
  }

  const lineupsConfirmed = Boolean(m.home_lineup?.confirmed && m.away_lineup?.confirmed);
  const hFormStr = m.home_lineup?.formation || "XI";
  const aFormStr = m.away_lineup?.formation || "XI";
  alerts.push({
    id: "soc-xi",
    tone: lineupsConfirmed ? "good" : "info",
    icon: "📋",
    label: lineupsConfirmed
      ? `Confirmed XI (${hFormStr} vs ${aFormStr})`
      : `Projected XI (${hFormStr} vs ${aFormStr})`,
  });

  // 4. Last-5 Form Highlight
  if (hWins5 >= 4) {
    alerts.push({
      id: "soc-hot-h",
      tone: "good",
      icon: "🔥",
      label: `${m.home_team} L5: ${hForm} (${hp.metrics.avg_gf5.toFixed(1)} GF/g)`,
    });
  } else if (aWins5 >= 4) {
    alerts.push({
      id: "soc-hot-a",
      tone: "good",
      icon: "🔥",
      label: `${m.away_team} L5: ${aForm} (${ap.metrics.avg_gf5.toFixed(1)} GF/g)`,
    });
  }

  // Build Natural-Language Narrative Sentences
  const sentences: string[] = [];

  // Sentence 1: Model outcome & top EV play
  const ouLean = o25P >= 55 ? `Over 2.5 (${o25P.toFixed(0)}%)` : o25P <= 45 ? `Under 2.5 (${(100 - o25P).toFixed(0)}%)` : `tight 2.5 total (${o25P.toFixed(0)}% Over)`;
  const topPlay = m.plays?.[0];
  sentences.push(
    `Model projects ${favSide.team} (${favSide.prob.toFixed(1)}%${favSide.ml ? `, Vegas ${fmtOdds(favSide.ml)}` : ""}) with ${pred.expected_total_goals.toFixed(2)} expected goals (${pred.expected_home_goals.toFixed(2)}–${pred.expected_away_goals.toFixed(2)}), leaning ${ouLean} and ${bttsP.toFixed(0)}% BTTS.${topPlay ? ` Top value signal: ${topPlay.selection} (+${topPlay.edge_pct.toFixed(1)}% edge).` : ""}`
  );

  // Sentence 2: Starting Lineups + Last 5 Matches & Key xG Stats
  sentences.push(
    `Lineups project ${m.home_team} (${hFormStr}) vs ${m.away_team} (${aFormStr}); over their last 5 matches, ${m.home_team} is ${hForm} (${hp?.metrics?.avg_xg5?.toFixed(2) ?? "—"} xG / ${hp?.metrics?.avg_xga5?.toFixed(2) ?? "—"} xGA) and ${m.away_team} is ${aForm} (${ap?.metrics?.avg_xg5?.toFixed(2) ?? "—"} xG / ${ap?.metrics?.avg_xga5?.toFixed(2) ?? "—"} xGA).`
  );

  // Sentence 3: Injuries & Rotation/Fatigue
  if (totalInjs > 0) {
    const names = [
      ...hInjs.slice(0, 2).map((i) => `${m.home_team}'s ${i.name} (${i.position || i.status})`),
      ...aInjs.slice(0, 2).map((i) => `${m.away_team}'s ${i.name} (${i.position || i.status})`),
    ];
    const hasAttacker = [...hInjs, ...aInjs].some((i) =>
      /f|st|fw|lw|rw|att|mid/i.test(i.position || "")
    );
    const hasDefender = [...hInjs, ...aInjs].some((i) => /d|cb|rb|lb|gk|g/i.test(i.position || ""));
    const catImpact =
      hasAttacker && hasDefender
        ? "impacting both attacking creation and back-line stability"
        : hasAttacker
          ? "trimming attacking firepower and shot quality"
          : hasDefender
            ? "weakening defensive structure and clean-sheet odds"
            : "testing squad depth";
    sentences.push(`Absences to monitor: ${names.join(", ")} — ${catImpact}.`);
  } else if (fatigueNotes.length > 0) {
    sentences.push(
      `Congestion & tired legs watch: ${fatigueNotes.join(" & ")} — watch confirmed Starting XI 60 minutes before kickoff for squad rotation.`
    );
  }

  // Sentence 4: Weather Impact
  if (w && w.impact_level === "high") {
    sentences.push(
      `Weather alert at ${m.venue || w.city}: ${w.condition} (${w.temp_f}°F, ${w.wind_mph} mph wind${w.precip_mm > 0 ? `, ${w.precip_mm} mm/h rain` : ""}) — consider staying away from sharp passing sides or leaning Under 2.5 / physical direct play.`
    );
  } else if (w && w.impact_level === "moderate") {
    sentences.push(
      `Pitch conditions in ${w.city}: ${w.betting_lean}`
    );
  }

  // Verdict & Headline
  let verdictTone: "strong" | "lean" | "caution" = "lean";
  let verdictLabel = topPlay
    ? `Bot Lean: ${topPlay.selection} (+${topPlay.edge_pct.toFixed(1)}% Edge)`
    : `Bot Lean: ${favSide.team} (${favSide.prob.toFixed(0)}%)`;

  if (w?.impact_level === "high") {
    verdictTone = "caution";
    verdictLabel = "Weather Caution: Stay Away or Lean Under 2.5";
  } else if (fatigueNotes.length > 0 && (hRot === "High" || aRot === "High")) {
    verdictTone = "caution";
    verdictLabel = "Rotation / Fatigue Watch — Verify Confirmed XI";
  } else if (topPlay && (topPlay.tier === "A+ Strong Play" || topPlay.edge_pct >= 5)) {
    verdictTone = "strong";
    verdictLabel = `Bot Strong Play: ${topPlay.selection} (+${topPlay.edge_pct.toFixed(1)}%)`;
  }

  let headline = `${favSide.team} (${favSide.prob.toFixed(0)}%) · Proj ${pred.expected_total_goals.toFixed(2)} Goals`;
  if (w?.impact_level === "high") {
    headline = `Weather Alert (${w.condition}) · Lean Under / Caution`;
  } else if (fatigueNotes.length > 0) {
    headline = `${favSide.team} Edge · Short-Rest Fatigue Watch`;
  } else if (o25P >= 60 && bttsP >= 58) {
    headline = `High-Event Matchup · Over 2.5 (${o25P.toFixed(0)}%) & BTTS`;
  } else if (o25P <= 42) {
    headline = `Low-Scoring Profile · Under 2.5 (${(100 - o25P).toFixed(0)}%)`;
  }

  const bullets: BotDetailBullet[] = [
    {
      category: "Model & Odds",
      text: `1X2: ${m.home_team} ${homeP.toFixed(1)}% · Draw ${drawP.toFixed(1)}% · ${m.away_team} ${awayP.toFixed(1)}%. Expected goals ${pred.expected_home_goals.toFixed(2)}–${pred.expected_away_goals.toFixed(2)} (O2.5 ${o25P.toFixed(0)}%, BTTS ${bttsP.toFixed(0)}%).`,
    },
    {
      category: "Lineups & Last 5",
      text: `${m.home_team} (${hFormStr}, ${m.home_lineup?.source_label || "Projected XI"}) L5 ${hForm}, ${hp.metrics.avg_gf5.toFixed(2)} GF / ${hp.metrics.avg_ga5.toFixed(2)} GA. ${m.away_team} (${aFormStr}, ${m.away_lineup?.source_label || "Projected XI"}) L5 ${aForm}, ${ap.metrics.avg_gf5.toFixed(2)} GF / ${ap.metrics.avg_ga5.toFixed(2)} GA.`,
    },
    {
      category: "Injuries & Stakes",
      text:
        totalInjs > 0
          ? `${totalInjs} listed absence(s) (${[...hInjs, ...aInjs].slice(0, 4).map((i) => `${i.name} - ${i.status}`).join(", ")}). Stakes: ${m.home_team} (${m.home_stakes?.stakes_level}), ${m.away_team} (${m.away_stakes?.stakes_level}).`
          : `Stakes: ${m.home_team} — ${m.home_stakes?.stakes_level} (${m.home_stakes?.stakes_reason}) | ${m.away_team} — ${m.away_stakes?.stakes_level}.`,
    },
    {
      category: "Fatigue & Weather",
      text: `Rest: ${m.home_team} ${hRest !== null && hRest !== undefined ? `${hRest.toFixed(1)}d` : "—"} (Rotation: ${hRot || "Low"}) vs ${m.away_team} ${aRest !== null && aRest !== undefined ? `${aRest.toFixed(1)}d` : "—"} (Rotation: ${aRot || "Low"}). Weather: ${w ? `${w.condition}, ${w.temp_f}°F, ${w.wind_mph} mph wind (gusts ${w.gusts_mph} mph) — ${w.betting_lean}` : `${m.venue || "Outdoor stadium"} — forecast updates within 14 days of kickoff.`}`,
    },
  ];

  return {
    sport: "SOCCER",
    headline,
    verdictTone,
    verdictLabel,
    alerts: alerts.slice(0, 4),
    paragraph: sentences.join(" "),
    bullets,
  };
}
