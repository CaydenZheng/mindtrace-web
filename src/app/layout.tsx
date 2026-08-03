"use client";
import "./globals.css";
import { Toaster } from "sonner";
import { ErrorBoundary } from "@/app/components/ErrorBoundary";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="bg-background min-h-screen">
        <ErrorBoundary>
          {children}
        </ErrorBoundary>

        <Toaster
          position="top-right"
          toastOptions={{
            duration: 3000,
            style: {
              backgroundColor: "white",
              border: "1px solid var(--border)",
              borderRadius: "8px",
              padding: "12px 16px",
            },
          }}
        />
      </body>
    </html>
  );
}
