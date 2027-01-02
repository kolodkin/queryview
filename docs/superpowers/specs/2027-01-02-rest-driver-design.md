# REST API connections

**Status:** approved 2027-01-02, not built. Rule 4 under [Rows](#rows) was added while planning.

## Intent

Browse a REST API in QueryView the way you browse a database: **each GET endpoint is a
table**. In the Explorer you pick an endpoint and fill in its parameters; there is no query
to write.

**Goals**

- Connect with one URL when the API publishes an OpenAPI schema.
- Connect with a base URL and a typed list of endpoints when it does not.
- Use the same endpoint in the Explorer, dashboards, scripts and the MCP tools.

**Non-goals for the first version**

- Joins, `GROUP BY` or any SQL over the rows.
- Writing: only GET is sent, from anywhere, whatever **Read-only** says.
- APIs that page by cursor: they show their first page (see [Paging](#paging)).
- API keys sent in the URL, and endpoints that require a header parameter.
- `queryview render --explorer` on a REST connection: refused with a one-line message.
  Rendering a script works.

**It has failed if** rows are silently missing, a nested list passes for the endpoint's own
rows, or a secret reaches a host the user did not choose.

## What you see

### Connect

One connection type, **REST API**. Fill in one of the two:

| Field | With a schema | Without |
| --- | --- | --- |
| **Schema URL** | the OpenAPI document | blank |
| **Base URL** | blank: the schema names it | the API's address |
| **Endpoints** | hidden | one path a line |

**Header**, **Secret**, **Token URL**, **Client ID**, **Scope** and **Audience** work as on a
GraphQL connection.

```
Endpoints   /breweries?page=$page&per_page=$limit
            /breweries/random
```

### Explorer

```
+-- Endpoints -------+  +-- /v4/articles/ ------------- Limit [100] < Next > --+
| [Filter 7...     ] |  | search [nasa     ] x  ordering [-published_at v] x   |
| /v4/articles/    * |  | [+ Add parameter]  [Run]                             |
| /v4/articles/{id}/ |  | GET /v4/articles/?search=nasa&orde...  [Copy]        |
| /v4/blogs/         |  | id    | title          | news_site | published_at    |
+--------------------+  +------------------------------------------------------+
```

- The sidebar lists the endpoints, sorted by path, with no counts or sizes.
- An endpoint with no required parameter loads when picked. One with required parameters shows
  them empty and loads on **Run**.
- **+ Add parameter** lists the optional ones, with a filter and each one's type. A parameter
  with allowed values is a dropdown.
- Without a schema, **+ Add parameter** adds an empty name and value. A `{name}` in a typed
  path is a required parameter.
- Paging parameters are not offered: **Limit**, **Previous** and **Next** fill them.
- **Copy** copies the request, for a dashboard or a script.
- There is no **Order by** and no `where`: both would act on one page only. Use the API's own
  parameters.
- The address bar keeps the filled-in parameters, so a reload or a link returns to them.

## The request line

Every part of QueryView that stores or runs text stores and runs this:

```
GET /v4/articles/?search=nasa&limit=$limit&offset=$offset
```

- The path is added to the base URL. A full URL, a path starting `//`, and a `..` segment are
  refused before anything is sent.
- Any method but GET is refused, in scripts too.
- A parameter whose whole value is `$limit`, `$offset` or `$page` is a paging variable. A `$`
  anywhere else is text, so OData's `$top=10` still works.
- Values are percent-encoded. In a dashboard, a `{param}` is substituted percent-encoded and
  unquoted, so a value cannot add a parameter or a path segment.
- A `{name}` still there when the request runs is an error naming it.
- In a script, `;` ends a request and a line starting `#` is a comment. Quotes mean nothing.

## Schema

- OpenAPI 3.0 and 3.1, and Swagger 2.0, as JSON or YAML.
- The base URL is the schema's first server, resolved against the schema's own URL. With none
  named, it is the schema's host.
- Listed: every GET endpoint whose success answer is JSON or is not described. Left out: one
  that requires a header or cookie parameter.
- Only references inside the document are followed.
- A list parameter is typed as comma-separated values and sent the way the schema says
  (repeated, or joined).
- A schema over 20 MB is refused. GitHub's, the largest tried, is 15 MB.
- The endpoint list is kept in process memory for 10 minutes per schema URL and credentials, so
  opening the Explorer does not download it each time. Connecting reads it afresh.

## Rows

The rows are found in the answer, never taken from the schema, so both kinds of connection
behave alike.

1. A list of objects at the top level: a row each.
2. An object with a top-level `id`: one row.
3. Otherwise, the GraphQL driver's search: the first list of objects, outermost first.
4. No list of objects, but an empty list in an answer that counts or pages (a key naming a
   count, total, offset, limit, page, `next` or `has_more`, or a `FeatureCollection`): no rows.
5. Otherwise one row; a top-level list goes in a single `value` column. An empty top-level list
   is no rows.

Nested values, column order and column types follow the GraphQL driver.

**Why rule 2:** the GraphQL search alone is wrong on a single item. `/v4/articles/{id}/` came
back as its authors, a PokeAPI pokemon as its abilities and a DummyJSON product as its reviews.
No list answer tried has a top-level `id`.

**Why rule 4:** a search with no match answers `{"count": 0, "results": []}`, which would
otherwise show as one row. Five of five such answers tried did.

**Known limits:** a single item without an `id` can still show a nested list: a Crossref work
does. World Bank's `[info, rows]` is one row. The fix, if it matters, is a suffix naming where
the rows are (`-> message`), left out until someone needs it.

## Paging

| The request has | Page | **Next** |
| --- | --- | --- |
| `$page` | the API pages, by number from 1 | the next number |
| `$offset` | the API pages, by rows skipped | skips the rows that arrived |
| neither | fetched whole, cut in QueryView | the next cut |

- With a schema, paging variables are filled in from parameter names: `page`; `offset`, `skip`
  or `start`; and for size `limit`, `per_page`, `page_size`, `size` or `rows`, ignoring case
  and underscores.
- **Limit** opens at the endpoint's stated maximum when that is under 100.
- **Next** after `$offset` counts arrived rows because an API may cap the page without saying
  so: Spaceflight News answers 1,000 with 500, and skipping 1,000 would lose the rest.
- An endpoint with a cursor parameter and no `$page` or `$offset` shows its first page. **Next**
  is off, with the note "This API pages by cursor: only the first page shows".

## Secrets

- A secret goes only to the base URL's host, and to the **Token URL** for OAuth.
- It is sent with the schema download only when the schema is on that same host.
- When the schema names an API on another host and the connection has a secret or a Token URL,
  connecting stops with "The schema points to `https://api.example.internal`. Enter it as Base
  URL to send your secret there." Without credentials, the schema URL is always enough.
- Redirects are not followed; the error names the new address.

**Why ask:** the schema is a file someone else can change, and it would otherwise decide where
the secret goes. GitHub is the common case: its schema is not on the API's host.

## Errors

- A status outside 200-299 reads `HTTP <status>:` and the first 200 characters; a 429 adds when
  to try again, if the API says.
- An answer that is not JSON, or is over 20 MB, is an error saying so.
- A bad schema fails the connect with its reason, and nothing is saved.
- Connecting without a schema fetches the first endpoint that has no required parameter. With
  none, it checks only that the host answers.

## How it is built

- `drivers/rest.py`: the request line, paging and the driver methods.
- `drivers/openapi.py`: a schema document in, a list of endpoints out. No network.
- The OAuth token, the capped download, and the row search move out of `graphql.py` into
  `drivers/http_api.py`, used by both. GraphQL behavior does not change.
- A table in the list may carry `params`: name, place (path or query), type, required, allowed
  values. Only REST sets it, and the Explorer shows the form when it is there. GitHub's 675
  endpoints come to about 260 KB, 12 KB compressed.
- The Explorer builds the request line from the form. For REST it skips the separate describe
  request and takes the columns from the rows, so a rate-limited API is asked once.
- `Dialect` gains a flag for percent-encoded substitution; the script splitter gains a `rest`
  dialect, in Python and TypeScript, with cases in `split_cases.json`.
- No new dependency: `httpx` and `pyyaml` are there already.
- `add_connection` accepts `rest`, so an agent can add one.

## Testing

- A local mock API, like `graphql_mock.py`, serves a schema, page and offset paging, a capped
  page size, single items, a 429 and a redirect. No test calls a public API.
- Small invented schemas cover OpenAPI 3.0, 3.1 and Swagger 2.0.
- One browser journey for each kind of connection: connect, filter, page.
- Secrets, each proved by what the mock received: none sent to another host, on a redirect, or
  with a schema on another host.

Docs to add when built: REST sections in the connect, explorer, query and scripts guides, and
`docs/specs/rest.md`.

## Demo movies

Development ends with one movie for each supported kind, recorded with the
`devpowers:demo-recorder` skill against a live public API that needs no key. The work is not
done until all four play through.

| Kind | Public API | You enter | The movie shows |
| --- | --- | --- | --- |
| OpenAPI 3.0 | Spaceflight News | `https://api.spaceflightnewsapi.net/v4/schema/?format=json` | search articles, pick an `ordering`, **Next**; then one article by `id` |
| OpenAPI 3.1, YAML | PokeAPI | `https://raw.githubusercontent.com/PokeAPI/pokeapi/master/openapi.yml` | list pokemon, **Next**; then one pokemon by `id` |
| Swagger 2.0 | Crossref | `https://api.crossref.org/swagger-docs` | search `/journals` with `query`, **Next** |
| No schema | Open Brewery DB | base `https://api.openbrewerydb.org/v1`, endpoint `/breweries?page=$page&per_page=$limit` | add `by_state` by hand, **Next** |

- Each runs 20-45 seconds: connect, pick an endpoint, fill in a parameter, page. The Spaceflight
  News one also copies the request into a dashboard.
- They run the real app on real answers, nothing mocked. They are a check by eye, not a test:
  CI never depends on a public API.
- **Documented:** the connect guide gets a "Public APIs to try" table with these four
  connections, so a reader can repeat each movie.
- Scenarios and MP4s stay in `/demo/`, which git ignores, as with earlier demos. The movies are
  handed over for the pull request.

## Approaches

| Approach | For | Against |
| --- | --- | --- |
| **One driver, parameter form over a request line (chosen)** | small; both kinds of API share everything after the endpoint list; filters are the API's own, so rows are not silently partial | no joins or grouping |
| SQL over fetched rows, in DuckDB | joins and grouping | wrong totals unless every page is fetched: 457,000 rows on NVD, 3.9 billion on GBIF |
| Separate OpenAPI and plain REST drivers | each form simpler | two drivers that differ only in where the endpoint list comes from |

Decided by the user: endpoints as tables, parameters instead of a query, both kinds of API in
the first version, the schema URL alone for OpenAPI, and a movie for each kind.

## Evidence

Checked on 2027-01-02 against public APIs.

- Seven schemas (Spaceflight News, PokeAPI, Stripe, GitHub, weather.gov, Crossref, Petstore)
  each give a base URL from the schema URL alone.
- The row search found the right list in 12 of 13 list answers, once top-level lists were
  wrapped. The `id` rule was tried on single items from five APIs.
- Cursor paging is most of Stripe (79 of its 80 list endpoints) and rare in the others.
- Not tried: any API that needs sign-in, and live GitHub or Stripe data.
