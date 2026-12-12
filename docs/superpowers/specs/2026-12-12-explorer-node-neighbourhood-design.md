# Explorer: a node's neighbourhood — design

## Intent

A Neo4j label page in the Explorer holds nodes of one label and no relationships, so
its graph is a grid of unlinked dots that repeats the table. The graph should answer
"what is this node connected to?" instead.

## The flow (decided with the user)

- Picking a label shows its table. The graph pane is empty until a row is picked.
- Picking a row draws that node, all its relationships and the nodes at their other
  end, fetched from Neo4j, capped at 300 relationships.
- Clicking a node in that graph adds its relationships and their ends to the drawing:
  the graph grows as you walk out (the travel cap still applies to what is drawn).
- In **Side by side**, the table is on the left and the graph on the right, in every
  view that has it (Explorer, Scripts, queries, the dashboard widget).

## Non-goals

- Scripts and query results are unchanged apart from the side-by-side order: their
  rows already hold relationships.
- No backend change and no new endpoint.

## Approaches

- **A (picked): the Explorer asks Neo4j per click.** One Cypher query through the
  existing `/api/db/query`, the node id passed as a `{id:literal}` parameter (quoted
  as dashboard parameters are), the answer merged into the graph the Explorer holds.
- B: a new "neighbours of a node" endpoint: cleaner, but a route, driver method and API
  docs for one view.
- C: fetch every relationship of the label page up front: no wait per click, but a
  well-connected page pulls thousands of relationships, and the graph would not start
  empty.

## Builder's calls

- The query, roughly: `MATCH (n) WHERE elementId(n) = {id:literal} OPTIONAL MATCH
  (n)-[r]-(m) RETURN n, r, m` with limit 300; a node with more shows the first 300 and
  the note says so.
- The fetch lives in the Explorer (`src/core` never fetches); the graph code gets a
  hook for "a node was clicked, here is more graph".
- The label page's chips go: on one label they only repeat the table.
- A fetch that fails shows the error under the graph; the table stays usable.
- Doc of record: `docs/user_guide/graph.md` (the flow) and `explorer.md` (one line and
  a link), with e2e tests in `e2e/neo4j.spec.ts`.
