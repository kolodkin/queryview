# Explorer Where box

**Why:** the Explorer sorts and hides columns but cannot narrow a table's rows.

**What:** a **Where** text box beside **Order by**, holding a condition in the
connection's language (`total > 100`; Cypher `n.source = 'inferred'`).

- Enter runs it from the first page, on the whole table; an empty box clears it.
  Paging, order and refresh keep it.
- A bad condition shows the database's error; the earlier rows stay.
- The URL carries it as `where=…`; picking another table drops it. A link's
  condition runs when the link opens, on the same read path as any browse query.
- Hidden on GraphQL. Dashboards and the pickers' widget are unchanged.

**How:** the page puts the condition into the browse query the server gave it
(`frontend/src/app/browseWhere.ts`); no API change.

**Approaches:** a text condition (picked: works on Neo4j, whose only field is
`n`), or column/operator/value chips (no syntax to know, but needs property
discovery and far more code).

**Left out:** autocomplete, saved filters.
