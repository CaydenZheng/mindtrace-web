import { toast } from "sonner";

/**
 * 全局错误提示（背景改为白色，其他不变）
 */
export const showErrorToast = (message: string) => {
  toast.error(message, {
    position: "top-right",
    duration: 3000,
    style: {
      backgroundColor: "#FFFFFF", // 改为纯白背景
      color: "var(--destructive)",
      border: "1px solid var(--destructive)/20",
      boxShadow: "0 2px 8px rgba(0,0,0,0.08)", // 新增轻微阴影，提升辨识度（可选）
    },
  });
};

/**
 * 全局成功提示（背景改为白色，其他不变）
 */
export const showSuccessToast = (message: string) => {
  toast.success(message, {
    position: "top-right",
    duration: 2000,
    style: {
      backgroundColor: "#FFFFFF", // 改为纯白背景
      color: "var(--morandi-green)",
      border: "1px solid var(--morandi-green)/20",
      boxShadow: "0 2px 8px rgba(0,0,0,0.08)", // 新增轻微阴影，提升辨识度（可选）
    },
  });
};

// 以下代码保持不变
export const wrapApiRequest = async <T>(
  fn: () => Promise<T>,
  errorMessage: string = "操作失败，请重试"
): Promise<T | null> => {
  try {
    return await fn();
  } catch (error) {
    console.error(errorMessage, error);
    showErrorToast(`${errorMessage}：${(error as Error).message}`);
    return null;
  }
};

export const checkNetworkStatus = (): boolean => {
  if (typeof window === "undefined") return true;
  return window.navigator.onLine;
};

export const listenNetworkStatus = (callback: (isOnline: boolean) => void): (() => void) => {
  const handleOnline = () => callback(true);
  const handleOffline = () => callback(false);

  if (typeof window !== "undefined") {
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
  }

  return () => {
    if (typeof window !== "undefined") {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    }
  };
};