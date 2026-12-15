---
version: 1
slug: "web-src-ytlane-laneadmin-jsx"
primary_target: "web/src/ytlane/LaneAdmin.jsx"
related_targets: ["web/src/routes/Admin.jsx"]
---

Scope: Admin -> Browser sources (web/src/ytlane/LaneAdmin.jsx and its sections in web/src/routes/Admin.jsx). Mode: Operate.

Audience and job: the team in Admin. One person most mornings, reviewers now and then. They clear what waits on a person (articles to approve, posts to judge, keywords and accounts to accept, platforms to resume), and every decision records a name. Secondary: check that each of six platforms (YouTube, X, Reddit, GitHub, daily.dev, Substack) ran.

Constraints:
- The deployed board reads a copy and never calls the lane. A decision is stored on the board and applied by the lane at its next sync, so the page shows "waiting for the lane" until then.
- Missing mechanisms are said in place, never left blank.
- No personal names in copy. No stat-tile dashboard.

## Direction contract

THESIS: The home page is the next decision, not a summary. One item at a time, read in full, then decided. It refuses the category default: a wall of stat tiles and tables a person has to scan to find what needs them.

OWN-WORLD: The Admin's existing tokens and components (tokens.css, adm-* and yta-* classes, Badge, btn, tablewrap), dark and light, unchanged. Colour does jobs: the platforms keep one neutral weight each; amber marks "waits on you", the info tone marks "decided here, waiting for the lane", pass and fail mark applied and not applied.

STORY: The person opens Browser sources and sees how much waits on them, split equally across the six platforms and the kinds of work. They read the first item, decide it with a key or a button, and the next one arrives. When the queue is empty they see what the lane did with their earlier decisions, then move to a platform page.

FIRST VIEWPORT: The Admin page header ("Browser sources"). Left: a rail, "Waiting on you", with one row per platform (name, count) at equal size, then the kinds of work (keywords, accounts, paused platforms). Right, the larger area: the current item's header (platform, kind, source, date), its full text, a note field, then Approve / Reject / Skip with A / R / S keys. Under it, a progress line ("3 of 85", what comes next). The name field sits at the top right of the work area. The platform pages are reached from the same Admin side navigation, each with Collect, Select, Accounts, Keywords, Output.

FORM: Triage deck, 6th of 7 on the grounded list (1 inbox and reader pane, 2 platform x stage board, 3 pipeline rails, 4 stage-first tables, 5 day sheet, 6 triage deck, 7 decision-state board). seed: none (unavailable). Signature move: the rail's per-platform counts fall as decisions are made, and a decided item leaves the deck with its state badge held until the next item is read. Keyboard-first deciding: A / R / S, J / K to move.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
