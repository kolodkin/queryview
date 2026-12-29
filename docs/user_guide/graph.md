# Graph results — Neo4j nodes and relationships

A Neo4j page holding nodes, relationships or paths is shown as a graph and a
table of its nodes and relationships, in the [dashboard](./dashboard.md)
widget, the [Explorer](./explorer.md#neo4j-labels) and
[Scripts](./scripts.md). How the query runs is in
[query.md](./query.md#cypher-on-neo4j); how graph values arrive in the rows is
in [neo4j.md](../architecture/neo4j.md).

## Graph results

<!-- req: graph-view -->
When the page of rows holds a node, a relationship or a path (a
[Neo4j](./query.md#cypher-on-neo4j) result), the dashboard widget shows the
same nodes and relationships as a graph, as a table, or as both side by side,
and opens on the graph:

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

- **Graph** draws every distinct node and relationship of the page once,
  wherever it sits: in a cell, a list or a path.
  - A node is a circle colored by its first label that not every drawn node
    has (so a `Node` label they all carry is passed over), and captioned with
    its `name`, else its `title`, else its first property, else its label.
    <!-- req: legend -->
    A legend under **Fit**, at the top right, names the label of each color.
  - A relationship is an arrow labelled with its type. One whose end is not
    in the page gets a small grey node there.
  - Drag a node to move it, the background to pan; scroll to zoom. See
    [Zoom and fit](#zoom-and-fit).
  - At most 300 nodes are drawn and placed by their relationships; past
    that, as when clicks add more, they are set out in rows.
  - A widget in a hidden part of the page draws its graph when it is shown.
- **Table** lists the picked chip: a row per node (its **labels**, then
  a column per property those nodes have) or a row per relationship
  (**type**, **from**, **to**, then its properties); **All** lists both.
- **Side by side** puts the table on the left and the graph on the right.
- **Rows** is the result as returned, a column per `RETURN` item.
- **Click** a node or a relationship, drawn or as a table row, to pick it: it
  is outlined in the graph, highlighted in the table, and its labels (or type
  and two ends) and properties are listed underneath. It stays picked when you
  change view; click the graph's background to clear.
- The chips above the panes pick what both show; see
  [Travelling the graph](#travelling-the-graph).
- The view and the chip last across pages; a chip the next page lacks falls
  back to the opening chip.
- **Limit**, **Offset**, **Previous** and **Next** page the query: the
  graph is the current page. **Order by** and **Download CSV** act on the rows
  as returned, in every view; **Fields** picks the columns of **Rows**.
- Rows without a node or relationship get the table alone: no toggle, no
  chips.

The Explorer and Scripts show a graph page the same way, opening
**Side by side**, with **Table**, **Graph** and **Side by side** and no
**Rows**. An Explorer label page draws a picked node's neighbourhood instead;
see [A node's neighbourhood](#a-nodes-neighbourhood). So does a
[Postgres, MySQL or SQLite table page](./explorer.md#rows-as-a-graph), whose nodes are
rows.

## Zoom and fit

<!-- req: zoom-fit -->
- **Fit**, at the graph's top right, brings the whole drawing back into view,
  never larger than its natural size.
- Captions keep their size on screen at any zoom. Relationship labels hide
  below 60% zoom, where they would cover each other.

## Travelling the graph

<!-- req: travel -->
A page can hold a thousand nodes. The graph and the table show one part of it
at a time, the same part, and clicking moves through the rest:

- **Chips** above the panes: **All**, then each label, then each relationship
  type, in the order the page first holds them, each with its count. **All**
  counts every node and relationship.
- The page opens on **All** when its nodes fit under 300, otherwise on its
  first label (its first relationship type when it holds no label).
- The **table** lists only the picked chip's nodes or relationships, with
  their own columns.
- The **graph** draws the picked chip first: a label's nodes, or a
  relationship type's relationships and their two ends. It then adds their
  neighbours on the page, those linked to the most picked nodes first, up to
  300 nodes, and draws every relationship between the nodes drawn. A chip
  with more than 300 nodes draws its first 300 and no neighbours.
- A **note** under the graph says what is shown:
  `QvPerson 212 · neighbours 88 of 1,950`, or `QvPerson 300 of 412 nodes`
  (for a relationship type, the nodes at its ends).
- **Clicking a node** in the graph adds its neighbours on the page, past
  300, and switches the chip to the node's first label (from **All** it
  stays on **All**). Clicked nodes stay until you pick a chip or the page
  changes. A grey node, an end the page lacks, adds nothing.
- A row **picked in the table** is drawn too, when the graph left it out: a
  node, or a relationship with its two ends.

**Why:** everything comes from the page already fetched, so it works for any
Cypher and costs the server nothing; past the page, page or change the query.
300 is where placing nodes by their relationships stops being quick.

## A node's neighbourhood

<!-- req: neighbourhood -->
An Explorer label page lists one label's nodes and no relationships, so its
graph starts empty and is drawn around the nodes you pick:

- The graph is empty until you pick a row; there are no chips.
- **Picking a row** draws that node, its relationships and the nodes at their
  other end, fetched from Neo4j, in place of what was drawn: up to 300
  relationships, and with 300 the note says there may be more. While the fetch
  runs, the graph says **Loading…**.
- **Clicking a drawn node** adds that node's relationships the same way. The
  drawing itself has no cap: past 300 nodes they are set out in rows, as in
  [Graph results](#graph-results).
- The drawing clears when the label, the page or the connection changes.
- A fetch that fails shows its error under the graph; the table stays usable.

<!-- req: aggregate -->
**Aggregate**, beside the view buttons and off by default, keeps what is
drawn: each picked row adds its relationships, as a clicked node does.

**Why:** a label page holds no relationships, so drawing it alone draws
unlinked dots.
