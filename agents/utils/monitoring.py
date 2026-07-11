"""轻量级指标收集器：记录重试、超时、失败次数。

设计目标：
  · 让「哪些操作最常失败」一目了然，辅助调试和配置调优
  · 零外部依赖，纯内存计数，不阻塞业务流程
  · asyncio 单线程模型下计数安全；to_thread 的工具调用也只做自增，可接受

使用示例：
    from utils.monitoring import metrics

    # 在异常处理处埋点
    metrics.log_retry('supervisor_node')
    metrics.log_timeout('hr_email_graph')
    metrics.log_failure('web_search')

    # 查看汇总
    print(metrics.get_summary())
"""
from collections import defaultdict
from typing import Dict


class MetricsCollector:
    """关键操作指标收集（进程级单例）。"""

    def __init__(self):
        self._total: Dict[str, int] = defaultdict(int)
        self._retries: Dict[str, int] = defaultdict(int)
        self._timeouts: Dict[str, int] = defaultdict(int)
        self._failures: Dict[str, int] = defaultdict(int)

    def log_call(self, operation: str) -> None:
        """记录一次调用（无论成功失败）。"""
        self._total[operation] += 1

    def log_retry(self, operation: str) -> None:
        """记录一次重试。"""
        self._retries[operation] += 1

    def log_timeout(self, operation: str) -> None:
        """记录一次超时。"""
        self._timeouts[operation] += 1

    def log_failure(self, operation: str) -> None:
        """记录一次最终失败（重试耗尽或不可恢复异常）。"""
        self._failures[operation] += 1

    def get_summary(self) -> dict:
        """返回所有指标的快照，按失败次数降序。"""
        all_ops = set(self._total) | set(self._failures) | set(self._retries) | set(self._timeouts)
        rows = []
        for op in all_ops:
            rows.append({
                'operation': op,
                'total': self._total[op],
                'retries': self._retries[op],
                'timeouts': self._timeouts[op],
                'failures': self._failures[op],
            })
        rows.sort(key=lambda x: x['failures'], reverse=True)
        return {'operations': rows}

    def reset(self) -> None:
        """清空所有指标（测试用）。"""
        self._total.clear()
        self._retries.clear()
        self._timeouts.clear()
        self._failures.clear()


# 模块级单例
metrics = MetricsCollector()


__all__ = ['metrics', 'MetricsCollector']
