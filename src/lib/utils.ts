// src/lib/utils.ts
import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

// 合并CSS类名的核心函数（shadcn/ui必备）
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}