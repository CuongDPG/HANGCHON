"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

/** Bàn chọn (c1–c6) — khớp `/api/desk/selection/**`. */

export type Stage = "candidate" | "sample" | "trial" | "selected" | "rejected";
export type PointKind = "good" | "bad" | "measure";
export type DraftStatus = "none" | "drafting" | "pending_review" | "approved";

export const STAGES: Stage[] = ["candidate", "sample", "trial", "selected", "rejected"];
export const STAGE_LABELS: Record<Stage, string> = {
  candidate: "Ứng viên",
  sample: "Mua mẫu",
  trial: "Đang thử",
  selected: "Đã chọn",
  rejected: "Đã loại",
};
export const POINT_LABELS: Record<PointKind, string> = { good: "Điểm tốt", bad: "Chưa ưng", measure: "Số đo" };

export type BoardCard = {
  id: string;
  title: string;
  image_url: string | null;
  source_platform: string;
  price_vnd_estimate: number | null;
  ai_score: number | null;
  stage: Stage;
  stage_changed_at: string | null;
  board_position: number;
  brief_id: string | null;
  category_id: string | null;
  trial_day: number | null;
  trial_days: number;
  note_count: number;
  last_note: string | null;
  last_note_at: string | null;
  landed_cost_vnd: number | null;
  seal: { chosen: number; total: number } | null;
  decision_id: string | null;
  decision_summary: string | null;
  draft_status: DraftStatus | null;
  /** Sản phẩm nháp tạo khi món được chọn (chỉ có ở cột «Đã chọn»). */
  product_id: string | null;
};

/** Đề tìm đang có món trên bàn (bộ lọc «Đề tìm»). */
export type BoardBrief = { id: string; title: string; created_at: string; count: number };

export type Board = {
  trial_days: number;
  counts: Record<Stage, number>;
  columns: Record<Stage, BoardCard[]>;
  briefs: BoardBrief[];
  no_brief_count: number;
};

export type NotePoint = { kind: PointKind; text: string };

export type TrialNote = {
  id: string;
  candidate_id: string | null;
  kind: "voice" | "text" | "photo" | "video";
  author: "owner" | "tester" | "helper" | string;
  author_name: string | null;
  text: string | null;
  recorded_at: string;
  trial_day: number | null;
  processing_status: "pending" | "processing" | "done" | "failed";
  ai_assigned: boolean;
  points: NotePoint[];
  photo_urls: string[];
  audio_url: string | null;
  /** «Ghi chú dùng thử» trên website: chị tích từng ghi chú (chỉ ghi chú của chị). */
  is_public: boolean;
  public_text: string | null;
  public_photo_urls: string[];
  /** Soát lời (f5) trên bản cho website — chỉ báo, không chặn. */
  public_warnings: string[];
};

export type Decision = {
  id: string;
  candidate_id: string;
  decision: "selected" | "rejected";
  decided_at: string;
  trial_days: number | null;
  draft_status: DraftStatus;
  approval_item_id: string | null;
  reasons_list: string[];
  not_satisfied_list: string[];
  draft_reasons_list: string[];
  draft_not_satisfied_list: string[];
  rejection_reason: string | null;
  rejection_tags: string[];
  rejection_groups: { key: string; label: string }[];
  show_on_profile: boolean;
  product_id: string | null;
};

/** Món đã chọn cùng đề săn hàng với món bị loại. */
export type ChosenPeer = { candidate_id: string; title: string; product_id: string | null };

export type CandidateDetail = {
  card: BoardCard;
  title_original: string | null;
  source_url: string | null;
  description_vi: string | null;
  seller_name: string | null;
  supplier_id: string | null;
  price_amount: string | null;
  price_currency: string | null;
  weight_grams: number | null;
  rank_reason: string | null;
  notes: TrialNote[];
  decision: Decision | null;
  history: Decision[];
  chosen_peers: ChosenPeer[];
};

export type StageChange = { to: Stage; reason?: string; reason_tags?: string[]; position?: number };
export type StageChangeResult = { card: BoardCard; decision: Decision | null };

export type RejectReasons = { groups: { key: string; label: string }[]; frequent: { text: string; group: string; count: number }[] };
export type RejectionStats = { total: number; groups: { key: string; label: string; count: number }[]; summary: string };

export type PrincipleKind = "must" | "must_not" | "prefer" | "avoid";
export const PRINCIPLE_LABELS: Record<PrincipleKind, string> = {
  must: "Phải có",
  must_not: "Không chọn",
  prefer: "Ưu tiên",
  avoid: "Nên tránh",
};
export type Principle = {
  id: string;
  category_id: string | null;
  kind: PrincipleKind;
  text: string;
  priority: number;
  is_active: boolean;
  source: "owner" | "ai_suggested";
};
export type PrincipleInput = { kind: PrincipleKind; text: string; category_id: string | null; is_active?: boolean };

export type Category = { id: string; name: string; slug: string };

export type Trait = { trait: string; weight: number };
export type TasteProfile = {
  id: string;
  category_id: string | null;
  category_name: string | null;
  summary: string | null;
  likes: Trait[];
  dislikes: Trait[];
  sample_count: number;
  version: number;
  trained_at: string | null;
  pending_count: number;
  owner_edited: boolean;
};

const B = "/api/desk/selection";

export const selectionKeys = {
  all: ["selection"] as const,
  board: (brief?: string, colSort?: string) => ["selection", "board", brief ?? "", colSort ?? ""] as const,
  candidate: (id: string) => ["selection", "candidate", id] as const,
  reasons: ["selection", "reject-reasons"] as const,
  stats: (briefId?: string | null) => ["selection", "rejection-stats", briefId ?? ""] as const,
  principles: ["selection", "principles"] as const,
  categories: ["selection", "categories"] as const,
  taste: ["selection", "taste"] as const,
  settings: ["selection", "settings"] as const,
  unassigned: ["selection", "unassigned"] as const,
};

function useInvalidateSelection() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: selectionKeys.all });
}

/** Cách xếp thẻ trong cột: `manual` = thứ tự chị kéo; `newest`/`oldest` = theo lúc thẻ vào cột hiện tại. */
export type BoardSortParam = "manual" | "newest" | "oldest";

/** Cách xếp riêng của từng cột; cột không có = `manual`. */
export type ColumnSorts = Partial<Record<Stage, BoardSortParam>>;

/** `enabled`: đợi cách xếp đã lưu rồi mới tải, để thẻ không nhảy chỗ. `brief`: id đề tìm, hoặc `"none"` = món không thuộc đề nào (lọc ở máy chủ, áp cho cả số đếm từng cột). */
export function useBoard({ brief, sorts, enabled }: { brief?: string; sorts: ColumnSorts; enabled: boolean }) {
  const colSort = STAGES.filter((s) => sorts[s] && sorts[s] !== "manual")
    .map((s) => `${s}:${sorts[s]}`)
    .join(",");
  return useQuery({
    queryKey: selectionKeys.board(brief, colSort),
    enabled,
    queryFn: () =>
      api.get<Board>(`${B}/board`, { query: { brief: brief || undefined, col_sort: colSort || undefined } }),
    placeholderData: keepPreviousData,
  });
}

/* ---------- cột chị thu gọn (riêng từng người, lưu ở máy chủ) ---------- */

const boardPrefsKey = ["selection-prefs", "board"] as const;
/** `hidden`: cột thu gọn; `order`: thứ tự hiển thị cột (luôn đủ 5, chỉ là cách bày — không đổi luồng chuyển cột). */
export type BoardPrefs = { hidden: Stage[]; order: Stage[]; sort: ColumnSorts };

/** Cách bày bàn chọn; `data` chưa có = đang tải hoặc lỗi (vẽ theo mặc định). */
export function useBoardPrefs() {
  return useQuery({
    queryKey: boardPrefsKey,
    queryFn: () => api.get<BoardPrefs>(`${B}/board/prefs`),
    staleTime: 5 * 60_000,
    meta: { silentError: true },
  });
}

/** Lưu cột thu gọn và/hoặc thứ tự cột (`order: []` = về mặc định). Đổi ngay trên giao diện, lỗi thì trả lại như cũ. */
export function useSaveBoardPrefs() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: Partial<BoardPrefs>) => api.patch<BoardPrefs>(`${B}/board/prefs`, patch),
    scope: { id: "board-prefs" }, // bấm liền tay (xếp cột) thì gửi lần lượt, không chồng lên nhau
    onMutate: async (patch) => {
      await qc.cancelQueries({ queryKey: boardPrefsKey });
      const prev = qc.getQueryData<BoardPrefs>(boardPrefsKey);
      qc.setQueryData<BoardPrefs>(boardPrefsKey, {
        hidden: patch.hidden ?? prev?.hidden ?? [],
        order: patch.order ? (patch.order.length ? patch.order : [...STAGES]) : (prev?.order ?? [...STAGES]),
        sort: { ...prev?.sort, ...patch.sort },
      });
      return { prev };
    },
    onError: (_e, _v, ctx) => qc.setQueryData(boardPrefsKey, ctx?.prev),
    onSuccess: (data) => qc.setQueryData(boardPrefsKey, data),
  });
}

export function useCandidate(id: string) {
  return useQuery({ queryKey: selectionKeys.candidate(id), queryFn: () => api.get<CandidateDetail>(`${B}/candidates/${id}`) });
}

export function useMoveStage() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, ...body }: StageChange & { id: string }) => api.post<StageChangeResult>(`${B}/candidates/${id}/stage`, body),
    onSettled: invalidate,
  });
}

export type NoteInput = { text?: string; voice?: boolean; photos?: File[]; audio?: File | null; durationSeconds?: number };

function noteForm(input: NoteInput): FormData {
  const fd = new FormData();
  if (input.text) fd.append("text", input.text);
  if (input.voice) fd.append("voice", "true");
  if (input.durationSeconds) fd.append("duration_seconds", String(Math.round(input.durationSeconds)));
  for (const p of input.photos ?? []) fd.append("photos", p);
  if (input.audio) fd.append("audio", input.audio);
  return fd;
}

export function useCreateNote(candidateId: string | null) {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: (input: NoteInput) =>
      api.post<TrialNote>(candidateId ? `${B}/candidates/${candidateId}/notes` : `${B}/notes`, noteForm(input)),
    onSuccess: invalidate,
  });
}

export function useUpdateNote() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      text?: string;
      candidate_id?: string;
      points?: NotePoint[];
      is_public?: boolean;
      public_text?: string;
      public_photos?: boolean;
    }) =>
      api.patch<TrialNote>(`${B}/notes/${id}`, body),
    onSuccess: invalidate,
  });
}

export function useDeleteNote() {
  const invalidate = useInvalidateSelection();
  return useMutation({ mutationFn: (id: string) => api.delete(`${B}/notes/${id}`), onSuccess: invalidate });
}

export function useUnassignedNotes() {
  return useQuery({ queryKey: selectionKeys.unassigned, queryFn: () => api.get<TrialNote[]>(`${B}/notes/unassigned`) });
}

export function useApproveReasons() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; reason_selected: string[]; not_satisfied: string[] }) =>
      api.post<Decision>(`${B}/decisions/${id}/approve`, body),
    onSuccess: invalidate,
  });
}

export function useRedraftReasons() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, note }: { id: string; note?: string }) => api.post<Decision>(`${B}/decisions/${id}/redraft`, { note }),
    onSuccess: invalidate,
  });
}

export function useUpdateRejection() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; rejection_reason?: string; rejection_tags?: string[]; show_on_profile?: boolean }) =>
      api.patch<Decision>(`${B}/decisions/${id}`, body),
    onSuccess: invalidate,
  });
}

export function useRejectReasons() {
  return useQuery({ queryKey: selectionKeys.reasons, queryFn: () => api.get<RejectReasons>(`${B}/reject-reasons`), staleTime: 60_000 });
}

export function useRejectionStats(briefId?: string | null) {
  return useQuery({
    queryKey: selectionKeys.stats(briefId),
    queryFn: () => api.get<RejectionStats>(`${B}/rejection-stats`, { query: { brief_id: briefId ?? undefined } }),
  });
}

export function usePrinciples() {
  return useQuery({ queryKey: selectionKeys.principles, queryFn: () => api.get<Principle[]>(`${B}/principles`) });
}

export function useCategories() {
  return useQuery({ queryKey: selectionKeys.categories, queryFn: () => api.get<Category[]>(`${B}/categories`), staleTime: 5 * 60_000 });
}

export function useSavePrinciple() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, ...body }: PrincipleInput & { id?: string }) =>
      id
        ? api.patch<Principle>(`${B}/principles/${id}`, { ...body, clear_category: body.category_id === null })
        : api.post<Principle>(`${B}/principles`, body),
    onSuccess: invalidate,
  });
}

export function useTogglePrinciple() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) => api.patch<Principle>(`${B}/principles/${id}`, { is_active }),
    onSuccess: invalidate,
  });
}

export function useDeletePrinciple() {
  const invalidate = useInvalidateSelection();
  return useMutation({ mutationFn: (id: string) => api.delete(`${B}/principles/${id}`), onSuccess: invalidate });
}

export function useTasteProfiles() {
  return useQuery({ queryKey: selectionKeys.taste, queryFn: () => api.get<TasteProfile[]>(`${B}/taste-profiles`) });
}

export function useUpdateTaste() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; summary?: string; likes?: Trait[]; dislikes?: Trait[] }) =>
      api.patch<TasteProfile>(`${B}/taste-profiles/${id}`, body),
    onSuccess: invalidate,
  });
}

export function useRetrainTaste() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: () => api.post<TasteProfile[]>(`${B}/taste-profiles/retrain`, { all: true }),
    onSuccess: invalidate,
  });
}

export function useSelectionSettings() {
  return useQuery({ queryKey: selectionKeys.settings, queryFn: () => api.get<{ trial_days: number }>(`${B}/settings`) });
}

export function useUpdateSelectionSettings() {
  const invalidate = useInvalidateSelection();
  return useMutation({
    mutationFn: (body: { trial_days: number }) => api.patch<{ trial_days: number }>(`${B}/settings`, body),
    onSuccess: invalidate,
  });
}

/** Nhãn nguồn hàng ngắn gọn cho thẻ. */
export const PLATFORM_LABELS: Record<string, string> = {
  "1688": "1688",
  alibaba: "Alibaba.com",
  taobao: "Taobao",
  tmall: "Tmall",
  pinduoduo: "Pinduoduo",
  rakuten: "Rakuten",
  amazon_jp: "Amazon Nhật",
  amazon: "Amazon",
  xiaohongshu: "Tiểu Hồng Thư",
  shopee_vn: "Shopee",
  tiktok_shop_vn: "TikTok Shop",
  web: "Web",
  offline: "Ngoài đời",
};
