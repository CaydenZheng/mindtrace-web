"use client";
// src/app/login/page.tsx — 登录/注册页面 (v2: 含免责声明)
import { PrivacyNotice } from "@/app/components/PrivacyNotice";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/app/components/ui/button";
import { Input } from "@/app/components/ui/input";
import { Checkbox } from "@/app/components/ui/checkbox";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/app/components/ui/card";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/app/components/ui/tabs";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/app/components/ui/dialog";
import { Sparkles, LogIn, UserPlus, AlertTriangle } from "lucide-react";
import { authApi, setToken } from "@/lib/api-client";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [nickname, setNickname] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [showDisclaimer, setShowDisclaimer] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleRegister = async () => {
    setError("");
    if (!username || !password) {
      setError("请填写用户名和密码");
      return;
    }
    if (!agreed) {
      setError("请先阅读并同意免责声明");
      return;
    }
    setLoading(true);
    try {
      const res = await authApi.register(
        username,
        password,
        nickname || undefined,
      );
      setToken(res.access_token);
      router.push("/");
    } catch (e: any) {
      setError(e.message || "注册失败");
    } finally {
      setLoading(false);
    }
  };

  const handleLogin = async () => {
    setError("");
    if (!username || !password) {
      setError("请填写用户名和密码");
      return;
    }
    if (!agreed) {
      setError("请先阅读并同意免责声明");
      return;
    }
    setLoading(true);
    try {
      const res = await authApi.login(username, password);
      setToken(res.access_token);
      router.push("/");
    } catch (e: any) {
      setError(e.message || "登录失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-[var(--morandi-blue)]/5 to-[var(--morandi-purple)]/10 p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <div className="flex items-center justify-center gap-2 mb-2">
            <Sparkles className="w-6 h-6 text-[var(--morandi-purple)]" />
            <CardTitle className="text-2xl">MindTrace 日迹</CardTitle>
          </div>
          <CardDescription>AI 反思引导 · 个人成长伴侣</CardDescription>
        </CardHeader>
        <CardContent>
          <Tabs defaultValue="login">
            <TabsList className="grid w-full grid-cols-2 mb-6">
              <TabsTrigger value="login">
                <LogIn className="w-4 h-4 mr-1" />
                登录
              </TabsTrigger>
              <TabsTrigger value="register">
                <UserPlus className="w-4 h-4 mr-1" />
                注册
              </TabsTrigger>
            </TabsList>

            <TabsContent value="login" className="space-y-4">
              <Input
                placeholder="用户名"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
              <Input
                type="password"
                placeholder="密码"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleLogin()}
              />
              {error && <p className="text-sm text-red-500">{error}</p>}

              {/* 免责声明 */}
              <div className="flex items-start gap-2 p-3 bg-amber-50 rounded-lg border border-amber-200">
                <Checkbox
                  id="agree-login"
                  checked={agreed}
                  onCheckedChange={(v) => setAgreed(!!v)}
                  className="mt-0.5"
                />
                <label
                  htmlFor="agree-login"
                  className="text-xs text-amber-700 leading-relaxed cursor-pointer"
                >
                  我已阅读并同意
                  <Dialog
                    open={showDisclaimer}
                    onOpenChange={setShowDisclaimer}
                  >
                    <DialogTrigger asChild>
                      <span className="text-[var(--morandi-purple)] underline cursor-pointer ml-1">
                        免责声明与使用须知
                      </span>
                    </DialogTrigger>
                    <DialogContent className="max-w-md max-h-[70vh] overflow-y-auto">
                      <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                          <AlertTriangle className="w-5 h-5 text-amber-500" />
                          免责声明与使用须知
                        </DialogTitle>
                        <DialogDescription asChild>
                          <div className="text-left space-y-3 text-sm text-[var(--foreground)]">
                            <p>
                              <strong>1. 非医疗建议</strong>
                              <br />
                              MindTrace 是 AI 驱动的反思引导工具，
                              <strong>
                                不提供任何医疗诊断、治疗建议或心理咨询服务
                              </strong>
                              。如有心理健康问题，请寻求专业医生帮助。
                            </p>
                            <p>
                              <strong>2. AI 局限性</strong>
                              <br />
                              AI
                              生成的内容可能存在不准确之处，仅供反思参考，不应作为人生决策的唯一依据。
                            </p>
                            <PrivacyNotice />
                            <p>
                              <strong>4. 使用规范</strong>
                              <br />
                              禁止利用本工具生成违法、暴力、自残等有害内容。系统内置安全审批，违规内容将被拦截。
                            </p>
                            <hr />
                            <p className="text-xs text-[var(--muted-foreground)]">
                              📞 全国心理援助热线：<strong>400-161-9995</strong>
                              （24小时）
                            </p>
                          </div>
                        </DialogDescription>
                      </DialogHeader>
                    </DialogContent>
                  </Dialog>
                </label>
              </div>

              <Button
                className="w-full bg-[var(--morandi-purple)] hover:bg-[var(--morandi-purple)]/90"
                onClick={handleLogin}
                disabled={loading}
              >
                {loading ? "登录中..." : "登录"}
              </Button>
            </TabsContent>

            <TabsContent value="register" className="space-y-4">
              <Input
                placeholder="用户名（至少3位）"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
              <Input
                placeholder="昵称（可选）"
                value={nickname}
                onChange={(e) => setNickname(e.target.value)}
              />
              <Input
                type="password"
                placeholder="密码（至少6位）"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleRegister()}
              />
              {error && <p className="text-sm text-red-500">{error}</p>}

              <div className="flex items-start gap-2 p-3 bg-amber-50 rounded-lg border border-amber-200">
                <Checkbox
                  id="agree-register"
                  checked={agreed}
                  onCheckedChange={(v) => setAgreed(!!v)}
                  className="mt-0.5"
                />
                <label
                  htmlFor="agree-register"
                  className="text-xs text-amber-700 leading-relaxed cursor-pointer"
                >
                  我已阅读并同意
                  <Dialog
                    open={showDisclaimer}
                    onOpenChange={setShowDisclaimer}
                  >
                    <DialogTrigger asChild>
                      <span className="text-[var(--morandi-purple)] underline cursor-pointer ml-1">
                        免责声明与使用须知
                      </span>
                    </DialogTrigger>
                    <DialogContent className="max-w-md max-h-[70vh] overflow-y-auto">
                      <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                          <AlertTriangle className="w-5 h-5 text-amber-500" />
                          免责声明与使用须知
                        </DialogTitle>
                        <DialogDescription asChild>
                          <div className="text-left space-y-3 text-sm text-[var(--foreground)]">
                            <p>
                              <strong>1. 非医疗建议</strong>
                              <br />
                              MindTrace 是 AI 驱动的反思引导工具，
                              <strong>
                                不提供任何医疗诊断、治疗建议或心理咨询服务
                              </strong>
                              。如有心理健康问题，请寻求专业医生帮助。
                            </p>
                            <p>
                              <strong>2. AI 局限性</strong>
                              <br />
                              AI
                              生成的内容可能存在不准确之处，仅供反思参考，不应作为人生决策的唯一依据。
                            </p>
                            <PrivacyNotice />
                            <p>
                              <strong>4. 使用规范</strong>
                              <br />
                              禁止利用本工具生成违法、暴力、自残等有害内容。系统内置安全审批，违规内容将被拦截。
                            </p>
                            <hr />
                            <p className="text-xs text-[var(--muted-foreground)]">
                              📞 全国心理援助热线：<strong>400-161-9995</strong>
                              （24小时）
                            </p>
                          </div>
                        </DialogDescription>
                      </DialogHeader>
                    </DialogContent>
                  </Dialog>
                </label>
              </div>

              <Button
                className="w-full bg-[var(--morandi-green)] hover:bg-[var(--morandi-green)]/90"
                onClick={handleRegister}
                disabled={loading}
              >
                {loading ? "注册中..." : "创建账户"}
              </Button>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>
    </div>
  );
}
