"use client";

import React, { useEffect, useRef, useState } from "react";
import { SportLogo, type SportLogoKey } from "./SportLogo";

export interface VisualizerSportStat {
  key: SportLogoKey;
  label: string;
  countToday: number;
  upcomingCount?: number;
  live: boolean;
  color: string;
}

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

function rotatePoint(p: Vec3, rx: number, ry: number): Vec3 {
  // Rotate around Y then X
  const cosY = Math.cos(ry);
  const sinY = Math.sin(ry);
  const x1 = p.x * cosY + p.z * sinY;
  const z1 = -p.x * sinY + p.z * cosY;

  const cosX = Math.cos(rx);
  const sinX = Math.sin(rx);
  const y2 = p.y * cosX - z1 * sinX;
  const z2 = p.y * sinX + z1 * cosX;

  return { x: x1, y: y2, z: z2 };
}

// Golden-spiral distribution of points on a sphere
function buildSphereNodes(n: number, radius: number): Vec3[] {
  const pts: Vec3[] = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / (n - 1)) * 2;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    pts.push({
      x: Math.cos(theta) * r * radius,
      y: y * radius * 0.72,
      z: Math.sin(theta) * r * radius,
    });
  }
  return pts;
}

export function Sports3DVisualizer({
  sports,
  totalGamesToday,
  totalEvPlays,
  onSelectSport,
}: {
  sports: VisualizerSportStat[];
  totalGamesToday: number;
  totalEvPlays: number;
  onSelectSport: (key: SportLogoKey) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [hoveredKey, setHoveredKey] = useState<SportLogoKey | null>(null);
  const hoveredRef = useRef<SportLogoKey | null>(null);
  const pointerRef = useRef<{ tx: number; ty: number }>({ tx: 0, ty: 0 });
  const sportsRef = useRef<VisualizerSportStat[]>(sports);

  useEffect(() => {
    hoveredRef.current = hoveredKey;
  }, [hoveredKey]);

  useEffect(() => {
    sportsRef.current = sports;
  }, [sports]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const corePoints = buildSphereNodes(26, 78);
    const starSeeds = Array.from({ length: 68 }, (_, idx) => {
      const a = idx * 1.6180339 * Math.PI * 2;
      const elev = ((idx * 37) % 100) / 100 * 2 - 1;
      const rad = 180 + ((idx * 53) % 130);
      const r2 = Math.sqrt(Math.max(0, 1 - elev * elev));
      return {
        x: Math.cos(a) * r2 * rad,
        y: elev * rad * 0.6,
        z: Math.sin(a) * r2 * rad,
        size: 0.9 + ((idx * 17) % 14) / 10,
      };
    });

    const ringCount = 56;
    const ringA: Vec3[] = [];
    const ringB: Vec3[] = [];
    for (let i = 0; i < ringCount; i++) {
      const t = (i / ringCount) * Math.PI * 2;
      ringA.push({ x: Math.cos(t) * 168, y: Math.sin(t) * 32, z: Math.sin(t) * 168 });
      ringB.push({ x: Math.cos(t) * 134, y: Math.cos(t) * 48, z: Math.sin(t) * 134 });
    }

    let rafId = 0;
    let angleY = 0;
    let smoothTiltX = 0.16;
    let smoothTiltY = 0;

    const render = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(320, rect.width);
      const h = Math.max(260, rect.height);
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);

      const cx = w * 0.5;
      const cy = h * 0.5;
      const scaleFactor = Math.min(w / 620, h / 340, 1.22);
      const fov = 460;

      // Subtle mouse parallax interpolation
      const targetX = 0.18 + pointerRef.current.ty * 0.34;
      const targetY = pointerRef.current.tx * 0.45;
      smoothTiltX += (targetX - smoothTiltX) * 0.06;
      smoothTiltY += (targetY - smoothTiltY) * 0.06;
      angleY += 0.0048;

      const project = (p: Vec3) => {
        const s = (fov / (fov + p.z)) * scaleFactor;
        return {
          x: cx + p.x * s,
          y: cy + p.y * s,
          scale: s,
          z: p.z,
        };
      };

      // 1. Central Volumetric Radial Glow
      const bgGlow = ctx.createRadialGradient(cx, cy, 8, cx, cy, 220 * scaleFactor);
      bgGlow.addColorStop(0, "rgba(16, 185, 129, 0.24)");
      bgGlow.addColorStop(0.42, "rgba(2, 132, 199, 0.14)");
      bgGlow.addColorStop(0.75, "rgba(139, 92, 246, 0.05)");
      bgGlow.addColorStop(1, "rgba(7, 18, 34, 0)");
      ctx.fillStyle = bgGlow;
      ctx.fillRect(0, 0, w, h);

      // 2. Ambient 3D Starfield Particles
      for (const st of starSeeds) {
        const rp = rotatePoint(st, smoothTiltX * 0.5, angleY * 0.35 + smoothTiltY * 0.5);
        const pr = project(rp);
        const alpha = Math.max(0.08, Math.min(0.65, (320 - pr.z) / 520));
        ctx.fillStyle = `rgba(148, 210, 255, ${alpha.toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(pr.x, pr.y, st.size * pr.scale, 0, Math.PI * 2);
        ctx.fill();
      }

      // 3. Dual Tilted 3D Orbital Rings
      const drawRing = (pts: Vec3[], spinDir: number, strokeRgba: string, pulseColor: string) => {
        const projPts = pts.map((p) =>
          project(rotatePoint(p, smoothTiltX, angleY * spinDir + smoothTiltY))
        );
        ctx.beginPath();
        projPts.forEach((pt, idx) => {
          if (idx === 0) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        });
        ctx.closePath();
        ctx.strokeStyle = strokeRgba;
        ctx.lineWidth = 1.2;
        ctx.stroke();

        // Traveling neon pulse bead along the ring
        const pulseIdx = Math.floor((angleY * 18 * Math.abs(spinDir)) % projPts.length);
        const pPt = projPts[pulseIdx];
        if (pPt) {
          const g = ctx.createRadialGradient(pPt.x, pPt.y, 0, pPt.x, pPt.y, 12 * pPt.scale);
          g.addColorStop(0, pulseColor);
          g.addColorStop(1, "rgba(0,0,0,0)");
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(pPt.x, pPt.y, 12 * pPt.scale, 0, Math.PI * 2);
          ctx.fill();
        }
      };

      drawRing(ringA, 0.8, "rgba(56, 189, 248, 0.24)", "rgba(56, 189, 248, 0.95)");
      drawRing(ringB, -1.15, "rgba(52, 211, 153, 0.22)", "rgba(52, 211, 153, 0.95)");

      // 4. Central 3D Geodesic Wireframe Core
      const rotatedCore = corePoints.map((p) =>
        rotatePoint(p, smoothTiltX + angleY * 0.25, angleY * 1.1 + smoothTiltY)
      );
      const projCore = rotatedCore.map(project);

      for (let i = 0; i < rotatedCore.length; i++) {
        for (let j = i + 1; j < rotatedCore.length; j++) {
          const dx = rotatedCore[i].x - rotatedCore[j].x;
          const dy = rotatedCore[i].y - rotatedCore[j].y;
          const dz = rotatedCore[i].z - rotatedCore[j].z;
          const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
          if (dist < 66) {
            const avgZ = (rotatedCore[i].z + rotatedCore[j].z) * 0.5;
            const alpha = Math.max(0.06, Math.min(0.45, (140 - avgZ) / 260));
            ctx.strokeStyle = `rgba(52, 211, 153, ${alpha.toFixed(3)})`;
            ctx.lineWidth = 0.9;
            ctx.beginPath();
            ctx.moveTo(projCore[i].x, projCore[i].y);
            ctx.lineTo(projCore[j].x, projCore[j].y);
            ctx.stroke();
          }
        }
      }

      // Core glowing monogram
      ctx.save();
      ctx.font = `800 ${Math.round(16 * scaleFactor)}px ui-monospace, SFMono-Regular, Menlo, monospace`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(224, 242, 254, 0.92)";
      ctx.fillText("BS·AI", cx, cy - 5 * scaleFactor);
      ctx.font = `700 ${Math.round(9 * scaleFactor)}px ui-monospace, SFMono-Regular, Menlo, monospace`;
      ctx.fillStyle = "rgba(52, 211, 153, 0.9)";
      ctx.fillText("MULTI-SPORT", cx, cy + 10 * scaleFactor);
      ctx.restore();

      // 5. All 10 Orbiting 3D Sport Nodes (depth-sorted back-to-front)
      const list = sportsRef.current;
      const orbitNodes = list.map((sp, idx) => {
        const theta = (idx / list.length) * Math.PI * 2 + angleY;
        const elev = Math.sin(idx * 1.45 + angleY * 0.65) * 62;
        const rx = Math.cos(theta) * 195;
        const rz = Math.sin(theta) * 195;
        const rot = rotatePoint({ x: rx, y: elev, z: rz }, smoothTiltX, smoothTiltY);
        const pr = project(rot);
        return { sp, rot, pr };
      });

      orbitNodes.sort((a, b) => b.pr.z - a.pr.z);

      for (const node of orbitNodes) {
        const { sp, pr } = node;
        const isHovered = hoveredRef.current === sp.key;
        const depthAlpha = Math.max(0.32, Math.min(1, (260 - pr.z) / 340));

        // Neural beam to center for live sports or hovered sport
        if (sp.live || isHovered) {
          ctx.beginPath();
          ctx.moveTo(cx, cy);
          ctx.lineTo(pr.x, pr.y);
          ctx.strokeStyle = isHovered
            ? "rgba(56, 189, 248, 0.68)"
            : `rgba(52, 211, 153, ${(depthAlpha * 0.34).toFixed(3)})`;
          ctx.lineWidth = isHovered ? 1.8 : 1.1;
          ctx.stroke();
        }

        // Volumetric orb halo
        const orbR = (isHovered ? 30 : sp.live ? 24 : 18) * pr.scale;
        const orbGlow = ctx.createRadialGradient(pr.x, pr.y, 1, pr.x, pr.y, orbR * 1.45);
        orbGlow.addColorStop(0, sp.color);
        orbGlow.addColorStop(0.45, `${sp.color}55`);
        orbGlow.addColorStop(1, "rgba(0,0,0,0)");
        ctx.globalAlpha = depthAlpha;
        ctx.fillStyle = orbGlow;
        ctx.beginPath();
        ctx.arc(pr.x, pr.y, orbR * 1.45, 0, Math.PI * 2);
        ctx.fill();

        // Pill badge node
        const pillW = (sp.live ? 68 : 56) * pr.scale;
        const pillH = 24 * pr.scale;
        const rxBox = pr.x - pillW / 2;
        const ryBox = pr.y - pillH / 2;

        ctx.fillStyle = isHovered ? "#0f2947" : "rgba(7, 18, 34, 0.9)";
        ctx.strokeStyle = isHovered ? "#38bdf8" : sp.live ? "#34d399" : `${sp.color}aa`;
        ctx.lineWidth = isHovered ? 2 : sp.live ? 1.5 : 1.1;
        ctx.beginPath();
        ctx.roundRect(rxBox, ryBox, pillW, pillH, 999);
        ctx.fill();
        ctx.stroke();

        // Sport label inside 3D orb
        ctx.font = `800 ${Math.max(9, Math.round(10.5 * pr.scale))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#f8fafc";
        const tagText =
          sp.live && sp.countToday > 0
            ? `${sp.label} · ${sp.countToday}`
            : sp.label;
        ctx.fillText(tagText, pr.x, pr.y + 0.5);
        ctx.globalAlpha = 1;
      }

      ctx.restore();
      rafId = window.requestAnimationFrame(render);
    };

    rafId = window.requestAnimationFrame(render);
    return () => window.cancelAnimationFrame(rafId);
  }, []);

  return (
    <section className="viz3d-shell" aria-label="Interactive 3D Multi-Sport Analytics Visualizer">
      <div className="viz3d-hud-top">
        <div>
          <span className="viz3d-eyebrow">3D MULTI-SPORT ANALYTICS MATRIX</span>
          <h2 className="viz3d-title">Backyard Sports Neural Universe</h2>
        </div>
        <div className="viz3d-hud-stats">
          <div className="viz3d-hud-stat">
            <span>ACTIVE SPORTS</span>
            <strong className="mono">{sports.length} LEAGUES</strong>
          </div>
          <div className="viz3d-hud-stat">
            <span>LIVE SLATE TODAY</span>
            <strong className="mono" style={{ color: "#34d399" }}>
              {totalGamesToday} GAMES
            </strong>
          </div>
          <div className="viz3d-hud-stat">
            <span>EV+ SIGNALS</span>
            <strong className="mono" style={{ color: "#38bdf8" }}>
              {totalEvPlays} PLAYS
            </strong>
          </div>
        </div>
      </div>

      <div
        className="viz3d-stage"
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
          const ny = ((e.clientY - rect.top) / rect.height) * 2 - 1;
          pointerRef.current = { tx: nx, ty: ny };
        }}
        onMouseLeave={() => {
          pointerRef.current = { tx: 0, ty: 0 };
        }}
      >
        <canvas ref={canvasRef} className="viz3d-canvas" />
        <div className="viz3d-corner-hint">Move cursor to orbit · Click any sport below to enter</div>
      </div>

      {/* Interactive 10-Sport Orbit Selector Dock */}
      <div className="viz3d-dock">
        {sports.map((sp) => (
          <button
            key={sp.key}
            type="button"
            className={`viz3d-dock-pill ${sp.live ? "is-live" : ""} ${
              hoveredKey === sp.key ? "is-hovered" : ""
            }`}
            onMouseEnter={() => setHoveredKey(sp.key)}
            onMouseLeave={() => setHoveredKey(null)}
            onClick={() => onSelectSport(sp.key)}
          >
            <SportLogo sport={sp.key} size={16} />
            <span>{sp.label}</span>
            {sp.live ? (
              <span className="viz3d-live-count">{sp.countToday}</span>
            ) : (
              <span className="viz3d-soon-dot">Soon</span>
            )}
          </button>
        ))}
      </div>
    </section>
  );
}
