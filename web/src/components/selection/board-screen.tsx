"use client";

import { ArrowDown, ArrowDownUp, ArrowDownWideNarrow, ArrowUp, ArrowUpNarrowWide, Check, Columns3, FoldHorizontal, Mic, Stamp } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type DragEvent } from "react";
import {
  Button,
  Card,
  EmptyState,
  InlineSelect,
  PageHeader,
  Sheet,
  SkeletonList,
  Tabs,
  notifyInfo,
  notifySuccess,
  type SelectOption,
} from "@/components/ui";
import { Menu, MENU_ITEM } from "@/components/ui/menu";
import { cn } from "@/lib/cn";
import { formatDate, formatDayMonth } from "@/lib/format";
import { useUrlParam } from "@/lib/use-url-param";
import { SELECTION_SETTINGS } from "@/lib/desk-sections";
import {
  STAGES,
  STAGE_LABELS,
  useBoard,
  useBoardPrefs,
  useMoveStage,
  useSaveBoardPrefs,
  useRejectionStats,
  type Board,
  type BoardCard,
  type Decision,
  type Stage,
} from "@/lib/api/selection";
import {
  BOARD_PAGE,
  BOARD_SORT_OPTIONS,
  pageOf,
  type BoardSort,
} from "./board-paging";
import { CandidateCard, ContentQuickLink } from "./candidate-card";
import { NoteComposer } from "./note-composer";
import { ReasonsCard } from "./reasons-card";
import { RejectSheet } from "./reject-sheet";
import { UnassignedNotes } from "./unassigned-notes";

const EMPTY: Record<Stage, string> = {
  candidate: "Ứng viên chị đánh dấu từ Săn hàng sẽ nằm ở đây.",
  sample: "Món chị quyết mua mẫu sẽ nằm ở đây; AI soạn sẵn đơn đặt mẫu để chị duyệt.",
  trial: "Món đang dùng thử. Chị nói vài câu mỗi ngày, AI ghi lại.",
  selected: "Món đã đóng dấu chọn.",
  rejected: "Món đã loại, kèm lý do cho trang Hồ sơ chọn.",
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Ngày tạo đề để phân biệt đề trùng tên: «12/11», khác năm nay thì «12/11/2025». */
function briefDate(iso: string): string {
  const d = formatDate(iso);
  return d.endsWith(`/${formatDate(new Date()).slice(-4)}`) ? formatDayMonth(iso) : d;
}

/** Lựa chọn bộ lọc «Đề tìm»: tất cả · từng đề đang có món trên bàn («tên · ngày tạo (số món)») · không thuộc đề. */
function briefOptions(data: Board, de: string): SelectOption[] {
  const short = (t: string) => (t.length > 28 ? `${t.slice(0, 27)}…` : t);
  const opts: SelectOption[] = [
    { value: "", label: "Tất cả đề" },
    ...data.briefs.map((b) => ({ value: b.id, label: `${short(b.title)} · ${briefDate(b.created_at)} (${b.count})` })),
  ];
  if (de && de !== "none" && !data.briefs.some((b) => b.id === de)) opts.push({ value: de, label: "Đề đang chọn (0)" });
  if (data.no_brief_count || de === "none") opts.push({ value: "none", label: `Không thuộc đề (${data.no_brief_count})` });
  return opts;
}

/** Bảng chọn (c1): tab trên điện thoại, kanban kéo thả trên máy tính. */
export function BoardScreen() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tabParam = params.get("tab") as Stage | null;
  // lọc theo đề tìm (?de=<id>|none), áp cho cả bàn: món giữ đề của nó khi qua các cột
  const [deParam, setDe] = useUrlParam<string>("de", "");
  const de = deParam === "none" || UUID_RE.test(deParam) ? deParam : "";
  // cột chị thu gọn (riêng từng người, lưu ở máy chủ); đang tải thì vẽ đủ cột
  const { data: prefs, isPending: prefsPending } = useBoardPrefs();
  // cách xếp thẻ riêng của từng cột (lưu cùng chỗ)
  const sortOf = (s: Stage): BoardSort => prefs?.sort?.[s] ?? "manual";
  const { data, isPending, error, refetch } = useBoard({ brief: de || undefined, sorts: prefs?.sort ?? {}, enabled: !prefsPending });
  const hidden = new Set<Stage>(prefs?.hidden ?? []);
  // thứ tự cột chị xếp (chỉ là cách bày, cột vẫn là các bước cũ); cột lạ bỏ, cột thiếu nối cuối
  const order: Stage[] = [...new Set([...(prefs?.order ?? []).filter((s) => STAGES.includes(s)), ...STAGES])];
  const savePrefs = useSaveBoardPrefs();
  const visibleStages = order.filter((s) => !hidden.has(s));
  const tabWanted: Stage = tabParam && STAGES.includes(tabParam) ? tabParam : "trial";
  // điện thoại: cột thu gọn không có tab; mở thẳng bằng ?tab= thì vẫn hiện
  const tab: Stage = !hidden.has(tabWanted) || tabParam === tabWanted ? tabWanted : (visibleStages[0] ?? tabWanted);
  const tabStages = order.filter((s) => !hidden.has(s) || s === tab);
  const move = useMoveStage();
  const [rejecting, setRejecting] = useState<BoardCard | null>(null);
  const [selectedDecision, setSelectedDecision] = useState<Decision | null>(null);
  const [quickNote, setQuickNote] = useState(false);
  const [dragId, setDragId] = useState<string | null>(null);
  const [over, setOver] = useState<{ stage: Stage; index: number } | null>(null);
  const [shown, setShown] = useState<Partial<Record<Stage, number>>>({});
  const shownOf = (s: Stage) => shown[s] ?? BOARD_PAGE;
  const showMore = (s: Stage) => setShown((v) => ({ ...v, [s]: (v[s] ?? BOARD_PAGE) + BOARD_PAGE }));

  function replaceQuery(patch: Record<string, string | null>) {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  function setTab(t: Stage) {
    replaceQuery({ tab: t });
  }

  function toggleColumn(s: Stage) {
    const hide = !hidden.has(s);
    savePrefs.mutate({ hidden: STAGES.filter((x) => (x === s ? hide : hidden.has(x))) });
    // điện thoại: đang ở tab vừa thu gọn thì sang cột kế còn hiện (máy tính không dùng ?tab)
    if (hide && s === tab && window.matchMedia("(max-width: 767px)").matches) {
      const next = order.find((x) => x !== s && !hidden.has(x));
      if (next) setTab(next);
    }
  }

  function moveColumn(s: Stage, delta: -1 | 1) {
    const i = order.indexOf(s);
    const j = i + delta;
    if (j < 0 || j >= order.length) return;
    const next = [...order];
    [next[i], next[j]] = [next[j], next[i]];
    savePrefs.mutate({ order: next });
  }

  function setSort(stage: Stage, sort: BoardSort) {
    savePrefs.mutate({ sort: { [stage]: sort } });
  }

  async function moveTo(card: BoardCard, to: Stage, position?: number) {
    if (to === card.stage && position === undefined) return;
    if (to === "rejected" && card.stage !== "rejected") {
      setRejecting(card);
      return;
    }
    const r = await move.mutateAsync({ id: card.id, to, position });
    if (to !== card.stage) notifySuccess(`Đã chuyển «${card.title}» sang ${STAGE_LABELS[to]}`);
    if (to === "selected" && r.decision) setSelectedDecision(r.decision);
  }

  function onDrop(e: DragEvent, stage: Stage) {
    e.preventDefault();
    const id = e.dataTransfer.getData("text/hangchon-card") || dragId;
    const card = id ? Object.values(data?.columns ?? {}).flat().find((c) => c.id === id) : undefined;
    const index = over?.stage === stage ? over.index : undefined;
    setDragId(null);
    setOver(null);
    if (!card) return;
    if (card.stage === stage && sortOf(stage) !== "manual") {
      // đang xếp theo thời gian: không đổi chỗ trong cột được, mời chị chuyển sang «Tự xếp» (thứ tự cũ vẫn giữ nguyên)
      const from = data!.columns[stage].findIndex((c) => c.id === card.id);
      if (index !== undefined && index !== from && index !== from + 1) {
        notifyInfo("Cột đang xếp theo thời gian nên chưa đổi chỗ trong cột được.", { label: "Chuyển sang Tự xếp", onClick: () => setSort(stage, "manual") });
      }
      return;
    }
    if (card.stage === stage) {
      const col = data!.columns[stage];
      const from = col.findIndex((c) => c.id === card.id);
      if (index === undefined || index === from || index === from + 1) return;
      void moveTo(card, stage, index > from ? index - 1 : index);
    } else {
      // cột đến đang xếp theo thời gian thì không ghi vị trí: thẻ nằm theo cách xếp đang chọn
      const keepPosition = sortOf(stage) === "manual" && stage !== "rejected" && stage !== "selected";
      void moveTo(card, stage, keepPosition ? index : undefined);
    }
  }

  function onDragOverColumn(e: DragEvent<HTMLElement>, stage: Stage) {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    // cột tự cuộn khi kéo thẻ tới gần mép trên/dưới (dragover bắn liên tục khi đang giữ chuột)
    const list = e.currentTarget.querySelector<HTMLElement>("[data-column-list]");
    if (list) {
      const r = list.getBoundingClientRect();
      if (e.clientY < r.top + 48) list.scrollTop -= 16;
      else if (e.clientY > r.bottom - 48) list.scrollTop += 16;
    }
    const cards = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("[data-card-id]"));
    let index = cards.length;
    for (let i = 0; i < cards.length; i++) {
      const r = cards[i].getBoundingClientRect();
      if (e.clientY < r.top + r.height / 2) {
        index = i;
        break;
      }
    }
    if (over?.stage !== stage || over.index !== index) setOver({ stage, index });
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Bàn chọn"
        settings={SELECTION_SETTINGS}
        actions={
          <>
            {data ? (
              <Button size="sm" variant="secondary" icon={<Mic className="size-4" aria-hidden />} onClick={() => setQuickNote(true)}>
                Ghi nhanh
              </Button>
            ) : null}
            {data ? (
              <>
                <ColumnsMenu
                  order={order}
                  hidden={hidden}
                  counts={data.counts}
                  onToggle={toggleColumn}
                  onMove={moveColumn}
                  onReset={() => savePrefs.mutate({ order: [] })}
                />
                <InlineSelect
                  appearance="inline"
                  align="end"
                  aria-label="Đề tìm"
                  value={de}
                  onChange={setDe}
                  options={briefOptions(data, de)}
                  className="max-w-32 md:max-w-80 [&>button]:max-w-full"
                />
              </>
            ) : null}
          </>
        }
      />

      {isPending ? (
        <SkeletonList rows={4} />
      ) : error ? (
        <EmptyState
          tone="error"
          title="Chưa tải được bàn chọn"
          description={error.message}
          action={
            <Button variant="secondary" onClick={() => refetch()}>
              Thử lại
            </Button>
          }
        />
      ) : (
        <>
          {/* Điện thoại: tab */}
          <div className="flex flex-col gap-3 md:hidden">
            <div className="flex items-center gap-1">
              <div className="mr-3 min-w-0 flex-1">
                <Tabs
                  aria-label="Cột của bàn chọn"
                  value={tab}
                  onChange={setTab}
                  items={tabStages.map((s) => ({ value: s, label: STAGE_LABELS[s], count: data.counts[s] }))}
                />
              </div>
              <SortMenu stage={tab} sort={sortOf(tab)} onChange={setSort} />
            </div>
            {tab === "rejected" ? <RejectionSummary /> : null}
            <Column cards={data.columns[tab]} total={data.counts[tab]} stage={tab} sort={sortOf(tab)} shown={shownOf(tab)} onMore={() => showMore(tab)} />
          </div>

          {/* Máy tính: kanban kéo thả */}
          <div className="-mx-4 overflow-x-auto px-4 max-md:hidden md:mx-0 md:px-0">
            <div className="flex gap-2">
              {order.map((s, col) => {
                const page = pageOf(data.columns[s], shownOf(s), data.counts[s]);
                if (hidden.has(s)) {
                  // cột thu gọn: dải dọc hẹp còn tên + số, bấm để mở lại; vẫn thả thẻ vào được
                  return (
                    <section
                      key={s}
                      aria-label={STAGE_LABELS[s]}
                      data-collapsed
                      onDragOver={(e) => {
                        e.preventDefault();
                        e.dataTransfer.dropEffect = "move";
                        if (over?.stage !== s) setOver({ stage: s, index: data.columns[s].length });
                      }}
                      onDragLeave={(e) => {
                        if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(null);
                      }}
                      onDrop={(e) => onDrop(e, s)}
                      className={cn(
                        "flex min-h-80 w-10 shrink-0 rounded-md bg-soft/60 transition-colors",
                        over?.stage === s && dragId && "bg-accent-wash outline-2 outline-dashed outline-accent/40",
                      )}
                    >
                      <button
                        type="button"
                        aria-expanded={false}
                        aria-label={`Mở cột ${STAGE_LABELS[s]} (${data.counts[s]})`}
                        title={`Mở cột ${STAGE_LABELS[s]}`}
                        onClick={() => toggleColumn(s)}
                        className="flex w-full flex-col items-center gap-2 rounded-md py-2 text-ink-2 hover:bg-soft-2 hover:text-ink"
                      >
                        <span className="rounded-sm bg-surface px-1.5 text-[12px] tabular-nums">{data.counts[s]}</span>
                        <span className="font-sans text-[13px] font-semibold tracking-[0.06em] whitespace-nowrap uppercase [writing-mode:vertical-rl]">
                          {STAGE_LABELS[s]}
                        </span>
                      </button>
                    </section>
                  );
                }
                return (
                  <section
                    key={s}
                    aria-label={STAGE_LABELS[s]}
                    onDragOver={(e) => onDragOverColumn(e, s)}
                    onDragLeave={(e) => {
                      if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(null);
                    }}
                    onDrop={(e) => onDrop(e, s)}
                    className={cn(
                      "flex min-h-80 min-w-[168px] flex-1 basis-0 flex-col gap-2 rounded-md bg-soft/60 p-1.5 transition-colors",
                      over?.stage === s && dragId && "bg-accent-wash outline-2 outline-dashed outline-accent/40",
                    )}
                  >
                    <div className="flex items-center gap-1 pt-1 pl-1">
                      <h2 className="flex min-w-0 flex-1 items-center justify-between font-sans text-[13px] font-semibold tracking-[0.06em] text-ink-2 uppercase">
                        {STAGE_LABELS[s]}
                        <span className="rounded-sm bg-surface px-1.5 text-[12px] tabular-nums">{data.counts[s]}</span>
                      </h2>
                      <SortMenu stage={s} sort={sortOf(s)} onChange={setSort} align={col < 2 ? "start" : "end"} compact />
                      <button
                        type="button"
                        aria-expanded
                        aria-label={`Thu gọn cột ${STAGE_LABELS[s]}`}
                        title="Thu gọn cột"
                        onClick={() => toggleColumn(s)}
                        className="grid size-5 shrink-0 place-items-center rounded-sm text-ink-3 hover:bg-soft-2 hover:text-ink"
                      >
                        <FoldHorizontal className="size-3.5" aria-hidden />
                      </button>
                    </div>
                    {s === "rejected" ? <RejectionSummary compact /> : null}
                    {/* tên cột + số luôn hiện; danh sách cuộn riêng trong cột */}
                    <div data-column-list className="-mx-1.5 flex max-h-[calc(100dvh-7.75rem)] min-h-0 flex-col gap-2 overflow-y-auto overscroll-contain px-1.5 pt-1.5 pb-0.5">
                      {page.visible.map((c, i) => (
                        <div key={c.id} className="relative">
                          {over?.stage === s && over.index === i && dragId && sortOf(s) === "manual" ? (
                            <div aria-hidden className="absolute -top-1.5 right-1 left-1 h-0.5 rounded-full bg-accent" />
                          ) : null}
                          <CandidateCard
                            card={c}
                            compact
                            draggable
                            dragging={dragId === c.id}
                            onDragStart={(e) => {
                              e.dataTransfer.setData("text/hangchon-card", c.id);
                              e.dataTransfer.effectAllowed = "move";
                              setDragId(c.id);
                            }}
                          />
                          <ContentQuickLink card={c} compact />
                        </div>
                      ))}
                      {!data.columns[s].length ? <p className="px-1 py-4 text-[13px] text-ink-3">{EMPTY[s]}</p> : null}
                      <MoreCards more={page.more} notLoaded={page.notLoaded} sort={sortOf(s)} onMore={() => showMore(s)} compact />
                    </div>
                  </section>
                );
              })}
            </div>
          </div>
        </>
      )}

      <RejectSheet candidate={rejecting} onClose={() => setRejecting(null)} />
      <Sheet
        open={!!selectedDecision}
        onClose={() => setSelectedDecision(null)}
        title="Đã đóng dấu chọn"
        description="AI soạn lý do từ ghi chú thử của chị. Chị sửa lời rồi chốt, hoặc để sau."
      >
        {selectedDecision ? <ReasonsCard decision={selectedDecision} /> : null}
      </Sheet>
      <Sheet open={quickNote} onClose={() => setQuickNote(false)} title="Ghi nhanh" description="Chị nói về món nào cũng được, AI tự xếp vào đúng món đang thử.">
        {quickNote ? (
          <div className="flex flex-col gap-4">
            <NoteComposer candidateId={null} compact />
            <UnassignedNotes cards={[...(data?.columns.trial ?? []), ...(data?.columns.sample ?? [])]} />
          </div>
        ) : null}
      </Sheet>
    </div>
  );
}

/** Menu «Cột»: hiện/thu gọn từng cột (đánh dấu = đang hiện) và xếp thứ tự cột bằng mũi tên lên/xuống. */
function ColumnsMenu({
  order,
  hidden,
  counts,
  onToggle,
  onMove,
  onReset,
}: {
  order: Stage[];
  hidden: Set<Stage>;
  counts: Record<Stage, number>;
  onToggle: (s: Stage) => void;
  onMove: (s: Stage, delta: -1 | 1) => void;
  onReset: () => void;
}) {
  const isDefault = order.every((s, i) => s === STAGES[i]);
  const arrow = (s: Stage, delta: -1 | 1, edge: boolean) => (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      // ở mép: không tắt hẳn (giữ tiêu điểm bàn phím trên nút vừa bấm), chỉ báo không dùng được
      aria-disabled={edge || undefined}
      aria-label={`Đưa «${STAGE_LABELS[s]}» ${delta < 0 ? "lên" : "xuống"}`}
      title={delta < 0 ? "Lên" : "Xuống"}
      onClick={(e) => {
        e.stopPropagation(); // không đóng menu, để xếp tiếp
        if (!edge) onMove(s, delta);
      }}
      className="grid size-8 shrink-0 place-items-center rounded-md text-ink-2 outline-none hover:bg-soft-2 focus-visible:bg-soft-2 aria-disabled:opacity-30 [&_svg]:size-4"
    >
      {delta < 0 ? <ArrowUp aria-hidden /> : <ArrowDown aria-hidden />}
    </button>
  );
  return (
    <Menu
      label="Hiện cột"
      align="end"
      trigger={(open) => (
        <span
          className={cn(
            "inline-flex h-9 items-center gap-1.5 rounded-md px-1.5 text-[14px] font-semibold text-accent transition-colors hover:bg-accent-wash",
            open && "bg-accent-wash",
          )}
        >
          <Columns3 className="size-4" aria-hidden />
          <span className="max-md:hidden">Cột</span>
          {hidden.size ? <span className="text-ink-2 tabular-nums max-md:hidden">{STAGES.length - hidden.size}/{STAGES.length}</span> : null}
        </span>
      )}
    >
      {order.map((s, i) => (
        <div key={s} role="none" className="flex items-center gap-0.5">
          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={!hidden.has(s)}
            tabIndex={-1}
            onClick={() => onToggle(s)}
            className={cn(MENU_ITEM, "min-w-0 flex-1")}
          >
            <Check className={cn("text-accent!", hidden.has(s) && "invisible")} aria-hidden />
            <span className="flex-1">{STAGE_LABELS[s]}</span>
            <span className="text-[13px] text-ink-2 tabular-nums">{counts[s]}</span>
          </button>
          {arrow(s, -1, i === 0)}
          {arrow(s, 1, i === order.length - 1)}
        </div>
      ))}
      <div role="separator" className="my-1 border-t border-line" />
      <button type="button" role="menuitem" tabIndex={-1} disabled={isDefault} onClick={onReset} className={MENU_ITEM}>
        Về mặc định
      </button>
    </Menu>
  );
}

const SORT_ICONS = { manual: ArrowDownUp, newest: ArrowDownWideNarrow, oldest: ArrowUpNarrowWide } as const;

/** Nút nhỏ ở đầu cột: cách xếp thẻ của riêng cột đó; khác «Tự xếp» thì icon đổi màu. */
function SortMenu({
  stage,
  sort,
  onChange,
  align = "end",
  compact = false,
}: {
  stage: Stage;
  sort: BoardSort;
  onChange: (s: Stage, sort: BoardSort) => void;
  align?: "start" | "end";
  compact?: boolean;
}) {
  const Icon = SORT_ICONS[sort];
  const label = BOARD_SORT_OPTIONS.find((o) => o.value === sort)?.label ?? "";
  return (
    <Menu
      label={`Xếp cột ${STAGE_LABELS[stage]}: ${label}`}
      align={align}
      trigger={(open) => (
        <span
          title={`Xếp: ${label}`}
          className={cn(
            "grid place-items-center rounded-sm hover:bg-soft-2",
            compact ? "size-5" : "size-9",
            sort === "manual" ? "text-ink-3 hover:text-ink" : "text-accent",
            open && "bg-soft-2",
          )}
        >
          <Icon className={compact ? "size-3.5" : "size-4"} aria-hidden />
        </span>
      )}
    >
      {BOARD_SORT_OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          role="menuitemradio"
          aria-checked={o.value === sort}
          tabIndex={-1}
          onClick={() => onChange(stage, o.value)}
          className={MENU_ITEM}
        >
          <Check className={cn("text-accent!", o.value !== sort && "invisible")} aria-hidden />
          {o.label}
        </button>
      ))}
    </Menu>
  );
}

type ColumnProps = { cards: BoardCard[]; total: number; stage: Stage; sort: BoardSort; shown: number; onMore: () => void };

function Column({ cards, total, stage, sort, shown, onMore }: ColumnProps) {
  if (!cards.length) return <EmptyState icon={<Stamp />} title={`Chưa có món nào ở «${STAGE_LABELS[stage]}»`} description={EMPTY[stage]} />;
  const page = pageOf(cards, shown, total);
  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col gap-2">
        {page.visible.map((c) => (
          <li key={c.id} className="flex flex-col gap-1">
            <CandidateCard card={c} />
            <ContentQuickLink card={c} />
          </li>
        ))}
      </ul>
      <MoreCards more={page.more} notLoaded={page.notLoaded} sort={sort} onMore={onMore} />
    </div>
  );
}

/** «Xem thêm (n)» cuối cột; cột vượt trần tải thì nói rõ còn bao nhiêu món chưa hiện. */
function MoreCards({
  more,
  notLoaded,
  sort,
  onMore,
  compact = false,
}: {
  more: number;
  notLoaded: number;
  sort: BoardSort;
  onMore: () => void;
  compact?: boolean;
}) {
  return (
    <>
      {more > 0 ? (
        <Button size="sm" variant="secondary" block={compact} className={compact ? undefined : "self-center"} onClick={onMore}>
          Xem thêm ({more})
        </Button>
      ) : null}
      {more === 0 && notLoaded > 0 ? (
        <p className="px-1 text-[12.5px] text-ink-3">
          Còn {notLoaded} món {sort === "oldest" ? "mới" : "cũ"} hơn chưa hiện trên bàn chọn.
        </p>
      ) : null}
    </>
  );
}

/** «21 mẫu loại: rò nước 8…» (c4). */
function RejectionSummary({ compact = false }: { compact?: boolean }) {
  const { data } = useRejectionStats();
  if (!data?.total) return null;
  if (compact) return <p className="px-1 text-[12.5px] text-ink-2">{data.summary}</p>;
  return (
    <Card tone="soft">
      <p className="text-[15px] font-semibold">{data.total} mẫu đã loại</p>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[14px] text-ink-2">
        {data.groups.map((g) => (
          <li key={g.key}>
            {g.label} <span className="font-semibold text-ink tabular-nums">{g.count}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
