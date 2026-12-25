# Graph results — Neo4j nodes and relationships

A Neo4j page holding nodes, relationships or paths is shown as a graph and a
table of its nodes and relationships, in the [dashboard](./dashboard.md)
widget, the [Explorer](./explorer.md#neo4j-labels) and
[Scripts](./scripts.md). How the query runs is in
[query.md](./query.md#cypher-on-neo4j); how graph values arrive in the rows is
in [neo4j.md](../architecture/neo4j.md).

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

- **graph, view, opens:** the widget opens such a page on **Graph**.
- **graph, view, once:** the graph draws every distinct node and relationship of the
  page once, wherever it sits.
- **graph, view, caption:** a node is captioned with its `name`, else its `title`, else
  its first property, else its label.
- **graph, view, stand-in:** a relationship whose end is not in the page gets a
  small grey node there.
- **graph, view, move:** drag a node to move it, the background to pan; scroll to
  zoom (see [Zoom and fit](#zoom-and-fit)).
- **graph, view, hidden:** a widget in a hidden part of the page draws its graph when
  it is shown.
- **graph, view, snapshot:** a [snapshot](./dashboard.md#snapshot) keeps the graph as an
  image, with what was picked.
- **graph, view, page:** the graph is the current page: **Limit**, **Previous** and
  **Next** page the query.
- **graph, table, rows:** **Table** has a row per node (its **labels**, then its
  properties) and a row per relationship (**type**, **from**, **to**, then its
  properties).
- **graph, table, side by side:** **Side by side** puts the table on the left and the
  graph on the right.
- **graph, table, as returned:** **Rows** is the result as returned, a column per
  `RETURN` item.
- **graph, table, alone:** rows without a node or relationship get the table alone: no
  toggle, no chips.
- **graph, pick, details:** clicking a node or a relationship lists its labels (or type
  and two ends) and its properties underneath.
- **graph, pick, both:** what is picked in the graph is picked in the table, and the
  other way round, also after a change of view.
- **graph, pick, clear:** clicking the graph's background clears the pick.
- **graph, explorer:** the [Explorer](./explorer.md#neo4j-labels) and
  [Scripts](./scripts.md) open a graph page **Side by side**, with no **Rows**.

A node is a circle colored by its first label that not every drawn node has, so a
`Node` label they all carry is passed over; a relationship is an arrow labelled
with its type. The view and the chip last across pages. **Order by** and
**Download CSV** act on the rows as returned, in every view; **Fields** picks the
columns of **Rows**. An Explorer label page draws a picked node's neighbourhood
instead; see [A node's neighbourhood](#a-nodes-neighbourhood). So does a
[Postgres, MySQL or SQLite table page](./explorer.md#rows-as-a-graph), whose nodes
are rows.

## Zoom and fit

- **graph, zoom, fit:** **Fit**, at the graph's top right, brings the whole drawing back
  into view, never larger than its natural size.

Captions keep their size on screen at any zoom. Relationship labels hide below 60%
zoom, where they would cover each other.

## Travelling the graph

A page can hold a thousand nodes. The graph and the table show one part of it
at a time, the same part, and clicking moves through the rest:

- **graph, chips, listed:** chips above the panes list **All**, each label and each
  relationship type, each with its count.
- **graph, chips, table:** the table lists only the picked chip's nodes or
  relationships, with their own columns.
- **graph, chips, graph:** the graph draws the picked chip first, then its neighbours
  on the page.
- **graph, chips, opening:** the page opens on **All** when its nodes fit under 300,
  otherwise on its first label.
- **graph, chips, next page:** a chip the next page lacks gives way to the opening
  chip.
- **graph, travel, cap:** at most 300 nodes are drawn.
- **graph, travel, note:** a note under the graph says what is shown: `QvPerson 212 ·
  neighbours 88 of 1,950`, or `QvPerson 300 of 412 nodes`.
- **graph, travel, click:** clicking a node adds its neighbours on the page, past
  300, and switches the chip to the node's first label (**All** stays).
- **graph, travel, rows:** past 300 nodes they are set out in rows, not placed by
  their relationships.
- **graph, travel, table pick:** a row picked in the table is drawn too, when the graph
  left it out.
- **graph, travel, stand-in:** clicking a grey node adds nothing.

Clicked nodes stay until you pick a chip or the page changes. Which nodes are
drawn first is in [neo4j.md](../architecture/neo4j.md#the-graph).

**Why:** everything comes from the page already fetched, so it works for any
Cypher and costs the server nothing; past the page, page or change the query.
300 is where placing nodes by their relationships stops being quick.

## A node's neighbourhood

An Explorer label page lists one label's nodes and no relationships, so its
graph starts empty and is drawn around the nodes you pick:

- **graph, neighbourhood, empty:** the graph is empty until you pick a row, and there
  are no chips.
- **graph, neighbourhood, pick:** picking a row draws that node, its relationships and
  the nodes at their other end.
- **graph, neighbourhood, loading:** while the fetch runs, the graph says **Loading…**.
- **graph, neighbourhood, replace:** picking another row draws it in place of what was
  drawn.
- **graph, neighbourhood, add:** clicking a drawn node adds that node's relationships
  the same way.
- **graph, neighbourhood, aggregate:** **Aggregate**, beside the view buttons and off by
  default, keeps what is drawn: each picked row adds its relationships.
- **graph, neighbourhood, cap:** a pick fetches up to 300 relationships, and with 300
  the note says there may be more.
- **graph, neighbourhood, clear:** the drawing clears when another label opens.
- **graph, neighbourhood, failed:** a fetch that fails shows its error under the graph;
  the table stays usable.

The drawing itself has no cap: past 300 nodes they are set out in rows. A new
page or connection clears it too.

**Why:** a label page holds no relationships, so drawing it alone draws
unlinked dots.
