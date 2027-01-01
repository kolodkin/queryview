// The script of a page `queryview render` writes: it answers the widget
// bundle's messages from the rows in the page (docs/specs/render.md, "The page").
// The messages are those of frontend/src/core/dashboard/widgetChannel.ts.
(() => {
  // The widgets talk to `window.parent`. In a frame that is someone else's page.
  window.parent = window;

  const results = JSON.parse(document.getElementById("qv-data").textContent);
  // A value as a number, null when it is none. Infinities and NaN are text in the data.
  const number = (v) => {
    if (typeof v === "number") return v;
    if (typeof v !== "string" || v.trim() === "") return null;
    const special = /^([+-]?)(inf(?:inity)?|nan)$/i.exec(v);
    if (special) return special[2].toLowerCase() === "nan" ? NaN : special[1] === "-" ? -Infinity : Infinity;
    return Number.isNaN(Number(v)) ? null : Number(v);
  };
  const text = (v) => (v === null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
  const order = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

  // Integers past 2^53 are text in the data, and two of them can be equal as numbers.
  const isInteger = (v) => /^-?\d+$/.test(v);
  const byNumber = (a, b) => {
    const [x, y] = [number(a), number(b)];
    // NaN is the largest, as in Postgres.
    const c = Number.isNaN(x) - Number.isNaN(y) || order(x, y);
    return c || (isInteger(a) && isInteger(b) ? order(BigInt(a), BigInt(b)) : 0);
  };
  const byText = (a, b) => order(text(a), text(b));

  function sorted({ meta, data }, orderBy) {
    const keys = (orderBy ?? []).flatMap(({ name, dir }) => {
      const at = meta.findIndex((c) => c.name === name);
      if (at < 0) return [];
      // One rule for the whole column: mixing them pair by pair would not be an order.
      const compare = data.every((row) => row[at] === null || number(row[at]) !== null) ? byNumber : byText;
      return [{ at, compare, sign: dir === "DESC" ? -1 : 1 }];
    });
    if (!keys.length) return data;
    return [...data].sort((x, y) => {
      for (const { at, compare, sign } of keys) {
        const [a, b] = [x[at], y[at]];
        const c = a === null || b === null ? (a === null) - (b === null) : sign * compare(a, b);
        if (c) return c;
      }
      return 0;
    });
  }

  function download({ meta }, rows) {
    const cell = (v) => (/[",\r\n]/.test(text(v)) ? `"${text(v).replaceAll('"', '""')}"` : text(v));
    const csv = [meta.map((c) => c.name), ...rows].map((row) => row.map(cell).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = "query.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  addEventListener("message", (e) => {
    const m = e.data;
    if (!["widget-query", "widget-describe", "widget-csv"].includes(m?.type)) return;
    // The widget listens on this window too: it would take its request for the reply.
    e.stopImmediatePropagation();
    const result = results[m.query];
    if (m.type === "widget-describe") {
      postMessage({ type: "widget-fields", id: m.id, ok: true, fields: result.meta }, "*");
      return;
    }
    const data = sorted(result, m.order_by).slice(m.offset, m.offset + m.limit);
    if (m.type === "widget-csv") {
      download(result, data);
      return;
    }
    // The widget cannot know which page is the last; here every row is at hand.
    const last = m.offset + m.limit >= result.data.length;
    const view = document.querySelector(`qv-select-view[query="${m.query}"]`);
    view.toggleAttribute("data-last", last);
    view.toggleAttribute("data-only", last && m.offset === 0);
    postMessage({ type: "widget-result", id: m.id, ok: true, meta: result.meta, data }, "*");
  });

  // A widget's table is a few rows tall unless its page gives it room; here it
  // takes what its rows need, up to the widget's own limit. The paging buttons
  // that lead nowhere are hidden.
  addEventListener("DOMContentLoaded", () => {
    for (const view of document.querySelectorAll("qv-select-view")) {
      const style = document.createElement("style");
      style.textContent =
        '[data-testid="qv-results"]{flex:0 1 auto}' +
        ':host([data-last]) [data-testid="qv-next"],:host([data-only]) [data-testid="qv-prev"]{display:none}';
      view.shadowRoot.append(style);
    }
  });
})();
