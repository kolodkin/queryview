# Docs

- `docs/` is the doc of record: what the app does today. Before adding or
  editing a page, load the project `vmodel` skill.
- Two folders, a topic having the same page name in both:
  - `docs/user_guide/`: the requirements, one page per feature, a guide to what you can see and
    do; published from `README.md`.
  - `docs/specs/`: architecture and design together: topology, data model, wire contracts, security model,
    and how components work together inside the system.
- A page holds one layer's content; a spec page may mix architecture and design. A statement a test proves
  is a full sentence, bullet or table row with its tags in a hidden marker,
  `<!-- req: … -->`. The project `vmodel` skill says how.
- **A page splits late.** Each split moves the statements its tests name.
  - Start with one page per topic.
  - What a user sees gets its own guide page as soon as there is something to
    publish: it has another reader.
  - Architecture and design stay on one spec page. Split a page past about 500
    lines, or when its sections no longer fit its title.
- The viewer server (`queryview-server`) follows the same layers. Its docs
  never go in an app page; an app page only links in.
- A new guide page joins the `README.md` docs list; any other new page joins
  `CONTRIBUTING.md`.
- **A design is written before it is built**, as
  `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` (the
  `superpowers:brainstorming` shape), and the user reads it first. Never into
  `future.md`: that page holds proposals nobody is building yet.
- **Remove superpowers plans and designs once implemented.** Files under
  `docs/superpowers/plans/` and `docs/superpowers/specs/` exist only while the
  work is pending; when a plan ships, delete its plan and spec in the same
  change and fix any links that pointed at them.
