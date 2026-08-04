"""
middleware/rate_limit.py — 登录/注册 IP 限流（P1-11，防爆破/撞库）

内存滑动窗口，按 (IP, 分组) 分桶；只保护 auth 端点，不干预 AI 请求
（AI 侧限流走 ai/hooks.py 的 RateLimitHook，按 user+request_type 分桶）。
"""
import time
from collections import defaultdict
from typing import DefaultDict, List

from fastapi import HTTPException, Request


class IPRateLimiter:
    """内存滑动窗口限流器"""

    def __init__(self, max_requests: int = 10, window_seconds: int = 60):
        self._max = max_requests
        self._window = window_seconds
        self._store: DefaultDict[str, List[float]] = defaultdict(list)

    def check(self, ip: str, group: str = "auth") -> None:
        """超限抛 429；未超限记录本次请求时间"""
        now = time.time()
        key = f"{ip}:{group}"
        bucket = [t for t in self._store[key] if now - t < self._window]
        if len(bucket) >= self._max:
            retry_after = int(self._window - (now - bucket[0])) + 1
            raise HTTPException(
                status_code=429,
                detail=f"请求过于频繁，请 {retry_after} 秒后再试",
            )
        bucket.append(now)
        self._store[key] = bucket

    def reset(self) -> None:
        """清空所有桶（测试用）"""
        self._store.clear()


# 登录/注册：每 IP 每 60 秒最多 10 次（防暴力破解/撞库）
auth_limiter = IPRateLimiter(max_requests=10, window_seconds=60)


def rate_limit_auth(request: Request) -> None:
    """FastAPI 依赖：对 register/login 按 IP 限流"""
    ip = request.client.host if request.client else "unknown"
    auth_limiter.check(ip, "auth")
