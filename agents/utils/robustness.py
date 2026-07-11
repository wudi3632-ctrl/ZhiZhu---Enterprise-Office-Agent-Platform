"""通用健壮性工具：异步重试（指数退避）、超时控制、安全执行。

设计目标：
  · 让 LLM 调用、工具调用、网络 IO 都有重试 + 超时保护
  · 装饰器/包装函数风格，零侵入接入现有代码
  · 重试次数和超时时长全部从 agent_config 读取，可由 .env 覆盖

使用示例：
    from utils.robustness import async_retry, async_timeout, RetryError

    @async_retry(max_attempts=3, initial_delay=1.0)
    async def call_llm(messages):
        return await llm.ainvoke(messages)

    # 或者把重试和超时组合：
    try:
        result = await async_timeout(
            call_llm(messages),
            timeout_seconds=30
        )
    except (TimeoutError, RetryError) as e:
        # 降级处理
        ...
"""
import asyncio
import functools
import logging
from typing import Callable, Tuple, TypeVar, Any

from utils.monitoring import metrics

logger = logging.getLogger(__name__)

T = TypeVar('T')


class RetryError(Exception):
    """重试全部失败后抛出。保留最后一次原始异常方便上层诊断。"""
    def __init__(self, message: str, attempts: int, last_error: Exception):
        super().__init__(message)
        self.attempts = attempts
        self.last_error = last_error


def async_retry(
    max_attempts: int = 3,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0,
    max_delay: float = 60.0,
    retry_on: Tuple[type, ...] = (Exception,),
):
    """异步重试装饰器（指数退避）。

    参数：
        max_attempts:    最大尝试次数（含首次，total = max_attempts）
        initial_delay:   首次失败后的等待秒数
        backoff_factor:  每次重试后延迟乘以这个因子
        max_delay:       单次等待上限（避免指数爆炸）
        retry_on:        哪些异常才重试；默认任何 Exception

    行为：
        · 首次调用失败 → 进入重试循环
        · 每次重试前等待 delay = min(initial_delay * backoff**n, max_delay)
        · 全部失败 → 抛 RetryError（保留 last_error）
        · 不重试的异常（不在 retry_on 里）→ 立即向上抛

    注意：被装饰的函数必须是 async。
    """
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            delay = initial_delay
            last_error: Exception = RuntimeError("Unreachable")

            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except retry_on as e:
                    last_error = e
                    if attempt >= max_attempts:
                        metrics.log_failure(func.__name__)
                        logger.error(
                            f"[{func.__name__}] 重试 {max_attempts} 次后仍失败: "
                            f"{type(e).__name__}: {e}"
                        )
                        raise RetryError(
                            f"{func.__name__} 重试 {max_attempts} 次失败",
                            attempts=max_attempts,
                            last_error=e,
                        )
                    metrics.log_retry(func.__name__)
                    logger.warning(
                        f"[{func.__name__}] 第 {attempt}/{max_attempts} 次失败，"
                        f"{delay:.1f}s 后重试: {type(e).__name__}: {e}"
                    )
                    await asyncio.sleep(delay)
                    delay = min(delay * backoff_factor, max_delay)

            raise RuntimeError("async_retry: unreachable branch")
        return wrapper
    return decorator


async def async_timeout(coro: Any, timeout_seconds: float) -> Any:
    """异步超时包装。

    用法：
        result = await async_timeout(some_coro(), timeout_seconds=30)

    超时后抛 TimeoutError（不是 asyncio.TimeoutError，方便上层统一捕获）。
    """
    try:
        return await asyncio.wait_for(coro, timeout=timeout_seconds)
    except asyncio.TimeoutError:
        op_name = getattr(getattr(coro, 'cr_frame', None), 'co_name', None) or 'unknown'
        metrics.log_timeout(op_name)
        logger.error(f"[async_timeout] {op_name} 操作超时 ({timeout_seconds}s)")
        raise TimeoutError(f"操作超时 ({timeout_seconds}s)")


def with_timeout(timeout_seconds: float):
    """装饰器形式的超时控制，给 async 函数用。

    用法：
        @with_timeout(30)
        async def my_func(...): ...
    """
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await async_timeout(func(*args, **kwargs), timeout_seconds)
        return wrapper
    return decorator


async def run_with_timeout_and_retry(
    coro_factory: Callable[[], Any],
    *,
    max_attempts: int = 3,
    timeout_seconds: float = 30.0,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0,
    max_delay: float = 60.0,
    retry_on: Tuple[type, ...] = (Exception,),
) -> Any:
    """一次性把「超时 + 重试」套在一个协程上。

    coro_factory 是「返回新协程的可调用对象」而不是协程本身——
    因为协程只能 await 一次，重试需要每次重新构造。

    用法：
        result = await run_with_timeout_and_retry(
            lambda: llm.ainvoke(messages),
            max_attempts=3,
            timeout_seconds=30,
        )
    """
    delay = initial_delay
    last_error: Exception = RuntimeError("Unreachable")

    for attempt in range(1, max_attempts + 1):
        try:
            return await async_timeout(coro_factory(), timeout_seconds)
        except retry_on as e:
            last_error = e
            if attempt >= max_attempts:
                metrics.log_failure('run_with_timeout_and_retry')
                logger.error(
                    f"[run_with_timeout_and_retry] 重试 {max_attempts} 次后仍失败: "
                    f"{type(e).__name__}: {e}"
                )
                raise RetryError(
                    f"重试 {max_attempts} 次失败",
                    attempts=max_attempts,
                    last_error=e,
                )
            metrics.log_retry('run_with_timeout_and_retry')
            logger.warning(
                f"[run_with_timeout_and_retry] 第 {attempt}/{max_attempts} 次 "
                f"(timeout={timeout_seconds}s) 失败，{delay:.1f}s 后重试: "
                f"{type(e).__name__}: {e}"
            )
            await asyncio.sleep(delay)
            delay = min(delay * backoff_factor, max_delay)

    raise RuntimeError("unreachable")


__all__ = [
    'RetryError',
    'async_retry',
    'async_timeout',
    'with_timeout',
    'run_with_timeout_and_retry',
]
