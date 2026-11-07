"use client";
// src/app/components/AuthGuard.tsx — 路由守卫：未登录强制跳转
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getToken, authApi } from "@/lib/api-client";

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
        await authApi.me();
        setValid(true);
      } catch {
        setValid(false);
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

  if (!valid)
    return (
      <div className="min-h-screen flex flex-col gap-3 items-center justify-center">
        <p>暂时无法验证登录状态，请检查网络后重试。</p>
        <button onClick={() => window.location.reload()}>重试</button>
      </div>
    );

  return <>{children}</>;
}
