// src/lib/utils/offlineCache.ts
// 离线缓存机制 — 网络异常时暂存，恢复后 sync 到 FastAPI
import { checkNetworkStatus, showErrorToast, showSuccessToast } from "./errorHandler";
import { recordsApi, thinkGuidanceApi, echoApi } from "../api-client";

// 缓存键名
const OFFLINE_CACHE_KEY = "mindtrace_offline_cache";

/** 缓存项类型 */
interface OfflineCacheItem {
  id: string;
  collection: string; // 资源类型: diaries | thinking | summaries | feedback | reminders | settings
  data: Record<string, any>;
  type: "add" | "update" | "delete";
  timestamp: number;
  tempId?: string;
}

/** 保存离线记录 */
export const saveOfflineRecord = (
  collection: string,
  data: Record<string, any>,
  type: "add" | "update" | "delete" = "add",
  id?: string,
) => {
  if (checkNetworkStatus()) return;

  const cache: OfflineCacheItem[] = JSON.parse(
    localStorage.getItem(OFFLINE_CACHE_KEY) || "[]",
  );
  const tempId = id || `temp_${Date.now()}_${Math.random().toString(36).slice(2)}`;

  cache.push({
    id: id || tempId,
    collection,
    data,
    type,
    timestamp: Date.now(),
    tempId: type === "add" ? tempId : undefined,
  });

  localStorage.setItem(OFFLINE_CACHE_KEY, JSON.stringify(cache));
  showErrorToast("网络异常，数据已暂存本地，恢复后自动同步");
};

/** 获取离线缓存 */
export const getOfflineCache = (): OfflineCacheItem[] => {
  if (typeof window === "undefined") return [];
  return JSON.parse(localStorage.getItem(OFFLINE_CACHE_KEY) || "[]");
};

/** 同步离线缓存到后端 */
export const syncOfflineCache = async () => {
  if (!checkNetworkStatus()) return;

  const cache = getOfflineCache();
  if (cache.length === 0) return;

  try {
    const sortedCache = cache.sort((a, b) => a.timestamp - b.timestamp);

    for (const item of sortedCache) {
      try {
        if (item.type === "add") {
          await syncAdd(item);
        } else if (item.type === "update" && item.id) {
          await syncUpdate(item);
        } else if (item.type === "delete" && item.id) {
          await syncDelete(item);
        }
        removeOfflineCacheItem(item.id);
      } catch {
        // 单条失败不中断其他同步
        console.warn(`[OfflineCache] sync failed for ${item.collection}/${item.id}`);
      }
    }

    const remaining = getOfflineCache().length;
    if (remaining === 0) {
      showSuccessToast("离线数据已全部同步");
      localStorage.removeItem(OFFLINE_CACHE_KEY);
    } else {
      showErrorToast(`部分离线数据同步失败，剩余${remaining}条`);
    }
  } catch (error) {
    showErrorToast(`离线数据同步失败：${(error as Error).message}`);
  }
};

async function syncAdd(item: OfflineCacheItem) {
  switch (item.collection) {
    case "diaries":
      await diariesApi.create(item.data as { content: string; title?: string; category?: string; mood?: string });
      break;
    case "thinking_records":
      await thinkingApi.create(item.data as { question: string; answer?: string; is_answered?: boolean });
      break;
    case "daily_summary":
      await summariesApi.create(item.data.content || "", item.data.date || "");
      break;
    case "feedback":
      await feedbackApi.create(item.data.content || "", item.data.contact);
      break;
    case "reminders":
      await remindersApi.update(item.data);
      break;
    case "settings":
      await settingsApi.update(item.data);
      break;
  }
}

async function syncUpdate(item: OfflineCacheItem) {
  switch (item.collection) {
    case "diaries":
      await diariesApi.update(item.id!, item.data);
      break;
    case "thinking_records":
      await thinkingApi.update(item.id!, item.data);
      break;
    case "daily_summary":
      await summariesApi.update(item.id!, item.data);
      break;
    case "reminders":
      await remindersApi.update(item.data);
      break;
    case "settings":
      await settingsApi.update(item.data);
      break;
  }
}

async function syncDelete(item: OfflineCacheItem) {
  switch (item.collection) {
    case "diaries":
      await diariesApi.delete(item.id!);
      break;
  }
}

/** 移除单个缓存项 */
export const removeOfflineCacheItem = (id: string) => {
  const cache = getOfflineCache();
  const newCache = cache.filter((item) => item.id !== id);
  localStorage.setItem(OFFLINE_CACHE_KEY, JSON.stringify(newCache));
};

/** 清空离线缓存 */
export const clearOfflineCache = () => {
  localStorage.removeItem(OFFLINE_CACHE_KEY);
};

// 页面加载时自动同步
if (typeof window !== "undefined") {
  window.addEventListener("load", () => {
    if (checkNetworkStatus()) syncOfflineCache();
  });
  window.addEventListener("online", syncOfflineCache);
}
