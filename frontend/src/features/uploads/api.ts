// Upload types (mirror backend/app/schemas/uploads.py) and react-query hooks.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, qs } from "../../api/client";

export interface Uploader {
  id: number;
  full_name: string;
  email: string;
}

export interface RowError {
  row_number: number;
  error: string;
  raw_row: Record<string, unknown>;
}

export interface UploadBatch {
  id: number;
  filename: string;
  uploaded_at: string;
  uploaded_by: Uploader;
  status: "completed" | "failed";
  total_rows: number;
  new_opportunities: number;
  merged_rows: number;
  duplicate_rows: number;
  rejected_rows: number;
  error_message: string | null;
  warnings: string[];
}

export interface UploadResult extends UploadBatch {
  row_errors: RowError[]; // first 200; the batch detail has all
  row_errors_total: number;
}

export interface UploadDetail extends UploadBatch {
  row_errors: RowError[];
}

export interface UploadHistory {
  items: UploadBatch[];
  total: number;
}

export function useUploadHistory(limit: number, offset: number) {
  return useQuery({
    queryKey: ["uploads", "history", { limit, offset }],
    queryFn: () => api<UploadHistory>(`/api/uploads${qs({ limit, offset })}`),
  });
}

export function useUploadDetail(batchId: number | null) {
  return useQuery({
    queryKey: ["uploads", "detail", batchId],
    queryFn: () => api<UploadDetail>(`/api/uploads/${batchId}`),
    enabled: batchId !== null,
  });
}

export function useUploadFile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api<UploadResult>("/api/uploads", { method: "POST", body });
    },
    // Failed uploads are recorded too, so refresh history either way. New data also changes the queue.
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["uploads"] });
      queryClient.invalidateQueries({ queryKey: ["queue"] });
    },
  });
}
