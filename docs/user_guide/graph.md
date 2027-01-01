# Graph results — Neo4j nodes and relationships

A Neo4j page holding nodes, relationships or paths is shown as a graph and a
table of its nodes and relationships, in the [dashboard](./dashboard.md)
widget, the [Explorer](./explorer.md#neo4j-labels) and
[Scripts](./scripts.md). How the query runs is in
[query.md](./query.md#cypher-on-neo4j); how graph values arrive in the rows is
in [specs/neo4j.md](../specs/neo4j.md).

## Graph results

When the page of rows holds a node, a relationship or a path (a
[Neo4j](./query.md#cypher-on-neo4j) result), the dashboard widget shows the
same nodes and relationships as a graph, as a table, or as both side by side:

```
+----------------------------------------------------------------------+
| [Graph|Table|Side by side|Rows]  Fields  Limit  < >  CSV             |
| [All 9] [QvPerson 3] [QvCompany 2] [KNOWS 2] [WORKS_AT 2]            |
+----------------------------------+-----------------------------------+
| labels    name            age    |                                   |
| QvPerson  Ada             34     |   (Ada) ---KNOWS---> (Ben)        |
| QvPerson  Ben             41     |     |                  |          |
| QvCompany Northwind Labs         |  WORKS_AT           WORKS_AT      |
+----------------------------------+     |                  |          |
| type      from  to               |     +> (Northwind Labs) <+        |
| KNOWS     Ada   Ben              |                                   |
+----------------------------------+-----------------------------------+
| QvPerson  Ada                                                        |
| name  Ada                                                            |
| age   34                                                             |
+----------------------------------------------------------------------+
```

- The widget opens a page holding nodes or relationships on **Graph**.
  <!-- req: graph, view, opens -->
- The graph draws every distinct node and relationship of the page once, wherever it
  sits. <!-- req: graph, view, once -->
- A node is captioned with its `name`, else its `title`, else its first property, else
  its label. <!-- req: graph, view, caption -->
- A relationship whose end is not in the page gets a small grey node there.
  <!-- req: graph, view, stand-in -->
- Drag a node to move it. <!-- req: graph, view, move -->
- When a click or a pick changes a drawing of up to 300 nodes, the nodes that remain
  stay where they are. <!-- req: graph, view, stay -->
- The drawing never blanks while it changes, and it glides when it must zoom out to show
  what came in. <!-- req: graph, view, steady -->
- **Rearrange**, beside **Fit**, lays out every drawn node afresh and fits the drawing
  into view. <!-- req: graph, view, rearrange -->
- Drag the background to pan the graph. <!-- req: graph, view, pan -->
- Click the graph, then scroll over it to zoom (see [Zoom and fit](#zoom-and-fit)).
  <!-- req: graph, view, scroll -->
- Scrolling over a graph you have not clicked, or after a click elsewhere, scrolls the
  page. <!-- req: graph, view, unfocused -->
- A page already scrolling does not stop to zoom a graph that moves under the pointer.
  <!-- req: graph, view, page scroll -->
- A widget in a hidden part of the page draws its graph when it is shown.
  <!-- req: graph, view, hidden -->
- A [snapshot](./dashboard.md#snapshot) keeps the graph as an image, with what was
  picked. <!-- req: graph, view, snapshot -->
- The graph draws the current page only: **Limit**, **Previous** and **Next** redraw it.
  <!-- req: graph, view, page -->
- **Table** has a row per node (its **labels**, then its properties) and a row per
  relationship (**type**, **from**, **to**, then its properties).
  <!-- req: graph, table, rows -->
- **Side by side** puts the table on the left and the graph on the right.
  <!-- req: graph, table, side by side -->
- **Rows** is the result as returned, a column per `RETURN` item.
  <!-- req: graph, table, as returned -->
- Rows without a node or relationship get the table alone: no toggle, no chips.
  <!-- req: graph, table, alone -->
- Clicking a node or a relationship lists its labels (or type and two ends) and its
  properties underneath. <!-- req: graph, pick, details -->
- What is picked in the graph is picked in the table, and the other way round, also
  after a change of view. <!-- req: graph, pick, both -->
- Clicking the graph's background clears the pick. <!-- req: graph, pick, clear -->
- The [Explorer](./explorer.md#neo4j-labels) and [Scripts](./scripts.md) open a graph
  page **Side by side**, with no **Rows**. <!-- req: graph, explorer -->

A node is a circle colored by its first label that not every drawn node has, so a
`Node` label they all carry is passed over; a relationship is an arrow labelled
with its type. The view and the chip last across pages. **Order by** and
**Download CSV** act on the rows as returned, in every view; **Fields** picks the
columns of **Rows**. An Explorer label page draws a picked node's neighbourhood
instead; see [A node's neighbourhood](#a-nodes-neighbourhood). So does a
[Postgres, MySQL or SQLite table page](./explorer.md#rows-as-a-graph), whose nodes
are rows.

A legend under **Fit**, at the graph's top right, names the label of each color.
Past eight labels the colors repeat; a node with no label is grey.
<!-- req: graph, legend -->

**Legend**, a switch above it and on by default, hides and shows the legend; its
setting lasts between **Table**, **Graph** and **Side by side**.
<!-- req: graph, legend, toggle -->

A name too long for the legend, at most 40% of the graph's width, is cut with `…` and
shown whole on hover. <!-- req: graph, legend, width -->

## Zoom and fit

- **Fit**, at the graph's top right, brings the whole drawing back into view, never
  larger than its natural size. <!-- req: graph, zoom, fit -->
- Opening a graph, **Fit** and **Rearrange** keep nodes clear of the buttons and the
  legend. <!-- req: graph, zoom, fit, clear -->
- Scrolling zooms by the distance scrolled, about 15% a mouse notch, the same on a
  trackpad. <!-- req: graph, zoom, speed -->

Captions keep their size on screen at any zoom. Relationship labels hide below 60%
zoom, where they would cover each other.

## Travelling the graph

A page can hold a thousand nodes. The graph and the table show one part of it
at a time, the same part, and clicking moves through the rest:

- Chips above the panes list **All**, each label and each relationship type, each with
  its count. <!-- req: graph, chips, listed -->
- The table lists only the picked chip's nodes or relationships, with their own columns.
  <!-- req: graph, chips, table -->
- The graph draws the picked chip first, then its neighbours on the page.
  <!-- req: graph, chips, graph -->
- The page opens on **All** when its nodes fit under 300, otherwise on its first label.
  <!-- req: graph, chips, opening -->
- A chip the next page lacks gives way to the opening chip.
  <!-- req: graph, chips, next page -->
- At most 300 nodes are drawn. <!-- req: graph, travel, cap -->
- A note under the graph says what is shown: `QvPerson 212 · neighbours 88 of 1,950`, or
  `QvPerson 300 of 412 nodes`. <!-- req: graph, travel, note -->
- Clicking a node adds its neighbours on the page, past 300, and switches the chip to
  the node's first label (**All** stays). <!-- req: graph, travel, click -->
- Past 300 nodes, the nodes are set out in rows, not placed by their relationships.
  <!-- req: graph, travel, rows -->
- A row picked in the table is drawn too, when the graph left it out.
  <!-- req: graph, travel, table pick -->
- Clicking a grey node adds nothing. <!-- req: graph, travel, stand-in -->

Clicked nodes stay until you pick a chip or the page changes. Which nodes are
drawn first is in [specs/neo4j.md](../specs/neo4j.md#the-graph).

**Why:** everything comes from the page already fetched, so it works for any
Cypher and costs the server nothing; past the page, page or change the query.
300 is where placing nodes by their relationships stops being quick.

## A node's neighbourhood

An Explorer label page lists one label's nodes and no relationships, so its
graph starts empty and is drawn around the nodes you pick:

- The graph is empty until you pick a row, and there are no chips.
  <!-- req: graph, neighbourhood, empty -->
- Picking a row draws that node, its relationships and the nodes at their other end.
  <!-- req: graph, neighbourhood, pick -->
- While the first fetch runs, the empty graph shows a spinner and **Loading…**.
  <!-- req: graph, neighbourhood, loading -->
- While a later one runs, the drawing stays, grayed out and not clickable, under a
  spinner. <!-- req: graph, neighbourhood, reload -->
- When picks overlap, the graph is ready once the newest is drawn.
  <!-- req: graph, neighbourhood, newest -->
- Picking another row or clicking a drawn node draws that node's neighbourhood in
  place of what was drawn.
  <!-- req: graph, neighbourhood, replace -->
- With **Aggregate view** on, clicking a drawn node adds that node's relationships.
  <!-- req: graph, neighbourhood, add -->
- With **Aggregate view**, beside the view buttons and off by default, picking
  another row adds its relationships instead of replacing the drawing.
  <!-- req: graph, neighbourhood, aggregate -->
- In the **Table** view **Aggregate view** is grayed out and cannot be switched; a
  pick there follows it as it was left. <!-- req: graph, neighbourhood, aggregate, table -->
- A label keeps its color for as long as its page is open, whatever is drawn.
  <!-- req: graph, neighbourhood, color -->
- A pick fetches up to 300 relationships, and with 300 the note says there may be more.
  <!-- req: graph, neighbourhood, cap -->
- The drawing clears when another label opens. <!-- req: graph, neighbourhood, clear -->
- A fetch that fails shows its error under the graph; the table stays usable and
  the drawing stays.
  <!-- req: graph, neighbourhood, failed -->

The drawing itself has no cap: past 300 nodes they are set out in rows. A new
page or connection clears it too.

**Why:** a label page holds no relationships, so drawing it alone draws
unlinked dots.
