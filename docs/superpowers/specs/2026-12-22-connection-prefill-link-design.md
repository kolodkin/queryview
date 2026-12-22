# A connection link the agent prefills

## Intent

An agent that knows a database's host, port and user can only add it today
through `add_connection` / `new_connection`, which take the password as an
argument: the user has to paste it into the chat. Those tools stay for files
and throwaway credentials.

For a real password, the agent instead hands over a link. It opens the
new-connection form with everything filled in but the password; the user types
it and presses **Connect**. The password goes from the browser to QueryView
and never through the agent.

## Goals

- A link opens the Connect page's form for one driver, prefilled, with the
  cursor in **Password**.
- An MCP tool builds that link from the same arguments `add_connection` takes,
  minus the password.
- The connection is the user's own: saved, no `agent` badge. The agent then
  uses it by name, found through `list_connections`.

## Non-goals

- No link to edit a saved connection.
- No **Session only** in the link; the user can still tick it.
- `add_connection` and `new_connection` are unchanged.
- The link is not tied to an agent tab or session.

## Anti-goals

- A password never travels in the link, the tool's arguments or its reply.
- The link never submits the form: nothing connects or saves until the user
  presses **Connect** or **Test connection**.
- The prefill does not survive in the URL or in the session's remembered page.

## Constraints

- `connection`, `db` and `session` already mean something in a URL
  (`frontend/src/app/App.tsx`, `frontend/src/app/session.ts`); the link uses
  none of them.
- Every URL is written to the session as its last page, so the form must strip
  the link's parameters once it has read them, as `?session=` strips itself.
- The link names a host the user will send a password to, and anyone can
  write one. The form shows **Host** in full and editable, which is the
  check; see "Left to the builder" for the note that makes it visible.

## Approaches

1. **A link into the existing form (picked).** `/connect?new=<type>&…` fills
   the form the user already knows. One pure parser, one effect in
   `ConnectView`, one tool that only builds a URL. Works hand-typed or from a
   README too.
2. **A password prompt on the agent's tab.** `new_connection` without a
   password creates the tab and the tab asks for it. The password would have
   to reach a session connection the agent owns, and the tab, its pending
   state and its one-minute wait all need new handling. More code for a
   connection the user cannot keep.
3. **MCP elicitation.** The server asks the client for the password. Client
   support is uneven and the value passes through the client. Dropped.

The user picked 1, with the agent finding the result by name.

## Design

### The link

```
/connect?new=postgres&name=sales-pg&host=db.example.internal&port=5432
        &username=report_ro&database=sales_reporting&read_only=true
```

- `new` is the driver type and opens its form. An unknown type opens the
  cards as usual.
- Every other parameter that matches one of the driver's non-password form
  fields (`frontend/src/app/drivers.ts`) fills that field. A field the link
  leaves out keeps its default. `password` and unknown keys are ignored.
- `read_only=true` ticks **Read-only**.
- All fields stay editable. The first password field has the focus; a driver
  without one (DuckDB, SQLite) keeps the usual focus.
- Once read, the URL is replaced with `/connect`. A reload shows the cards.
- A tab already on a connection shows the form all the same; **Connect**
  switches it, as the form does today.

### The tool

```
connection_link(type, name, config) -> {"ok": True, "url": "<origin>/connect?new=…"}
```

- `type` and `config` as `add_connection`'s, without `password`.
- Refused with `{"ok": False, "message"}`: an unknown `type`, or a `config`
  holding `password` ("the user types it in the form").
- It reads and writes nothing: no session, no check that the name is free or
  the host answers. The form reports those when the user connects.
- Its description tells the agent to open the link or hand it over, then find
  the connection with `list_connections`.

### Docs and tests

| Layer | Statement | Test |
|---|---|---|
| User | `docs/user_guide/connect.md`, a "Prefilled link" section, `<!-- req: prefill-link -->`; one line in `docs/user_guide/mcp.md` linking to it | `e2e/`: open a link, see the fields filled, password focused and the URL back to `/connect`; type the password, connect |
| Architecture | `docs/architecture/mcp.md`, `connection_link` under Connections, own `req` | `backend/queryview/test_mcp_connections.py`: the URL built, a `password` refused, an unknown type refused |
| Implementation | the parser's leading comment | its `.test.ts`: fields picked per driver, `password` and unknown keys dropped |

`CHANGELOG.md` gets an **Added** line under Unreleased.

## Left to the builder

- The parser's name and file, and how `ConnectView` takes its result.
- Whether a prefilled form carries a one-line note ("Filled in from a link:
  check the host before typing a password"). Recommended, since the host is
  where the password goes.
- The e2e file: the nearest existing Connect spec.
