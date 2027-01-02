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
| `--explorer` | In place of `--script`: an [Explorer page](#an-explorer-page), by its URL. |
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
- **Next** is disabled on the last page, as **Previous** is on the first.
  <!-- req: render, script, last page -->
- A sort puts numbers in number order and empty values last.
  <!-- req: render, script, sort -->
- The file works the same inside a frame of another page, as where a chat shows it.
  <!-- req: render, script, embedded -->
- **Download CSV** saves the rows on screen. <!-- req: render, script, csv -->
- Neo4j nodes and relationships show as a [graph](./graph.md), a table, or both **Side by
  side**. <!-- req: render, script, graph -->

Where the surrounding page blocks downloads, as a claude.ai artifact does, **Download CSV**
does nothing: open the file itself.

## An Explorer page

`--explorer` takes the [Explorer's](./explorer.md) URL, or only the part after its `?`:

```bash
queryview render --out books.html \
  --explorer "table=books&connection=sales&where=price > 10&order=price:desc&field=title&field=price"
```

- The file shows the table's first 1,000 rows under the URL's `where`, in its `order`
  (`column:asc` or `column:desc`), with only its `field` columns.
  <!-- req: render, explorer, rows -->
- A GraphQL field gives one page of at most 100 rows, and takes no `where`.
  <!-- req: render, explorer, graphql -->
- `--explorer` does not work on a REST connection: render a script.
  <!-- req: render, explorer, rest -->
- On Postgres, MySQL and SQLite, **Linked rows** follows for a table that foreign keys
  link: the first 50 of those rows, each with up to 20 linked rows, as a
  [graph](./explorer.md#rows-as-a-graph). <!-- req: render, explorer, linked -->

`order` and `field` can repeat. `connection` and `db` stand in for the two options, which win
when both are given. A `where` you type yourself needs its `&`, `+`, `%` and `#` URL-encoded.
Clicking a node fetches nothing more.

**Read the `where` in a URL someone sent you first.** It runs at once, while the Explorer
[waits for Enter](./session.md#links-carry-the-connection).

**Linked rows** holds every column of its rows, also those `field` leaves out.
