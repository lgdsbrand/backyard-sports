# Backyard Sports — Multi-Sport ML Analytics Platform

Unified sports prediction & analytics hub combining **NHL** and **European Soccer (7 Leagues)** with a shared **Cross-Sport Parlay Builder**, **My Plays Tracker**, **Automatic Grading**, and **Social Snapshot Graphics**. Built to scale cleanly into additional sports (NBA, MLB, NFL).

## Sports & Features Included
- **All Sports Hub:** Cross-sport command center highlighting today's top EV+ Suggested Plays across both NHL and Soccer with 1-click `+` tracking and cross-sport parlay building.
- **NHL (`pipelines/nhl`):**
  - 5-year walk-forward Moneyline, Over/Under Totals, and BTTS 2+ models with individual Starting Goalies (`100%` historical coverage).
  - Live DraftKings odds, Suggested Plays with live rules, 4-day slate (Yesterday outcomes + Today + 2 days ahead), H2H & Last-10 splits.
  - **Player Props:** Live DraftKings lines, Opponent Defense Rank dual sliding bar (`#1–#32`), 32-team Defense vs Position explorer, and Game-by-Game Bar Chart + Alt Lines modal.
  - Auto-refreshes at **1:00 AM, 6:00 AM, and 3:00 PM EST**.
- **Soccer / Footy (`pipelines/soccer`):**
  - 7 European competitions: **UEFA Champions League, Europa League, Premier League, La Liga, Serie A, Bundesliga, Ligue 1** (`6,100+` historical matches).
  - 1X2 Win/Draw/Loss %, BTTS %, O/U 1.5/2.5/3.5, exact goal distribution charts, top 5 exact scorelines, live DraftKings odds & Quarter-Kelly EV+ plays.
  - **Match Deep-Dive Modal:** Visual Starting XI Pitch Formations, Goal Distribution Chart, Stakes & Rotation Risk alerts, and Scouting Brief.
  - **Trend Radar, 7-League Standings & Model Backtest Lab.**
- **Cross-Sport My Plays, Parlay Builder & Auto-Grading:**
  - Mix NHL Moneylines, Spreads, O/U, BTTS 2+, NHL Player Props, and Soccer 1X2 / O/U / BTTS legs into a single parlay inside **My Plays**.
  - Auto-grades completed NHL games, NHL player box scores, Soccer matches, and cross-sport parlays automatically.

## Vercel Deployment
1. Import `lgdsbrand/backyard-sports` on Vercel.
2. Set **Root Directory** to `web`.
3. Click **Deploy** — both GitHub Actions workflows auto-commit refreshed data and trigger automatic Vercel redeploys.
