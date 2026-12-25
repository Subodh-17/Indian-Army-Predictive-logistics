# Product Design Specification: Predictive Logistics Decision Support

**Status:** proposed, 2026-12-09.
**Grounded in:** findings F-08 to F-17, F-22 to F-24 and F-28 in [`MASTER_ENGINEERING_AUDIT.md`](../audits/MASTER_ENGINEERING_AUDIT.md).
**Principle:** this is a staff tool for deciding what to move, where and when. Every pixel either helps that decision or shows how trustworthy the decision is. Nothing is decoration.

## 1. Users and primary workflows

| Role | Who | Core question | Primary workflow | Frequency |
|---|---|---|---|---|
| **Evaluator** (anonymous) | Judges, reviewers, stakeholders | "Does this system reason credibly?" | Dashboard → open one recommendation → see why (map, forecast, stock) → Models page for evidence | One session |
| **Viewer** | Staff officer or analyst | "What is at risk in the next 14 days?" | Dashboard → filter by location → Forecast → export or share a link | Daily |
| **Operator** | Logistics duty officer | "What do I dispatch now, and on which route?" | Dashboard decision list → Route on map → confirm stock → record a scan or simulate → hand over | Several times per shift |
| **Admin** | System owner | "Is the system healthy and are users correct?" | System status → data freshness → users and audit → recompute forecasts | Weekly, plus on incidents |

**Design consequences:**
- The first screen answers the operator's question, and the evaluator gets the same answer.
- The answer to "why?" is always one click from any recommendation.
- Trust signals (data age, model in use, scenario or real) sit permanently in one place, not spread across every card.

## 2. Information architecture

```
/dashboard            Decision surface (default)
/map                  Locations, routes, and route comparison      ?loc= &route=
/forecast             Demand and stock projection per series       ?loc= &sup= &h=
/inventory            Stock table, scans, and IoT feed             ?loc= &status=
/simulation           What-if: parameters → before/after delta     ?scenario=
/models               Forecast model evaluation and challenger evidence
/system               Health, versions, data freshness
/admin/users          Users and audit log (admin only)
```

- **Primary navigation** has 6 items: Dashboard, Map, Forecast, Inventory, Simulation, Models. **System** and **Admin** sit in a utility menu with the account control.
- **Cross-links follow the decision path:**
  - recommendation → `/map?loc=Base_04&route=R03`
  - stock row → `/forecast?loc=&sup=`
  - alert → `/inventory?loc=`
- Every view is a URL. Back and forward work, and refreshing keeps the view (F-08).
- Page titles use plain nouns: "Map", not "Simulated GIS Logistics View · Route Risk". Provenance has its own place (§5.4).

## 3. Visual system

### 3.1 Character

A modern operations console: a dark neutral base, flat panels separated by 1 px rules, colour reserved for status, dense but legible tables, and monospace only for codes and numbers.

| Remove | Why |
|---|---|
| Gradient cards (`.bento-card-accent`) | Decorative |
| Hover glows | Decorative |
| `animate-ping` | Distracting, and an accessibility problem |
| Uppercase letter-spaced headings everywhere | Hard to read at small sizes |
| Numbered "01 · DATA" pipeline tiles on the home screen | Moves to the Models page, where it explains the method |

### 3.2 Typography

- **Families:**
  - Sans: `Inter, "Segoe UI", system-ui`.
  - Mono: `"JetBrains Mono", ui-monospace`, used only for IDs, codes and tabular numbers.
- **Scale:** six steps. **Nothing below 12 px** (F-10).

| Token | Size / line height | Weight | Use |
|---|---|---|---|
| `text-xs` | 12 / 16 | 500 | Table meta, axis ticks, captions |
| `text-sm` | 13 / 18 | 400–500 | Dense tables, secondary text |
| `text-base` | 14 / 20 | 400 | Body, form controls |
| `text-md` | 16 / 22 | 600 | Panel titles |
| `text-lg` | 20 / 26 | 600 | Page titles |
| `text-num` | 28 / 32 | 600, tabular | One headline figure per panel, at most |

- **Case:** sentence case for titles and labels. Uppercase only for status badges (`CRITICAL`), 12 px and 600 weight, with letter-spacing 0.02em.
- **Numbers:** always `font-variant-numeric: tabular-nums`, right-aligned in tables, with units in `text-mu` after the value.

### 3.3 Colour

Colour is a *signal*, not decoration. Values below are dark theme / light theme.

| Role | Token | Dark | Light | Contrast target |
|---|---|---|---|---|
| Canvas | `bg` | `#0E1113` | `#F6F7F8` | — |
| Panel | `pn` | `#151A1D` | `#FFFFFF` | — |
| Rule or border | `ln` | `#262D31` | `#DADFE3` | 3:1 against panel for UI boundaries |
| Text | `tx` | `#E6EAEC` | `#14181B` | ≥ 12:1 |
| Muted text | `mu` | `#9AA4AA` | `#59636A` | ≥ 4.5:1 |
| Accent (interactive) | `ac` | `#D9A441` | `#8A5A00` | ≥ 4.5:1 for text use |
| Critical | `cr` | `#F06A60` | `#B3261E` | ≥ 4.5:1, always paired with a text label |
| Warning | `wr` | `#E8B93A` | `#8A6100` | ≥ 4.5:1 |
| OK | `ok` | `#4CC38A` | `#1E7A4C` | ≥ 4.5:1 |
| Info or selection | `in` | `#5AA9E6` | `#1D5F99` | ≥ 4.5:1 |

**Rules:**
1. Status is never conveyed by colour alone: badge text, an icon shape, or both.
2. `format.ts` `statusColor`/`riskColor` must return tokens, not hex (F-23).
3. Charts use `in` for the forecast, `mu` for history and dashed `wr` for the reorder threshold. Red is used only where a threshold is breached.

### 3.4 Spacing, layout and surfaces

- 4 px base grid. Spacing tokens: 4, 8, 12, 16, 24, 32.
- Panels have 1 px `ln` border, 4 px radius, no shadow, 16 px padding, and 12 px padding in dense tables.
- Page gutter is 24 px on desktop, 16 px on tablet and 12 px on mobile.
- Content max width is 1600 px. The map view is full-bleed.

### 3.5 Components (standard set)

| Component | Notes |
|---|---|
| `StatusBadge` | `CRITICAL`, `WARNING`, `OK`, `STALE` or `SIMULATED`. Text plus colour; 12 px. |
| `Panel` | Title on the left; optional meta (as-of time, source) on the right; body; optional footer link "Open in Map →". |
| `DataTable` | Sticky header, sortable columns, 36 px rows (32 px compact), keyboard row focus, numeric right-alignment, empty and error rows built in. |
| `Metric` | Label, value and unit, plus an optional delta against a baseline. **Shown only if the user can act on it.** At most 4 per page. |
| `DecisionCard` | Rank, action sentence, quantity, from → to, route and ETA, "why" disclosure, links to Map and Forecast. |
| `ConfirmDialog` | Destructive variant needs typed confirmation, a consequence statement and a reason (F-04). |
| `FreshnessStamp` | "Data as of 18 Jun 2026 · forecasts generated 24 Oct 2026 (46 d ago)". Turns `wr` after the configured age. |
| `StateBlock` | Loading, empty, error, stale or offline. See §6. |

## 4. Dashboard hierarchy

This replaces the current 19 sections (F-09). The target is one viewport at 1440×900, with everything else reachable by one click.

```
┌ Status strip (sticky, 36 px) ───────────────────────────────────────────────────────────┐
│ ● API OK  ● DB OK  Forecast: statistical baseline  Data as of 18 Jun · 46 d  SCENARIO  web/api 03d652a │
├────────────────────────────────────────────────┬────────────────────────────────────────┤
│ A. Decisions needed (ranked list, 3–7 items)   │ B. Situation map (compact)             │
│   #1 CRITICAL  Dispatch 13,850 Water → Base_04 │   locations coloured by worst status;  │
│      Depot_A via R03 · ETA 6.3 h · stock out   │   hover = days of supply; click =      │
│      in 1.7 d   [Why ▾] [Map] [Forecast]       │   filters list A                       │
│   #2 …                                         │                                        │
├────────────────────────────────────────────────┴────────────────────────────────────────┤
│ C. Risk by location × supply (heat table: 5 bases × 10 supplies, cell = days of supply)    │
├─────────────────────────────────────────────┬───────────────────────────────────────────┤
│ D. Transport capacity (vehicles available,  │ E. Recent events (last 10 IoT/scan events;  │
│    committed, short) — one compact table    │    link to Inventory)                       │
└─────────────────────────────────────────────┴───────────────────────────────────────────┘
```

**What goes where:**
- **Removed from the dashboard:**
  - the DecisionFlow pipeline tiles (moved to Models, "How recommendations are made");
  - the duplicate KPI row;
  - the separate priority, allocation and dispatch panels (merged into A);
  - "AI insight" (merged into A's "Why");
  - the coverage and pipeline panels (moved to System).
- **Headline figures:** at most 4 metrics, and only where they feed an action. They belong in A's header: critical locations, earliest stock-out, total shortfall in 14 days, vehicles short.
- **Freshness** sits in the status strip and on every panel's meta line (F-28).

## 5. Map and geospatial standards

1. **Basemap:** a neutral, low-contrast basemap with no labels for scenario data (D-4). If real labels are kept, show a persistent corner watermark: "Fictional positions · illustrative scenario".
2. **Symbology:**
   - Depots are squares and forward bases are circles.
   - Fill is the worst status across supplies.
   - A 2 px `bg` halo keeps markers legible over terrain.
   - Status is also shown as a letter glyph (C, W or O) for colour-blind users.
3. **Routes:**
   - Selected route: 4 px solid `in`.
   - Alternatives: 2 px dashed `mu`.
   - Risk is shown on the route label ("R03 · risk 55 · 6.3 h"), not by line colour alone.
4. **Interaction:**
   - Click a marker to select the location (URL `?loc=`) and open the side panel.
   - Click a route to select it (`?route=`).
   - `Esc` clears the selection.
   - The keyboard can tab through the location list beside the map; the map is never the only way to select.
5. **Viewport:**
   - Fit to scenario bounds on load.
   - Keep the user's pan and zoom while they stay on the page.
   - Include a "Reset view" control.
6. **Layers:** terrain and elevation are off by default and toggled from a layer control. They are not a checkbox floating above the map.
7. **Labels:** at most one label per feature; collision-avoid or hide below zoom 8. No permanent tooltips stacked over markers.
8. **Provenance:** every map shows tile attribution (required) and the scenario watermark.

## 6. System states

| State | Trigger | Presentation | Must never |
|---|---|---|---|
| **Loading (first)** | No data yet | Skeleton sized to the final layout. Text: "Loading inventory…" after 400 ms. | Spin forever. After 25 s, switch to Error (timeout). |
| **Loading (refresh)** | Data present, refetching | Keep the data. Show a thin progress bar on the panel header. | Blank the panel |
| **Empty** | 200 with no rows | One sentence on why, and the next step: "No critical items. Nothing needs dispatch in the 14-day horizon." | Show a zero-filled chart |
| **Stale** | Data older than its threshold (forecast over 7 d, events over 24 h, configurable) | `STALE` badge in the status strip and on affected panels; amber `FreshnessStamp` | Hide the age |
| **Degraded** | API OK but `model.fallback_reason` set, or a component down | Status strip: "Forecast: statistical fallback". Details on System. | Fail silently |
| **Waking** | First request is slow (Render cold start, over 3 s with no response) | "Service is starting (up to ~60 s)…" with elapsed time | Show "unreachable" before the timeout |
| **Offline or unreachable** | Network error or timeout | Banner: "Can't reach the service. Showing data from 10:42 UTC." Retry with backoff. Keep the last data, read-only. | Disable navigation |
| **Forbidden** | 403 | Inline: "Requires operator role." with a sign-in link | Redirect away |
| **Conflict** | 409 | Inline, with what changed and a reload action | Say "Service unavailable" (F-05) |

## 7. Interaction standards

- **Destructive actions** use a typed-confirmation `ConfirmDialog` that names the scope and requires a reason, which is recorded in the audit.
- **Writes** show an optimistic pending state only if the action can be reversed. Otherwise show a blocking progress state and a success toast with the audit id.
- **Simulation:** every control states its unit and direction ("Vehicle availability 80%", where moving left reduces it; F-15). Results are a before/after/Δ table with worse in `cr` and better in `ok`, plus "Apply to all views" as an explicit, reversible mode, shown as a banner while active.
- **Keyboard:**
  - Every control is reachable.
  - Visible 2 px `ac` focus ring.
  - `/` focuses search or filter; `g d`, `g m` and `g f` navigate between views.
- **Motion:** 120 ms for opacity and transform only, all disabled under `prefers-reduced-motion`. No looping animation (F-16).
- **Time:** every timestamp shows UTC with an explicit "UTC" suffix. Users can switch to local time in account settings. The scenario clock is labelled "Scenario time", sits apart from real time, and never ticks faster in the header (F-24).
- **Numbers:** en-IN grouping (1,44,595) is appropriate for the intended audience, and must be used *consistently*, including on the Models page.

## 8. Responsive behaviour

| Width | Layout |
|---|---|
| **Desktop, ≥ 1280** | 220 px left rail (collapsible to 56 px icons); dashboard grid as in §4 |
| **Tablet, 768–1279** | Rail collapsed to icons; A and B stacked with the map at 320 px height; C scrolls horizontally inside its panel with a sticky first column |
| **Mobile, < 768** | Bottom tab bar (Dashboard, Map, Inventory, More). Status strip condenses to one line with a dot per subsystem; tap for details. Dashboard shows A only, as full-width cards; map, heat table and events are one tap away. Tables turn into stacked key–value cards. Touch targets are at least 44×44. **Content starts within 120 px of the top** (F-14). |

## 9. Content and provenance language

- Provenance is said **once**, persistently: a `SCENARIO` badge in the status strip, plus a footer line. Remove repeated per-card "simulated / fictional" titles.
- Titles describe content, and the method goes in the meta line. Use "Decisions needed — rule-based ranking (method)", never "AI … NOT ML/LLM" (F-12).
- Recommendations are phrased as proposals ("Proposed: dispatch …"), consistent with "decision support only".
- Never show a figure without a unit, a time basis and a source.
