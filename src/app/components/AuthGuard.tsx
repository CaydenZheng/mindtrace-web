"use client";
// src/app/components/AuthGuard.tsx — 路由守卫：未登录强制跳转
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getToken } from "@/lib/api-client";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [checked, setChecked] = useState(false);
  const [valid, setValid] = useState(false);

  useEffect(() => {
    const check = async () => {
      const token = getToken();
      if (!token) {
        router.replace("/login");
        return;
      }

      try {
        const res = await fetch(`${API_BASE}/api/auth/me`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          setValid(true);
        } else {
          // token 无效/过期
          localStorage.removeItem("mindtrace_token");
          router.replace("/login");
          return;
        }
      } catch {
        // 网络不通也放行（离线模式）
        setValid(true);
      }
      setChecked(true);
    };
    check();
  }, [router]);

  if (!checked) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin w-8 h-8 border-2 border-[var(--morandi-purple)] border-t-transparent rounded-full" />
      </div>
    );
  }

  if (!valid) return null;

  return <>{children}</>;
}
