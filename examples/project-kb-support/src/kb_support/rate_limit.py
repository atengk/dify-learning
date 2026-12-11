"""
基于访客维度的线程安全滑动窗口限流器。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
import math
import threading
import time


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """单次限流判定结果。"""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class SlidingWindowRateLimiter:
    """面向访客会话标识的内存态线程安全滑动窗口限流器。"""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests <= 0:
            raise ValueError("max_requests 必须大于 0")
        if window_seconds <= 0:
            raise ValueError("window_seconds 必须大于 0")
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_consume(self, key: str) -> RateLimitDecision:
        """
        检查指定访客在当前时间窗口内是否允许消费 1 次对话配额。

        Args:
            key: 访客唯一标识（如 X-Visitor-Id）。

        Returns:
            包含是否放行、剩余配额与 Retry-After 秒数的判定结构。
        """
        bucket_key = key.strip() or "visitor-default"
        now = self._clock()
        cutoff = now - self._window_seconds

        with self._lock:
            timestamps = self._buckets.setdefault(bucket_key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self._max_requests:
                oldest = timestamps[0]
                retry_after = max(1, int(math.ceil(self._window_seconds - (now - oldest))))
                return RateLimitDecision(
                    allowed=False,
                    limit=self._max_requests,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            timestamps.append(now)
            remaining = max(0, self._max_requests - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                limit=self._max_requests,
                remaining=remaining,
                retry_after_seconds=0,
            )

    def reset(self) -> None:
        """清空全部限流计数窗口（用于演示或测试环境复位）。"""
        with self._lock:
            self._buckets.clear()
