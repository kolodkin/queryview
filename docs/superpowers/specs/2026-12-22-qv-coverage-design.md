# `<qv-coverage>`: a built-in coverage cell

## Intent

Coverage dashboards repeat one cell: how many of the total are filled. Each
dashboard hand-writes the bar, the percentage, the rounding and the empty
state. `<qv-coverage>` draws it once, the same everywhere.

```
[=========---]  81.4%
        311 of 382
```

## Goals

- One tag, two forms that render the same cell:
  - values: `<qv-coverage value="{cell}" total="{row.concluded}">`, in a
    `<template column>` of `<qv-select-view>` or anywhere with literal numbers;
  - bound: `<qv-coverage query="totals" value-column="filled" total-column="total">`,
    row 1 of a dashboard query.
- The look: a rounded 128 x 14 px bar on a faint track, the percentage beside
  it (bold, one decimal), `<value> of <total>` underneath (small, muted,
  monospace, thousands separators), right-aligned.
- The rules:
  - the percentage rounds down, so `100.0%` only when value equals total;
  - above zero but under 0.1% shows `<0.1%`;
  - total 0 or null shows `empty-text` (default `no values`), no bar, no 0%;
  - value null counts as 0;
  - value above total: full bar, the real percentage, a console warning;
  - tooltip and `aria-label`: `311 of 382 (81.4%), 71 missing`.
- The bound form follows every re-run, like `data-qv-query` elements.
- The authoring guide and the `queryview` skill show one example of each form;
  the guide allows placeholders in `value` and `total`.

## Non-goals

No colour thresholds, sizes, labels or other options. No coverage across many
rows of a bound query: row 1 only.

## Approaches

1. **A widget beside `<qv-param>` (picked).** `defineWidget('qv-coverage', …)`
   in `frontend/src/widgets.tsx`: the existing shadow root, stylesheet, theme
   and snapshot path. A cell template's HTML is set with `innerHTML` inside the
   table's shadow root, where a custom element upgrades by itself, so usage 1
   needs no new template code.
2. A special case inside `SelectView` (a `coverage="total-column"` attribute on
   `<template>`). No custom element in a cell, but usage 2 would need a second
   implementation, and the two could drift.
3. A plain-JS binder in the frame prologue, like `data-qv-query`. No React, but
   it styles in the page's own CSS scope, which a dashboard can break.

## Design

- **The math** is a pure function in `frontend/src/core/widgets/coverage.ts`
  (value, total → percent text, bar fraction, label, or empty), unit-tested
  beside it: 0 of 0, 0 of 10, 1 of 3000, 3102 of 3103, 10 of 10, 12 of 10,
  nulls and string numbers.
- **The component** `Coverage.tsx` draws it. The bound form reads
  `window.queries` and re-reads on each `params-results` message
  (`onParamsResults`). It does not own its query: the query stays in
  `window.queries`, unlike one a `<qv-select-view>` names.
- **Placeholders in `value` / `total`** are already substituted and
  HTML-escaped (quotes included) by `compileCellTemplate`, so a quoted
  attribute stays inert. Only the guide's rule changes: placeholders are
  allowed in text, `href` / `src`, and a `<qv-coverage>`'s `value` / `total`.
- **Acceptance** (`e2e/widgets.spec.ts`): one dashboard holding both usages
  over the same numbers; both cells show the same bar width, percentage, text
  and `aria-label`, and the bound one follows a param change.

## My calls, for you to correct

- The bar is the theme accent (`--qv-accent`, `#818cf8` by default), so a
  re-themed host re-colours it with the other widgets.
- Anything that is not a number counts as null: a non-numeric total shows
  `empty-text`, a non-numeric value is 0.
- Value above total: the label ends `, 0 missing`, never a negative count.
- Bound form: a query with no results, no rows or an unknown column shows
  `empty-text`.
- Numbers are read as JavaScript numbers: exact up to 2^53, far beyond any row
  count; larger 64-bit strings may round in the last digits.
- Negative numbers are not handled specially.

## Left to the builder

Tailwind classes, test ids, and the changelog entry under **Unreleased**
(Added).
