// src/lib/toast-utils.ts
// 全局 toast 通知封装（基于 sonner）

import { toast } from "sonner";

export function showError(message: string) {
  toast.error(message, {
    duration: 4000,
    style: {
      background: "#fef2f2",
      border: "1px solid #fecaca",
      color: "#991b1b",
      borderRadius: "12px",
      fontSize: "14px",
    },
  });
}

export function showSuccess(message: string) {
  toast.success(message, {
    duration: 2500,
    style: {
      background: "#f0fdf4",
      border: "1px solid #bbf7d0",
      color: "#166534",
      borderRadius: "12px",
      fontSize: "14px",
    },
  });
}

export function showInfo(message: string) {
  toast(message, {
    duration: 3000,
    style: {
      background: "white",
      border: "1px solid var(--border)",
      borderRadius: "12px",
      fontSize: "14px",
    },
  });
}

/** 统一处理 API 错误并弹 toast */
export function handleApiError(err: any, fallbackMsg: string) {
  const message = err?.data?.detail || err?.message || fallbackMsg;
  showError(message);
}
