# Travelling the graph — design

## Intent

A Neo4j page can hold 1,000 nodes or more. Drawing and listing all of them at
once is unreadable: past 300 nodes the graph is a grid of dots, and one table
mixes every label with a column for every property. The graph and its table
should show one part of the page at a time, tell the same story, and let the
user move through the rest by clicking.

Speed is not the problem: 1,000 nodes load in 0.4 s and draw in 0.5 s
(measured on Neo4j 2026.11, Explorer).

## Goals

- Pick one type at a time with chips: **All** and every label and
  relationship type on the page, each with its count. The chips replace the
  **Node type** drop-down everywhere (dashboard widget, Explorer, Scripts).
- Opening chip: **All** when the page fits under the cap, otherwise the first
  type in result order.
- The table lists only the picked type, with only its own columns. Clicking a
  node in the graph switches the table to its type and highlights its row.
- The graph draws the picked type first (a relationship type draws its
  relationships and their two ends), then fills with neighbours up to 300
  nodes, those linked to the most picked nodes first. If the picked type
  alone passes 300, the first 300 in result order are drawn and no
  neighbours.
- A line under the graph says what is shown:
  `QvPerson 412 · neighbours 88 of 1,950`.
- Clicking a node adds its own neighbours on the page, past the cap. They stay
  until another chip is picked or the page changes.

## Non-goals

- Fetching neighbours beyond the page (no extra Cypher).
- A user-set cap.
- Remembering the picked chip across sessions.

## Anti-goals

- The graph and the table showing different things.
- A click that loses the node clicked.

## Approaches

1. **In the browser, from the page** (picked). One pure function chooses what
   to draw; works for any Cypher in every view, costs the server nothing.
2. **Fetch neighbours from Neo4j.** Sees beyond the page, but adds queries,
   needs a connection the dashboard widget doesn't hold, and only fits the
   Explorer. Rejected.
3. **Collapse neighbours into `+N` badges.** Small graph, nothing dropped, but
   every outward link needs a click. Rejected by the user in favour of 1.

## Decided

- The cap is a fixed 300, where the layout already switches to the grid
  (my call).
- Chips replace the **Node type** drop-down (my call).
- **All** opens a page that fits under the cap (my call).

## Documentation

The whole strategy is stated once, in `docs/user_guide/graph.md`, section
**Travelling the graph**. That page also takes over "Graph results" from
`dashboard.md`; the dashboard, Explorer, Scripts and Query pages link to it and
repeat none of it.

## Left to the builder

- The function's name and where in `core/graph/` it lives.
- Chip styling, reusing `ViewButtons`' look.
