"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "./client";

/** Người đăng nhập bàn làm việc: chị (`owner`) hoặc người phụ giúp (`helper`). */
export type SessionUser = {
  id: string;
  email: string;
  name: string;
  role: "owner" | "helper" | (string & {});
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
};

/** Chỉ chị (`owner`) mới duyệt, đổi mức tự chủ, cài đặt, sao lưu; người phụ giúp xem được. */
export function isOwner(user: SessionUser | null | undefined): boolean {
  return user?.role === "owner";
}

export type LoginInput = { email: string; password: string };

export const sessionQueryKey = ["desk", "session"] as const;

export const authApi = {
  me: () => api.get<SessionUser>("/api/desk/auth/me"),
  login: (input: LoginInput) => api.post<SessionUser>("/api/desk/auth/login", input),
  logout: () => api.post<void>("/api/desk/auth/logout"),
  changePassword: (input: { current_password: string; new_password: string }) =>
    api.post<void>("/api/desk/auth/password", input),
};

export type SessionStatus = "loading" | "authenticated" | "unauthenticated" | "error";

/**
 * Phiên đăng nhập hiện tại. `unauthenticated` khi API trả 401; `error` khi không tới được máy chủ
 * hoặc máy chủ lỗi (khi đó KHÔNG chuyển sang trang đăng nhập, chỉ báo lỗi và cho thử lại).
 */
export function useSession() {
  const query = useQuery<SessionUser | null, ApiError>({
    queryKey: sessionQueryKey,
    queryFn: async () => {
      try {
        return await authApi.me();
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    staleTime: 5 * 60_000,
    retry: false,
  });

  let status: SessionStatus;
  if (query.isPending) status = "loading";
  else if (query.isError) status = "error";
  else status = query.data ? "authenticated" : "unauthenticated";

  return { user: query.data ?? null, status, error: query.error, refetch: query.refetch };
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: authApi.login,
    meta: { silentError: true }, // form đăng nhập tự hiện lỗi tại chỗ
    onSuccess: (user) => qc.setQueryData(sessionQueryKey, user),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: authApi.logout,
    onSettled: () => {
      qc.clear();
      // Tải lại hẳn trang để xoá mọi trạng thái giữ lại trong bộ nhớ (Activity của Next.js giữ trang đã ẩn),
      // đúng cách tài liệu Next.js khuyên cho đăng xuất.
      window.location.replace("/desk/dang-nhap");
    },
  });
}

/* ---------- tiện ích ghim lên thanh dưới (riêng từng người, lưu ở máy chủ) ---------- */

const navPinsKey = ["auth", "nav-pins"] as const;
/** `pins`: tiện ích ghim (`null` = chưa ghim bao giờ → mặc định); `order`: thứ tự các khu (`null` = mặc định). */
export type NavPrefs = { pins: string[] | null; order: string[] | null };

/** Cách bày điều hướng của người đang đăng nhập; `undefined` = đang tải. */
export function useNavPrefs(enabled = true) {
  return useQuery({
    queryKey: navPinsKey,
    queryFn: () => api.get<NavPrefs>("/api/desk/auth/me/nav-pins"),
    enabled,
    staleTime: 5 * 60_000,
    meta: { silentError: true },
  }).data;
}

/** Lưu ghim và/hoặc thứ tự (`order: []` = về mặc định). Đổi ngay trên giao diện, lỗi thì trả lại như cũ. */
export function useSaveNavPrefs() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: { pins?: string[]; order?: string[] }) => api.patch<NavPrefs>("/api/desk/auth/me/nav-pins", patch),
    onMutate: async (patch) => {
      await qc.cancelQueries({ queryKey: navPinsKey });
      const prev = qc.getQueryData<NavPrefs>(navPinsKey);
      qc.setQueryData<NavPrefs>(navPinsKey, {
        pins: patch.pins ?? prev?.pins ?? null,
        order: patch.order ? (patch.order.length ? patch.order : null) : (prev?.order ?? null),
      });
      return { prev };
    },
    onError: (_e, _v, ctx) => qc.setQueryData(navPinsKey, ctx?.prev),
    onSuccess: (data) => qc.setQueryData(navPinsKey, data),
  });
}
