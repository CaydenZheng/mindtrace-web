"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Draft, loadDraft } from "./draft";

// Small local drafts are written after each edit; no debounce window to lose.
export function useDraftPersistence(key: string | null, draft: Draft | null) {
  const [status, setStatus] = useState("");
  const contentKey = draft ? JSON.stringify({ ...draft, savedAt: 0 }) : "";
  const latest = useRef(draft);
  useLayoutEffect(() => {
    latest.current = draft;
  }, [draft]);
  const storage = useRef<{ key: string; expected: string | null } | null>(null);
  const stopped = useRef(false);

  const persist = useCallback(
    (remove = false) => {
      if (!key || (!remove && (stopped.current || !latest.current)))
        return true;
      try {
        const raw = localStorage.getItem(key);
        if (!storage.current || storage.current.key !== key)
          storage.current = { key, expected: raw };
        if (raw !== storage.current.expected) {
          setStatus("另一页面已修改草稿，本页未覆盖它；请复制保留当前输入。");
          return false;
        }
        const empty =
          !latest.current?.title &&
          !latest.current?.content &&
          latest.current?.revision === undefined;
        const next =
          remove || empty
            ? null
            : JSON.stringify({ ...latest.current, savedAt: Date.now() });
        if (next === null) localStorage.removeItem(key);
        else localStorage.setItem(key, next);
        storage.current.expected = next;
        setStatus(next === null ? "" : "草稿已保存到此浏览器");
        return true;
      } catch {
        setStatus(
          remove
            ? "本地草稿未能清除，请检查浏览器存储。"
            : "草稿未能保存到此浏览器，请勿关闭页面，并复制保留输入。",
        );
        return false;
      }
    },
    [key],
  );

  useEffect(() => {
    stopped.current = false;
    if (!key) return;
    try {
      loadDraft(key); // Expiry cleanup belongs to this page, not a competing writer.
      storage.current = { key, expected: localStorage.getItem(key) };
    } catch {
      storage.current = null;
    }
    const flush = () => {
      persist();
    };
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (
        stopped.current ||
        !latest.current ||
        (!latest.current.title &&
          !latest.current.content &&
          latest.current.revision === undefined)
      )
        return;
      persist();
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("pagehide", flush);
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("visibilitychange", flush);
    return () => {
      persist();
      window.removeEventListener("pagehide", flush);
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("visibilitychange", flush);
    };
  }, [key, persist]);

  useEffect(() => {
    if (!contentKey) return;
    if (!key) return;
    persist();
  }, [contentKey, key, persist]);

  const discard = useCallback(() => {
    const cleared = persist(true);
    stopped.current = cleared; // Failed removal must leave the editor and protection active.
    return cleared;
  }, [persist]);
  const resume = useCallback(() => {
    stopped.current = false;
  }, []);
  return {
    status:
      !key && contentKey
        ? "无法确定草稿所属账户，请复制保留输入后重新登录。"
        : status,
    flush: persist,
    discard,
    resume,
  };
}
