// The backend-agnostic kernel: result parsing, cell rendering, presentation
// pickers, and the dashboard sandbox and its widgets. Nothing here fetches, routes,
// reads app state or imports outside src/core (enforced by eslint.config.js), so
// another app reuses this folder as is, styles included (kernel.css, themed
// through --qv-* variables). The app imports it only through this file.

export {
  EMPTY_ROWS,
  cellText,
  columnNames,
  columnTypes,
  isContainer,
  type Cell,
  type ColumnMeta,
  type QueryRows,
} from './results/rows'
export { ResultsTable } from './results/ResultsTable'
export { expandShared } from './results/shared'
export { GraphPanel, type Around } from './graph/GraphResult'
export { GraphIcon } from './graph/GraphIcon'
export { extractGraph, PAGE_VIEWS, rowsGraph, type Graph, type GraphMode } from './graph/graphData'
export { renderDefaultCell } from './cells/defaultCell'
export { escapeHtml } from './cells/cellView'
export {
  complexCellItems,
  parseComplexType,
  PREVIEW_COUNT,
  type CellItem,
  type ComplexType,
} from './cells/complexCells'
export { ComplexCell } from './cells/ComplexCell'
export { shownColumnIndices } from './presentation/presentation'
export { FieldPickers, type Field, type OrderCol } from './presentation/FieldPickers'
export { SearchPanel } from './presentation/SearchPanel'
export { Loading, LoadingOver, Spinner } from './Spinner'
export { filterNames } from './nameFilter'
export { useDismiss } from './useDismiss'
export { useCopy } from './useCopy'
export { downloadText } from './download'
export { DashboardFrame } from './dashboard/DashboardFrame'
export { FederatedPill } from './dashboard/FederatedPill'
export {
  connectionNames,
  entryConnection,
  entryQuery,
  upgradeQueries,
  federate,
  federatedRows,
  isFederated,
  unfederate,
  withConnection,
  withQuery,
  type FederatedConnection,
  type QueryEntry,
} from './dashboard/entries'
export {
  answerWidget,
  listenToFrame,
  markedRuns,
  widgetPage,
  type FrameHandlers,
  type WidgetPost,
} from './dashboard/frameHost'
export { answerSnapshot, requestSnapshot, type PendingSnapshot } from './dashboard/snapshot'
export {
  buildSrcDoc,
  frameStatus,
  withoutFailed,
  type DashboardResults,
  type FrameStatus,
  type QvTheme,
  type QvToken,
} from './dashboard/srcDoc'
export {
  SEARCH_TEXT,
  parseParamsRequest,
  queriesToRun,
  valuesOf,
  withKeptText,
  withoutUnchangedWorkspace,
  type ResolvedParam,
} from './dashboard/params'
export {
  parseFieldsAttr,
  parseOrderByAttr,
  parseWidgetRequest,
  failureReply,
  rejectedWidgetReply,
  widgetQueryNames,
  type WidgetReply,
  type WidgetRequest,
} from './dashboard/widgetChannel'
export { cursorLabel } from './results/cursorLabel'
