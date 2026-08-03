"use client";
// src/app/ai-chat/page.tsx — AI 深度对话（开发中）
import { Bot, ArrowLeft } from "lucide-react";
import { Button } from "@/app/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/app/components/ui/card";
import { useRouter } from "next/navigation";

export default function AiChatPage() {
  const router = useRouter();

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-[var(--morandi-blue)]/5 to-[var(--morandi-purple)]/10 p-4">
      <Card className="w-full max-w-md text-center">
        <CardHeader>
          <Bot className="w-12 h-12 mx-auto mb-2 text-[var(--morandi-purple)]" />
          <CardTitle>AI 深度对话</CardTitle>
          <CardDescription>与 AI 进行结构化、可追溯的深度反思对话</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="p-4 bg-amber-50 rounded-lg border border-amber-200 text-left">
            <p className="text-sm text-amber-700 font-medium mb-2">🚧 功能规划中</p>
            <ul className="text-xs text-amber-600 space-y-1">
              <li>• 基于用户画像的多轮对话</li>
              <li>• 结构化 Prompt 引导（ask → analyze → summarize）</li>
              <li>• Harness 质量评估 + 兜底降级</li>
              <li>• 对话内容持久化存储</li>
            </ul>
          </div>
          <Button
            variant="outline"
            className="w-full"
            onClick={() => router.back()}
          >
            <ArrowLeft className="w-4 h-4 mr-1" />返回
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
