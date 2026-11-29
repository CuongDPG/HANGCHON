"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

/** Yêu cầu kết nối của một ứng dụng ngoài (Claude) — trang «Cho Claude truy cập Hàng Chọn?». */
export type ConsentRequest = {
  client_name: string;
  redirect_host: string;
  loopback: boolean;
  user_name: string;
  role: string;
  can: string[];
  limits: string[];
};

/** Ứng dụng đã kết nối (chị thấy của mọi người, người phụ giúp thấy của mình). */
export type ConnectedApp = {
  id: string;
  client_name: string;
  redirect_host: string | null;
  user_id: string;
  user_name: string;
  created_at: string;
  last_used_at: string | null;
  mine: boolean;
};

const keys = {
  request: (req: string) => ["connector", "request", req] as const,
  grants: () => ["connector", "grants"] as const,
};

export function useConsentRequest(req: string | null, enabled = true) {
  return useQuery({
    queryKey: keys.request(req ?? ""),
    queryFn: () => api.get<ConsentRequest>("/api/desk/connector/request", { query: { req } }),
    enabled: enabled && !!req,
    retry: false,
  });
}

export function useConsentDecision() {
  return useMutation({
    mutationFn: ({ req, allow }: { req: string; allow: boolean }) =>
      api.post<{ redirect_url: string }>(`/api/desk/connector/${allow ? "approve" : "deny"}`, { req }),
  });
}

export function useConnectedApps() {
  return useQuery({ queryKey: keys.grants(), queryFn: () => api.get<ConnectedApp[]>("/api/desk/connector/grants") });
}

export function useRevokeApp() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/api/desk/connector/grants/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.grants() }),
  });
}
