# Render: results as a file

`queryview render` runs a query and writes the results to one HTML file. It needs no
running QueryView, and the file opens in any browser, offline. An agent can use it to
show you a result inside a chat. For a page that reads live data, build a
[dashboard](./dashboard.md).

```bash
queryview render --connection sales --out result.html \
  --script "select region, sum(price) from orders group by region"
```

**The file holds the query results in plain text.** Publishing it shares every row in it,
also the ones past the first page.

| Option | |
|---|---|
| `--script` | Statements separated by `;`, as on the [Scripts page](./scripts.md). |
| `--connection` | A saved connection or an [environment one](./connect.md#environment-connections), by name. A [locked](./connect.md#locked-connections) one is refused. |
| `--database` | The database to run on; by default the connection's. |
| `--out` | The file to write. An existing one is replaced. |

Everything runs read-only, so a statement that writes fails. The script stops at the first
failed statement: the file shows the error there, and the command exits with 1.

## The page

- The file shows each statement above its rows, its status or its error.
  <!-- req: render, script, grid -->
- A statement's first 1,000 rows are in the file; **Next**, a sort under **Fields** and the
  column picks work on those. <!-- req: render, script, paging -->
- A sort puts numbers in number order and empty values last.
  <!-- req: render, script, sort -->
- The file works the same inside a frame of another page, as where a chat shows it.
  <!-- req: render, script, embedded -->
- **Download CSV** saves the rows on screen. <!-- req: render, script, csv -->
- Neo4j nodes and relationships show as a [graph](./graph.md), a table, or both **Side by
  side**. <!-- req: render, script, graph -->
