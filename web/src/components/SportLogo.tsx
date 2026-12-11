"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";

export type SportLogoKey =
  | "nhl"
  | "soccer"
  | "nfl"
  | "nba"
  | "mlb"
  | "cfb"
  | "cbb"
  | "golf"
  | "ufc"
  | "tennis";

const ESPN_LEAGUE_LOGOS: Partial<Record<SportLogoKey, string>> = {
  nhl: "https://a.espncdn.com/i/teamlogos/leagues/500/nhl.png",
  nfl: "https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png",
  nba: "https://a.espncdn.com/i/teamlogos/leagues/500/nba.png",
  mlb: "https://a.espncdn.com/i/teamlogos/leagues/500/mlb.png",
  ufc: "https://a.espncdn.com/i/teamlogos/leagues/500/ufc.png",
};

export function SportLogo({
  sport,
  size = 18,
  className = "",
}: {
  sport: SportLogoKey;
  size?: number;
  className?: string;
}) {
  const imgSrc = ESPN_LEAGUE_LOGOS[sport];
  if (imgSrc) {
    return (
      <img
        src={imgSrc}
        alt={`${sport.toUpperCase()} logo`}
        width={size}
        height={size}
        className={`sport-logo-img ${className}`}
        style={{ width: size, height: size, objectFit: "contain", flexShrink: 0 }}
        loading="lazy"
      />
    );
  }

  switch (sport) {
    case "soccer":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          className={`sport-logo-svg ${className}`}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" fill="#f8fafc" stroke="#10b981" strokeWidth="2" />
          <polygon points="12,7.2 15.8,10 14.3,14.5 9.7,14.5 8.2,10" fill="#0f172a" />
          <path
            d="M12 2.2v5M15.8 10l4.5-1.5M14.3 14.5l3 4.2M9.7 14.5l-3 4.2M8.2 10L3.7 8.5"
            stroke="#0f172a"
            strokeWidth="1.4"
          />
        </svg>
      );
    case "cfb":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          className={`sport-logo-svg ${className}`}
          aria-hidden="true"
        >
          <ellipse
            cx="12"
            cy="12"
            rx="10"
            ry="6.5"
            transform="rotate(-32 12 12)"
            fill="#b45309"
            stroke="#fbbf24"
            strokeWidth="1.8"
          />
          <path
            d="M8.5 14.2l7-4.4M10.2 11.4l1.4 2.1M12.4 10l1.4 2.1"
            stroke="#fffbeb"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </svg>
      );
    case "cbb":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          className={`sport-logo-svg ${className}`}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9.8" fill="#ea580c" stroke="#fed7aa" strokeWidth="1.6" />
          <path
            d="M2.4 12h19.2M12 2.4v19.2M5.5 5.2c3.5 3.6 3.5 10 0 13.6M18.5 5.2c-3.5 3.6-3.5 10 0 13.6"
            fill="none"
            stroke="#431407"
            strokeWidth="1.4"
          />
        </svg>
      );
    case "golf":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          className={`sport-logo-svg ${className}`}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" fill="#065f46" stroke="#34d399" strokeWidth="1.7" />
          <path d="M10 18V5.5" stroke="#f8fafc" strokeWidth="1.8" strokeLinecap="round" />
          <path d="M10 6l7.5 3-7.5 3z" fill="#fbbf24" />
          <ellipse cx="12" cy="18.2" rx="5.5" ry="1.6" fill="#34d399" />
        </svg>
      );
    case "tennis":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          className={`sport-logo-svg ${className}`}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9.8" fill="#a3e635" stroke="#ecfccb" strokeWidth="1.6" />
          <path
            d="M5.2 5.4c3.6 3.2 3.6 10 0 13.2M18.8 5.4c-3.6 3.2-3.6 10 0 13.2"
            fill="none"
            stroke="#ffffff"
            strokeWidth="1.9"
            strokeLinecap="round"
          />
        </svg>
      );
  }
}
