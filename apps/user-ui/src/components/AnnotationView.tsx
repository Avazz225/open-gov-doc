"use client";

import {
  type MouseEvent as ReactMouseEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Highlighter,
  MousePointer2,
  RotateCcw,
  Square,
  StickyNote,
  TriangleAlert,
} from "lucide-react";
import { useI18n } from "@/i18n";
import { focusOnMount } from "@/lib/focus";
import { AreaForm, type PercentRect } from "./AreaForm";
import {
  ANNOTATION_COLORS,
  ApiError,
  type Annotation,
  type AnnotationColor,
  type AnnotationKind,
  type AnnotationList,
  type AnnotationRect,
  type AnnotationVisibility,
  type DocumentSummary,
  type OcrPage,
  type PrincipalGroup,
  createAnnotation,
  deleteAnnotation,
  downloadVersionPageImage,
  getVersionPageCount,
  listAnnotations,
  listMyGroups,
  listOcrResults,
  replyToAnnotation,
  setAnnotationResolved,
  takeOverAnnotation,
  updateAnnotation,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { UiIcon } from "@/lib/ui-icons";
import { usePrincipalNames } from "@/lib/usePrincipalNames";

// Annotations (P102-S3, ADR 0275): the page as an image with the annotations
// of its page view laid over it, tools to mark text (OCR words), draw an area
// or pin a note, and a side list with filters, replies and the takeover to a
// newer version. Geometry is in percent of the page image - the same
// reference system as redaction and the OCR overlay.

type Tool = "select" | "highlight" | "area" | "note";

interface Draft {
  kind: AnnotationKind;
  page: number;
  rects: AnnotationRect[];
  quote: string | null;
}

interface Point {
  x: number;
  y: number;
}

const MAX_RECTS = 50;
// Page widths relative to the column: a document pane is often narrow, and
// small print has to be readable to mark it.
const ZOOMS = [1, 1.5, 2, 3];

function clampPercent(value: number): number {
  return Math.min(Math.max(value, 0), 100);
}

function round(value: number): number {
  return Math.round(value * 1000) / 1000;
}

// Selected OCR words -> one rectangle per line, so a long marking stays
// under the server's limit of 50 rectangles and reads as a line marker.
// The word range of a typed phrase in the page's OCR words (P105-S20, the
// keyboard way to highlight): case and punctuation are ignored, the first
// match wins. null when the phrase isn't on the page.
export function findPhrase(page: OcrPage, phrase: string): [number, number] | null {
  const norm = (text: string) => text.toLocaleLowerCase("de").replace(/[^\p{L}\p{N}]+/gu, "");
  const wanted = phrase.split(/\s+/).map(norm).filter(Boolean);
  if (wanted.length === 0) return null;
  const words = page.words.map((w) => norm(w.text));
  for (let start = 0; start + wanted.length <= words.length; start++) {
    if (wanted.every((token, i) => words[start + i] === token)) {
      return [start, start + wanted.length - 1];
    }
  }
  return null;
}

export function lineRects(page: OcrPage, from: number, to: number): AnnotationRect[] {
  const words = page.words.slice(Math.min(from, to), Math.max(from, to) + 1);
  const lines: { left: number; top: number; right: number; bottom: number }[] = [];
  for (const word of words) {
    const line = lines[lines.length - 1];
    const sameLine = line && Math.abs(word.top - line.top) < word.height * 0.6;
    if (sameLine) {
      line.left = Math.min(line.left, word.left);
      line.right = Math.max(line.right, word.left + word.width);
      line.top = Math.min(line.top, word.top);
      line.bottom = Math.max(line.bottom, word.top + word.height);
    } else {
      lines.push({
        left: word.left,
        top: word.top,
        right: word.left + word.width,
        bottom: word.top + word.height,
      });
    }
  }
  return lines.slice(0, MAX_RECTS).map((l) => ({
    x: round((l.left / page.width) * 100),
    y: round((l.top / page.height) * 100),
    w: round(((l.right - l.left) / page.width) * 100),
    h: round(((l.bottom - l.top) / page.height) * 100),
  }));
}

function rectStyle(rect: AnnotationRect) {
  return { left: `${rect.x}%`, top: `${rect.y}%`, width: `${rect.w}%`, height: `${rect.h}%` };
}

export function AnnotationView({
  document: activeDocument,
  versionNumber,
  onCountChange,
}: {
  document: DocumentSummary;
  versionNumber: number;
  onCountChange?: (count: number) => void;
}) {
  const { accessToken, user } = useAuth();
  const { t, locale } = useI18n();
  const [list, setList] = useState<AnnotationList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [scope, setScope] = useState<"all" | "version">("all");
  const [stateFilter, setStateFilter] = useState<"" | "open" | "resolved">("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [pageCount, setPageCount] = useState<number | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(0);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [ocrPages, setOcrPages] = useState<OcrPage[]>([]);
  const [groups, setGroups] = useState<PrincipalGroup[]>([]);
  const [tool, setTool] = useState<Tool>("select");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftBody, setDraftBody] = useState("");
  const [draftColor, setDraftColor] = useState<AnnotationColor>("yellow");
  const [draftVisibility, setDraftVisibility] = useState<AnnotationVisibility>("private");
  const [draftGroup, setDraftGroup] = useState("");
  const [placingId, setPlacingId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [replyFor, setReplyFor] = useState<string | null>(null);
  const [replyBody, setReplyBody] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editBody, setEditBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragStart, setDragStart] = useState<Point | null>(null);
  const [dragCurrent, setDragCurrent] = useState<Point | null>(null);
  // P105-S20: an area or note entered by keyboard (AreaForm), shown as a
  // preview, and the text typed for a keyboard highlight.
  const [keyboardArea, setKeyboardArea] = useState<PercentRect | null>(null);
  const [highlightText, setHighlightText] = useState("");
  const [highlightError, setHighlightError] = useState<string | null>(null);
  const [wordFrom, setWordFrom] = useState<number | null>(null);
  const [wordTo, setWordTo] = useState<number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const token = accessToken ?? "";

  // Debounced search: the server searches text, quote and replies.
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const result = await listAnnotations(accessToken, activeDocument.id, {
        q: query || undefined,
        state: stateFilter || undefined,
      });
      setList(result);
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof ApiError ? error.message : t("annotations.loadError"));
    }
  }, [accessToken, activeDocument.id, query, stateFilter, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    if (!accessToken || !user?.sub) return;
    listMyGroups(accessToken, user.sub)
      .then(setGroups)
      .catch(() => setGroups([]));
  }, [accessToken, user?.sub]);

  // Page count and OCR words of the version on screen.
  useEffect(() => {
    if (!accessToken) return;
    let cancelled = false;
    setPage(1);
    setPageCount(null);
    setPageError(null);
    setOcrPages([]);
    setDraft(null);
    getVersionPageCount(accessToken, activeDocument.id, versionNumber)
      .then((result) => {
        if (!cancelled) setPageCount(result.page_count);
      })
      .catch((error) => {
        if (cancelled) return;
        setPageError(
          error instanceof ApiError && error.status === 422
            ? t("annotations.notAnnotatable")
            : t("annotations.pagesError")
        );
      });
    listOcrResults(accessToken, activeDocument.id, versionNumber)
      .then((results) => {
        const ready = results.find((r) => r.status === "ready" || r.status === "needs_review");
        if (!cancelled) setOcrPages(ready?.pages ?? []);
      })
      .catch(() => {
        if (!cancelled) setOcrPages([]);
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken, activeDocument.id, versionNumber, t]);

  useEffect(() => {
    if (!accessToken || pageCount === null) return;
    let cancelled = false;
    let objectUrl: string | null = null;
    setImageUrl(null);
    downloadVersionPageImage(accessToken, activeDocument.id, versionNumber, page)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setImageUrl(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setPageError(t("annotations.pagesError"));
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [accessToken, activeDocument.id, versionNumber, page, pageCount, t]);

  const pageGroups = list?.page_groups ?? {};
  const groupOf = (version: number) => pageGroups[String(version)] ?? version;
  const currentGroup = groupOf(versionNumber);
  const items = useMemo(() => list?.items ?? [], [list]);
  const sameView = (a: Annotation) => groupOf(a.version_number) === currentGroup;
  const onPage = items.filter((a) => sameView(a) && a.page === page);
  const listed = scope === "version" ? items.filter(sameView) : items;
  const openCount = items.filter((a) => sameView(a) && !a.resolved_at).length;

  useEffect(() => {
    onCountChange?.(openCount);
  }, [openCount, onCountChange]);

  const names = usePrincipalNames(
    token,
    items.flatMap((a) => [a.author, ...a.replies.map((r) => r.author)])
  );
  const authorOf = (a: Annotation) =>
    a.author === user?.sub ? t("annotations.you") : (a.author_name ?? names[a.author] ?? a.author);
  const formatDate = (iso: string) =>
    new Date(iso).toLocaleString(locale === "en" ? "en-GB" : "de-DE", {
      dateStyle: "short",
      timeStyle: "short",
    });

  const ocrPage = ocrPages.find((p) => p.page_number === page && p.words.length > 0);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setActionError(null);
    try {
      await action();
      await reload();
    } catch (error) {
      setActionError(error instanceof ApiError ? error.message : t("annotations.actionError"));
    } finally {
      setBusy(false);
    }
  }

  function chooseTool(next: Tool) {
    setKeyboardArea(null);
    setHighlightError(null);
    setTool(next);
    setDraft(null);
    setWordFrom(null);
    setWordTo(null);
    if (next === "select") setPlacingId(null);
  }

  // A finished drawing: either a new draft or the new place of an annotation
  // whose anchor wasn't found after a takeover.
  function finish(kind: AnnotationKind, rects: AnnotationRect[], quote: string | null) {
    if (placingId) {
      const id = placingId;
      setPlacingId(null);
      setTool("select");
      void run(() =>
        updateAnnotation(token, activeDocument.id, id, quote ? { rects, quote } : { rects })
      );
      return;
    }
    setDraft({ kind, page, rects, quote });
    setDraftBody("");
    listRef.current?.scrollTo?.({ top: 0 });
  }

  function pointFromEvent(event: ReactMouseEvent<HTMLDivElement>): Point {
    const rect = event.currentTarget.getBoundingClientRect();
    return {
      x: clampPercent(((event.clientX - rect.left) / rect.width) * 100),
      y: clampPercent(((event.clientY - rect.top) / rect.height) * 100),
    };
  }

  function handleCanvasDown(event: ReactMouseEvent<HTMLDivElement>) {
    if (tool === "area") {
      const point = pointFromEvent(event);
      setDragStart(point);
      setDragCurrent(point);
    }
  }

  function handleCanvasMove(event: ReactMouseEvent<HTMLDivElement>) {
    if (tool === "area" && dragStart) setDragCurrent(pointFromEvent(event));
  }

  function handleCanvasUp(event: ReactMouseEvent<HTMLDivElement>) {
    if (tool === "note") {
      const point = pointFromEvent(event);
      finish(
        "note",
        [{ x: round(Math.min(point.x, 98)), y: round(Math.min(point.y, 98)), w: 2, h: 2 }],
        null
      );
      return;
    }
    if (tool === "highlight" && wordFrom !== null && wordTo !== null && ocrPage) {
      const from = Math.min(wordFrom, wordTo);
      const to = Math.max(wordFrom, wordTo);
      const quote = ocrPage.words
        .slice(from, to + 1)
        .map((w) => w.text)
        .join(" ")
        .slice(0, 2000);
      finish("highlight", lineRects(ocrPage, from, to), quote);
      setWordFrom(null);
      setWordTo(null);
      return;
    }
    if (tool === "area" && dragStart && dragCurrent) {
      const x = Math.min(dragStart.x, dragCurrent.x);
      const y = Math.min(dragStart.y, dragCurrent.y);
      const w = Math.abs(dragCurrent.x - dragStart.x);
      const h = Math.abs(dragCurrent.y - dragStart.y);
      if (w > 1 && h > 1)
        finish("area", [{ x: round(x), y: round(y), w: round(w), h: round(h) }], null);
    }
    setDragStart(null);
    setDragCurrent(null);
  }

  async function saveDraft() {
    if (!draft) return;
    await run(async () => {
      const created = await createAnnotation(token, activeDocument.id, {
        version_number: versionNumber,
        page: draft.page,
        kind: draft.kind,
        rects: draft.rects,
        quote: draft.quote,
        body: draftBody,
        color: draftColor,
        visibility: draftVisibility,
        group_id: draftVisibility === "group" ? draftGroup : null,
      });
      setDraft(null);
      setSelectedId(created.id);
    });
  }

  function select(annotation: Annotation) {
    setSelectedId(annotation.id);
    if (sameView(annotation) && annotation.page && annotation.page !== page) {
      setPage(annotation.page);
    }
    // Clicked on the page: bring its card into view in the list.
    globalThis.document
      ?.getElementById(`anno-card-${annotation.id}`)
      ?.scrollIntoView?.({ block: "nearest" });
  }

  const drawing = tool !== "select";
  const previewArea =
    !dragStart && keyboardArea
      ? keyboardArea
      : dragStart && dragCurrent
        ? {
            x: Math.min(dragStart.x, dragCurrent.x),
            y: Math.min(dragStart.y, dragCurrent.y),
            w: Math.abs(dragCurrent.x - dragStart.x),
            h: Math.abs(dragCurrent.y - dragStart.y),
          }
        : null;
  const wordRange =
    wordFrom !== null && wordTo !== null
      ? [Math.min(wordFrom, wordTo), Math.max(wordFrom, wordTo)]
      : null;

  const toolButton = (
    value: Tool,
    icon: typeof Highlighter,
    label: string,
    disabled = false,
    hint?: string
  ) => (
    <button
      type="button"
      className={`anno-tool${tool === value ? " anno-tool-active" : ""}`}
      aria-pressed={tool === value}
      onClick={() => chooseTool(value)}
      disabled={disabled}
      title={hint ?? label}
    >
      <UiIcon icon={icon} /> <span>{label}</span>
    </button>
  );

  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-2 py-1 text-xs text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  const visibilityLabel = (a: Annotation) =>
    a.visibility === "group"
      ? (groups.find((g) => g.id === a.group_id)?.name ?? t("annotations.visibilityGroup"))
      : t(a.visibility === "all" ? "annotations.visibilityAll" : "annotations.visibilityPrivate");

  return (
    <div className="anno-view">
      <div className="anno-toolbar" role="toolbar" aria-label={t("annotations.tools")}>
        {toolButton("select", MousePointer2, t("annotations.toolSelect"))}
        {toolButton(
          "highlight",
          Highlighter,
          t("annotations.toolHighlight"),
          !ocrPage,
          ocrPage ? undefined : t("annotations.highlightNeedsOcr")
        )}
        {toolButton("area", Square, t("annotations.toolArea"))}
        {toolButton("note", StickyNote, t("annotations.toolNote"))}
        <span className="anno-zoom">
          <button
            type="button"
            className={secondaryBtn}
            aria-label={t("annotations.zoomOut")}
            onClick={() => setZoom((z) => Math.max(0, z - 1))}
            disabled={zoom === 0}
          >
            <UiIcon icon={ZoomOut} />
          </button>
          <span className="text-sm" aria-live="polite">
            {Math.round(ZOOMS[zoom] * 100)} %
          </span>
          <button
            type="button"
            className={secondaryBtn}
            aria-label={t("annotations.zoomIn")}
            onClick={() => setZoom((z) => Math.min(ZOOMS.length - 1, z + 1))}
            disabled={zoom === ZOOMS.length - 1}
          >
            <UiIcon icon={ZoomIn} />
          </button>
        </span>
        {pageCount !== null && pageCount > 1 && (
          <span className="anno-pager">
            <button
              type="button"
              className={secondaryBtn}
              aria-label={t("annotations.previousPage")}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1}
            >
              <UiIcon icon={ChevronLeft} />
            </button>
            <span className="text-sm">
              {t("annotations.pageIndicator", { current: page, total: pageCount })}
            </span>
            <button
              type="button"
              className={secondaryBtn}
              aria-label={t("annotations.nextPage")}
              onClick={() => setPage((p) => Math.min(pageCount, p + 1))}
              disabled={page >= pageCount}
            >
              <UiIcon icon={ChevronRight} />
            </button>
          </span>
        )}
      </div>
      {placingId && (
        <p className="anno-hint" role="status">
          {t("annotations.placeAgainHint")}
        </p>
      )}

      {(tool === "area" || tool === "note") && (
        <details className="anno-keyboard text-sm">
          <summary>{t("annotations.keyboardSummary")}</summary>
          <p className="text-sm opacity-80">{t("areaForm.keyboardHint")}</p>
          <AreaForm
            mode={tool === "area" ? "area" : "point"}
            submitLabel={t(
              tool === "area" ? "annotations.keyboardPlaceArea" : "annotations.keyboardPlaceNote"
            )}
            onPreview={setKeyboardArea}
            onSubmit={(rect) => {
              setKeyboardArea(null);
              finish(
                tool === "area" ? "area" : "note",
                [{ x: round(rect.x), y: round(rect.y), w: round(rect.w), h: round(rect.h) }],
                null
              );
            }}
          />
        </details>
      )}
      {tool === "highlight" && ocrPage && (
        <form
          className="anno-keyboard flex flex-wrap items-end gap-2 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            const range = findPhrase(ocrPage, highlightText);
            if (!range) {
              setHighlightError(t("annotations.keyboardHighlightNotFound"));
              return;
            }
            setHighlightError(null);
            const quote = ocrPage.words
              .slice(range[0], range[1] + 1)
              .map((w) => w.text)
              .join(" ")
              .slice(0, 2000);
            finish("highlight", lineRects(ocrPage, range[0], range[1]), quote);
            setHighlightText("");
          }}
        >
          <label className="flex flex-col gap-1">
            {t("annotations.keyboardHighlightLabel")}
            <input
              className="box-border w-64 max-w-full rounded-md border border-border bg-bg px-2 py-1 text-sm text-fg"
              value={highlightText}
              aria-invalid={highlightError ? true : undefined}
              aria-describedby={highlightError ? "anno-highlight-error" : undefined}
              onChange={(event) => setHighlightText(event.target.value)}
            />
          </label>
          <button
            type="submit"
            className="rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg hover:bg-accent-bg"
          >
            {t("annotations.keyboardHighlightSubmit")}
          </button>
          {highlightError && (
            <p id="anno-highlight-error" className="m-0 w-full text-danger" role="alert">
              {highlightError}
            </p>
          )}
        </form>
      )}

      <div className="anno-body">
        <div className="anno-page-column">
          {pageError && (
            <p className="italic opacity-70" role="alert">
              {pageError}
            </p>
          )}
          {!pageError && !imageUrl && <p className="italic opacity-70">{t("preview.loading")}</p>}
          {!pageError && imageUrl && (
            <div className="anno-page-frame">
              {/* Pointer drawing; the keyboard way is the form above the page
                  (P105-S20), so the surface is presentational. */}
              <div
                role="presentation"
                className={`anno-canvas anno-canvas-${tool}`}
                style={{ width: `${ZOOMS[zoom] * 100}%` }}
                onMouseDown={handleCanvasDown}
                onMouseMove={handleCanvasMove}
                onMouseUp={handleCanvasUp}
                onMouseLeave={() => {
                  setDragStart(null);
                  setDragCurrent(null);
                }}
              >
                <img
                  src={imageUrl}
                  alt={t("annotations.pageAlt", { page, title: activeDocument.title })}
                  draggable={false}
                />
                <div className={`anno-layer${drawing ? " anno-layer-passive" : ""}`}>
                  {onPage.map((a) => {
                    const color = a.color ?? "yellow";
                    const classes = [
                      `anno-color-${color}`,
                      a.resolved_at ? "anno-resolved" : "",
                      selectedId === a.id ? "anno-selected" : "",
                    ].join(" ");
                    const label = t("annotations.markLabel", {
                      author: authorOf(a),
                      text: a.body || a.quote || t(`annotations.kind.${a.kind}`),
                    });
                    if (a.kind === "note") {
                      return (
                        <button
                          key={a.id}
                          type="button"
                          className={`anno-pin ${classes}`}
                          style={{ left: `${a.rects[0]?.x ?? 0}%`, top: `${a.rects[0]?.y ?? 0}%` }}
                          aria-label={label}
                          title={label}
                          onClick={() => select(a)}
                        >
                          <UiIcon icon={StickyNote} />
                        </button>
                      );
                    }
                    return a.rects.map((rect, index) => (
                      <button
                        key={`${a.id}-${index}`}
                        type="button"
                        className={`${a.kind === "area" ? "anno-area" : "anno-mark"} ${classes}`}
                        style={rectStyle(rect)}
                        aria-label={index === 0 ? label : undefined}
                        aria-hidden={index === 0 ? undefined : true}
                        tabIndex={index === 0 ? 0 : -1}
                        title={label}
                        onClick={() => select(a)}
                      />
                    ));
                  })}
                  {draft?.page === page &&
                    draft.rects.map((rect, index) =>
                      draft.kind === "note" ? (
                        <span
                          key={index}
                          className={`anno-pin anno-draft anno-color-${draftColor}`}
                          style={{ left: `${rect.x}%`, top: `${rect.y}%` }}
                        >
                          <UiIcon icon={StickyNote} />
                        </span>
                      ) : (
                        <span
                          key={index}
                          className={`${draft.kind === "area" ? "anno-area" : "anno-mark"} anno-draft anno-color-${draftColor}`}
                          style={rectStyle(rect)}
                        />
                      )
                    )}
                  {previewArea && (
                    <span
                      className={`anno-area anno-draft anno-color-${draftColor}`}
                      style={rectStyle(previewArea)}
                    />
                  )}
                </div>
                {tool === "highlight" && ocrPage && (
                  <div className="anno-words">
                    {ocrPage.words.map((word, index) => (
                      <span
                        key={index}
                        role="presentation"
                        className={`anno-word${wordRange && index >= wordRange[0] && index <= wordRange[1] ? " anno-word-picked" : ""}`}
                        style={{
                          left: `${(word.left / ocrPage.width) * 100}%`,
                          top: `${(word.top / ocrPage.height) * 100}%`,
                          width: `${(word.width / ocrPage.width) * 100}%`,
                          height: `${(word.height / ocrPage.height) * 100}%`,
                        }}
                        onMouseDown={(event) => {
                          event.preventDefault();
                          setWordFrom(index);
                          setWordTo(index);
                        }}
                        onMouseEnter={() => {
                          if (wordFrom !== null) setWordTo(index);
                        }}
                      />
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        <aside className="anno-side" aria-label={t("annotations.listLabel")}>
          <div className="anno-filters">
            <input
              type="search"
              className={fieldInput}
              placeholder={t("annotations.searchPlaceholder")}
              aria-label={t("annotations.searchPlaceholder")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <div className="anno-filter-row">
              <select
                className={fieldInput}
                aria-label={t("annotations.scopeLabel")}
                value={scope}
                onChange={(e) => setScope(e.target.value as "all" | "version")}
              >
                <option value="all">{t("annotations.scopeAll")}</option>
                <option value="version">{t("annotations.scopeVersion")}</option>
              </select>
              <select
                className={fieldInput}
                aria-label={t("annotations.stateLabel")}
                value={stateFilter}
                onChange={(e) => setStateFilter(e.target.value as "" | "open" | "resolved")}
              >
                <option value="">{t("annotations.stateAny")}</option>
                <option value="open">{t("annotations.stateOpen")}</option>
                <option value="resolved">{t("annotations.stateResolved")}</option>
              </select>
            </div>
          </div>

          {actionError && (
            <p className="text-danger text-sm" role="alert">
              {actionError}
            </p>
          )}
          {loadError && (
            <p className="text-danger text-sm" role="alert">
              {loadError}
            </p>
          )}

          <div className="anno-list" ref={listRef}>
            {draft && (
              <form
                className="anno-card anno-composer"
                aria-label={t(`annotations.new.${draft.kind}`)}
                onSubmit={(e) => {
                  e.preventDefault();
                  void saveDraft();
                }}
              >
                <strong className="text-sm">
                  {t(`annotations.new.${draft.kind}`)} ·{" "}
                  {t("annotations.pageShort", { page: draft.page })}
                </strong>
                {draft.quote && <blockquote className="anno-quote">{draft.quote}</blockquote>}
                <textarea
                  className={fieldInput}
                  rows={3}
                  maxLength={4000}
                  ref={focusOnMount}
                  aria-label={t("annotations.bodyLabel")}
                  placeholder={
                    draft.kind === "note"
                      ? t("annotations.bodyRequired")
                      : t("annotations.bodyOptional")
                  }
                  value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)}
                />
                <div
                  className="anno-swatches"
                  role="radiogroup"
                  aria-label={t("annotations.colorLabel")}
                >
                  {ANNOTATION_COLORS.map((color) => (
                    <button
                      key={color}
                      type="button"
                      role="radio"
                      aria-checked={draftColor === color}
                      aria-label={t(`annotations.color.${color}`)}
                      className={`anno-swatch anno-color-${color}${draftColor === color ? " anno-swatch-active" : ""}`}
                      onClick={() => setDraftColor(color)}
                    />
                  ))}
                </div>
                <label className="text-sm">
                  {t("annotations.visibilityLabel")}
                  <select
                    className={fieldInput}
                    value={draftVisibility}
                    onChange={(e) => setDraftVisibility(e.target.value as AnnotationVisibility)}
                  >
                    <option value="private">{t("annotations.visibilityPrivate")}</option>
                    <option value="group" disabled={!list?.can_share || groups.length === 0}>
                      {t("annotations.visibilityGroup")}
                    </option>
                    <option value="all" disabled={!list?.can_share}>
                      {t("annotations.visibilityAll")}
                    </option>
                  </select>
                </label>
                {draftVisibility === "group" && (
                  <select
                    className={fieldInput}
                    aria-label={t("annotations.groupLabel")}
                    value={draftGroup}
                    onChange={(e) => setDraftGroup(e.target.value)}
                  >
                    <option value="">{t("annotations.groupChoose")}</option>
                    {groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                )}
                {!list?.can_share && (
                  <p className="text-xs opacity-70">{t("annotations.noShareRight")}</p>
                )}
                <span className="flex gap-2">
                  <button
                    type="submit"
                    className={primaryBtn}
                    disabled={
                      busy ||
                      (draft.kind === "note" && !draftBody.trim()) ||
                      (draftVisibility === "group" && !draftGroup)
                    }
                  >
                    {t("annotations.save")}
                  </button>
                  <button type="button" className={secondaryBtn} onClick={() => setDraft(null)}>
                    {t("common.cancel")}
                  </button>
                </span>
              </form>
            )}

            {list && listed.length === 0 && !draft && (
              <p className="italic text-sm opacity-70">
                {query || stateFilter ? t("annotations.noneFiltered") : t("annotations.none")}
              </p>
            )}

            {listed.map((a) => {
              const elsewhere = !sameView(a);
              const color = a.color ?? "yellow";
              return (
                <article
                  key={a.id}
                  id={`anno-card-${a.id}`}
                  className={`anno-card anno-stripe-${color}${selectedId === a.id ? " anno-card-selected" : ""}${a.resolved_at ? " anno-card-resolved" : ""}`}
                  aria-label={t("annotations.cardLabel", { author: authorOf(a) })}
                >
                  <button type="button" className="anno-card-head" onClick={() => select(a)}>
                    <span className="anno-author">{authorOf(a)}</span>
                    <span className="anno-meta">
                      {formatDate(a.created_at)} ·{" "}
                      {t("annotations.pageShort", { page: a.page ?? 1 })}
                    </span>
                  </button>
                  <div className="anno-badges">
                    <span className="badge">{visibilityLabel(a)}</span>
                    {elsewhere && (
                      <span className="badge">
                        {t("annotations.forVersion", { version: a.version_number })}
                      </span>
                    )}
                    {a.anchor_status === "not_found" && (
                      <span className="badge down">
                        <UiIcon icon={TriangleAlert} /> {t("annotations.anchorNotFound")}
                      </span>
                    )}
                    {a.resolved_at && (
                      <span className="badge">
                        <UiIcon icon={CheckCircle2} /> {t("annotations.resolved")}
                      </span>
                    )}
                  </div>
                  {a.quote && <blockquote className="anno-quote">{a.quote}</blockquote>}
                  {editingId === a.id ? (
                    <form
                      className="anno-inline-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void run(async () => {
                          await updateAnnotation(token, activeDocument.id, a.id, {
                            body: editBody,
                          });
                          setEditingId(null);
                        });
                      }}
                    >
                      <textarea
                        className={fieldInput}
                        rows={3}
                        maxLength={4000}
                        aria-label={t("annotations.bodyLabel")}
                        value={editBody}
                        onChange={(e) => setEditBody(e.target.value)}
                      />
                      <span className="flex gap-2">
                        <button type="submit" className={secondaryBtn} disabled={busy}>
                          {t("annotations.save")}
                        </button>
                        <button
                          type="button"
                          className={secondaryBtn}
                          onClick={() => setEditingId(null)}
                        >
                          {t("common.cancel")}
                        </button>
                      </span>
                    </form>
                  ) : (
                    a.body && <p className="anno-text">{a.body}</p>
                  )}

                  {a.replies.length > 0 && (
                    <ul className="anno-replies">
                      {a.replies.map((r) => (
                        <li key={r.id}>
                          <span className="anno-author">{authorOf(r)}</span>{" "}
                          <span className="anno-meta">{formatDate(r.created_at)}</span>
                          <p className="anno-text">{r.body}</p>
                          {r.can_delete && (
                            <button
                              type="button"
                              className="anno-link"
                              onClick={() =>
                                void run(() => deleteAnnotation(token, activeDocument.id, r.id))
                              }
                            >
                              {t("common.delete")}
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}

                  {replyFor === a.id && (
                    <form
                      className="anno-inline-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void run(async () => {
                          await replyToAnnotation(token, activeDocument.id, a.id, replyBody);
                          setReplyFor(null);
                          setReplyBody("");
                        });
                      }}
                    >
                      <textarea
                        className={fieldInput}
                        rows={2}
                        maxLength={4000}
                        ref={focusOnMount}
                        aria-label={t("annotations.replyLabel")}
                        value={replyBody}
                        onChange={(e) => setReplyBody(e.target.value)}
                      />
                      <span className="flex gap-2">
                        <button
                          type="submit"
                          className={secondaryBtn}
                          disabled={busy || !replyBody.trim()}
                        >
                          {t("annotations.send")}
                        </button>
                        <button
                          type="button"
                          className={secondaryBtn}
                          onClick={() => setReplyFor(null)}
                        >
                          {t("common.cancel")}
                        </button>
                      </span>
                    </form>
                  )}

                  <div className="anno-actions">
                    {a.can_reply && replyFor !== a.id && (
                      <button type="button" className="anno-link" onClick={() => setReplyFor(a.id)}>
                        {t("annotations.reply")}
                      </button>
                    )}
                    {a.can_reply && (
                      <button
                        type="button"
                        className="anno-link"
                        disabled={busy}
                        onClick={() =>
                          void run(() =>
                            setAnnotationResolved(token, activeDocument.id, a.id, !a.resolved_at)
                          )
                        }
                      >
                        {a.resolved_at ? t("annotations.reopen") : t("annotations.resolve")}
                      </button>
                    )}
                    {a.can_edit && editingId !== a.id && (
                      <button
                        type="button"
                        className="anno-link"
                        onClick={() => {
                          setEditingId(a.id);
                          setEditBody(a.body);
                        }}
                      >
                        {t("annotations.edit")}
                      </button>
                    )}
                    {a.can_edit &&
                      !elsewhere &&
                      (a.anchor_status === "not_found" || a.copied_from_id) && (
                        <button
                          type="button"
                          className="anno-link"
                          onClick={() => {
                            if (a.page) setPage(a.page);
                            setTool(
                              a.kind === "note"
                                ? "note"
                                : a.kind === "highlight" && ocrPage
                                  ? "highlight"
                                  : "area"
                            );
                            setPlacingId(a.id);
                          }}
                        >
                          {t("annotations.placeAgain")}
                        </button>
                      )}
                    {elsewhere && a.version_number < versionNumber && (
                      <button
                        type="button"
                        className="anno-link"
                        disabled={busy}
                        onClick={() =>
                          void run(() =>
                            takeOverAnnotation(token, activeDocument.id, a.id, versionNumber)
                          )
                        }
                      >
                        <UiIcon icon={RotateCcw} />{" "}
                        {t("annotations.takeOver", { version: versionNumber })}
                      </button>
                    )}
                    {a.can_delete && (
                      <button
                        type="button"
                        className="anno-link anno-link-danger"
                        disabled={busy}
                        onClick={() => {
                          if (window.confirm(t("annotations.deleteConfirm"))) {
                            void run(() => deleteAnnotation(token, activeDocument.id, a.id));
                          }
                        }}
                      >
                        {t("common.delete")}
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </aside>
      </div>
    </div>
  );
}
