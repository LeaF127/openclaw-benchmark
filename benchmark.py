#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LLM API 压力测试脚本
适用于 OpenClaw + Qwen 等兼容 OpenAI API 的大模型服务部署

指标：
  - 总吞吐量 (tokens/s)
  - 首Token延迟 TTFT (Time To First Token)
  - 单请求完整延迟 (End-to-End Latency)
  - 请求成功率
  - P50 / P90 / P99 分位延迟
"""

import asyncio
import aiohttp
import time
import json
import argparse
import statistics
import sys
from dataclasses import dataclass, field
from typing import List, Optional
from datetime import datetime


# ─────────────────────────────────────────────
#  数据结构
# ─────────────────────────────────────────────

@dataclass
class RequestResult:
    success: bool
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    ttft: float = 0.0           # Time To First Token (s)
    e2e_latency: float = 0.0    # End-to-End 总延迟 (s)
    error: str = ""
    start_time: float = 0.0


@dataclass
class BenchmarkConfig:
    base_url: str = "http://localhost:8000"
    model: str = "Qwen/Qwen2.5-7B-Instruct"
    api_key: str = "EMPTY"
    concurrency: int = 10
    total_requests: int = 100
    max_tokens: int = 512
    temperature: float = 0.7
    stream: bool = True
    timeout: int = 120
    prompts: List[str] = field(default_factory=lambda: [
        "用三句话介绍一下人工智能的发展历史。",
        "请解释量子计算的基本原理。",
        "写一首关于春天的五言绝句。",
        "如何用Python实现一个简单的排序算法？",
        "大语言模型和传统NLP有什么区别？",
        "请描述云计算的三种服务模式。",
        "解释一下Transformer架构的注意力机制。",
        "什么是强化学习？举一个实际应用例子。",
    ])


# ─────────────────────────────────────────────
#  单次请求（Streaming 模式）
# ─────────────────────────────────────────────

async def send_request_stream(
    session: aiohttp.ClientSession,
    config: BenchmarkConfig,
    prompt: str,
    req_id: int
) -> RequestResult:
    url = f"{config.base_url}/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {config.api_key}",
    }
    payload = {
        "model": config.model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": config.max_tokens,
        "temperature": config.temperature,
        "stream": True,
    }

    start = time.perf_counter()
    ttft = 0.0
    completion_tokens = 0
    prompt_tokens = 0
    first_token_received = False

    try:
        async with session.post(
            url, json=payload, headers=headers,
            timeout=aiohttp.ClientTimeout(total=config.timeout)
        ) as resp:
            if resp.status != 200:
                body = await resp.text()
                return RequestResult(
                    success=False,
                    error=f"HTTP {resp.status}: {body[:200]}",
                    start_time=start
                )

            async for raw_line in resp.content:
                line = raw_line.decode("utf-8").strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break

                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                # 首 token 计时
                if not first_token_received:
                    choices = chunk.get("choices", [])
                    if choices:
                        delta = choices[0].get("delta", {})
                        if delta.get("content"):
                            ttft = time.perf_counter() - start
                            first_token_received = True

                # 最后一个 chunk 携带 usage
                usage = chunk.get("usage")
                if usage:
                    prompt_tokens = usage.get("prompt_tokens", 0)
                    completion_tokens = usage.get("completion_tokens", 0)

        e2e = time.perf_counter() - start
        return RequestResult(
            success=True,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            ttft=ttft,
            e2e_latency=e2e,
            start_time=start,
        )

    except asyncio.TimeoutError:
        return RequestResult(success=False, error="Timeout", start_time=start)
    except Exception as e:
        return RequestResult(success=False, error=str(e), start_time=start)


# ─────────────────────────────────────────────
#  单次请求（Non-Streaming 模式）
# ─────────────────────────────────────────────

async def send_request_non_stream(
    session: aiohttp.ClientSession,
    config: BenchmarkConfig,
    prompt: str,
    req_id: int
) -> RequestResult:
    url = f"{config.base_url}/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {config.api_key}",
    }
    payload = {
        "model": config.model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": config.max_tokens,
        "temperature": config.temperature,
        "stream": False,
    }

    start = time.perf_counter()
    try:
        async with session.post(
            url, json=payload, headers=headers,
            timeout=aiohttp.ClientTimeout(total=config.timeout)
        ) as resp:
            if resp.status != 200:
                body = await resp.text()
                return RequestResult(
                    success=False,
                    error=f"HTTP {resp.status}: {body[:200]}",
                    start_time=start
                )
            data = await resp.json()
            e2e = time.perf_counter() - start
            usage = data.get("usage", {})
            return RequestResult(
                success=True,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                total_tokens=usage.get("total_tokens", 0),
                ttft=e2e,       # non-stream 模式下 TTFT ≈ E2E
                e2e_latency=e2e,
                start_time=start,
            )
    except asyncio.TimeoutError:
        return RequestResult(success=False, error="Timeout", start_time=start)
    except Exception as e:
        return RequestResult(success=False, error=str(e), start_time=start)


# ─────────────────────────────────────────────
#  并发控制器
# ─────────────────────────────────────────────

async def run_benchmark(config: BenchmarkConfig) -> List[RequestResult]:
    semaphore = asyncio.Semaphore(config.concurrency)
    results: List[RequestResult] = []
    completed = 0

    send_fn = send_request_stream if config.stream else send_request_non_stream

    connector = aiohttp.TCPConnector(limit=config.concurrency * 2)
    async with aiohttp.ClientSession(connector=connector) as session:

        async def task_wrapper(req_id: int):
            nonlocal completed
            prompt = config.prompts[req_id % len(config.prompts)]
            async with semaphore:
                result = await send_fn(session, config, prompt, req_id)
            results.append(result)
            completed += 1
            status = "✓" if result.success else "✗"
            print(
                f"\r  进度: {completed}/{config.total_requests}  "
                f"{status} #{req_id:04d}  "
                f"延迟={result.e2e_latency:.2f}s  "
                f"token={result.completion_tokens}",
                end="", flush=True
            )

        tasks = [task_wrapper(i) for i in range(config.total_requests)]
        await asyncio.gather(*tasks)

    print()  # 换行
    return results


# ─────────────────────────────────────────────
#  统计计算
# ─────────────────────────────────────────────

def percentile(data: list, p: float) -> float:
    if not data:
        return 0.0
    sorted_data = sorted(data)
    idx = int(len(sorted_data) * p / 100)
    idx = min(idx, len(sorted_data) - 1)
    return sorted_data[idx]


def compute_stats(results: List[RequestResult], wall_time: float) -> dict:
    successful = [r for r in results if r.success]
    failed = [r for r in results if not r.success]

    total_requests = len(results)
    success_count = len(successful)
    fail_count = len(failed)
    success_rate = success_count / total_requests * 100 if total_requests else 0

    # token 统计
    total_completion_tokens = sum(r.completion_tokens for r in successful)
    total_prompt_tokens = sum(r.prompt_tokens for r in successful)
    throughput_tokens_per_sec = total_completion_tokens / wall_time if wall_time > 0 else 0
    throughput_req_per_sec = success_count / wall_time if wall_time > 0 else 0

    # 延迟统计
    e2e_latencies = [r.e2e_latency for r in successful]
    ttft_latencies = [r.ttft for r in successful if r.ttft > 0]

    stats = {
        "总请求数": total_requests,
        "成功请求数": success_count,
        "失败请求数": fail_count,
        "成功率": f"{success_rate:.1f}%",
        "总耗时(s)": f"{wall_time:.2f}",
        # 吞吐
        "吞吐量_请求/秒(RPS)": f"{throughput_req_per_sec:.2f}",
        "吞吐量_Token/秒": f"{throughput_tokens_per_sec:.1f}",
        "总生成Token数": total_completion_tokens,
        "总输入Token数": total_prompt_tokens,
        # 延迟
        "E2E延迟_均值(s)": f"{statistics.mean(e2e_latencies):.3f}" if e2e_latencies else "N/A",
        "E2E延迟_中位数(s)": f"{statistics.median(e2e_latencies):.3f}" if e2e_latencies else "N/A",
        "E2E延迟_P90(s)": f"{percentile(e2e_latencies, 90):.3f}" if e2e_latencies else "N/A",
        "E2E延迟_P99(s)": f"{percentile(e2e_latencies, 99):.3f}" if e2e_latencies else "N/A",
        "E2E延迟_最小(s)": f"{min(e2e_latencies):.3f}" if e2e_latencies else "N/A",
        "E2E延迟_最大(s)": f"{max(e2e_latencies):.3f}" if e2e_latencies else "N/A",
        # TTFT
        "TTFT_均值(s)": f"{statistics.mean(ttft_latencies):.3f}" if ttft_latencies else "N/A",
        "TTFT_P90(s)": f"{percentile(ttft_latencies, 90):.3f}" if ttft_latencies else "N/A",
        "TTFT_P99(s)": f"{percentile(ttft_latencies, 99):.3f}" if ttft_latencies else "N/A",
    }

    # 错误汇总
    if failed:
        error_counts: dict = {}
        for r in failed:
            key = r.error[:80]
            error_counts[key] = error_counts.get(key, 0) + 1
        stats["错误类型"] = error_counts

    return stats


# ─────────────────────────────────────────────
#  输出报告
# ─────────────────────────────────────────────

def print_report(stats: dict, config: BenchmarkConfig):
    width = 60
    sep = "─" * width

    print(f"\n{'═' * width}")
    print(f"  LLM 压力测试报告  |  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'═' * width}")
    print(f"  服务地址  : {config.base_url}")
    print(f"  模型      : {config.model}")
    print(f"  并发数    : {config.concurrency}")
    print(f"  总请求数  : {config.total_requests}")
    print(f"  最大Token : {config.max_tokens}")
    print(f"  流式模式  : {'开启' if config.stream else '关闭'}")
    print(sep)

    sections = {
        "📊 请求概览": ["总请求数", "成功请求数", "失败请求数", "成功率", "总耗时(s)"],
        "🚀 吞吐量":   ["吞吐量_请求/秒(RPS)", "吞吐量_Token/秒", "总生成Token数", "总输入Token数"],
        "⏱  端到端延迟 (E2E)": ["E2E延迟_均值(s)", "E2E延迟_中位数(s)", "E2E延迟_P90(s)", "E2E延迟_P99(s)", "E2E延迟_最小(s)", "E2E延迟_最大(s)"],
        "⚡ 首Token延迟 (TTFT)": ["TTFT_均值(s)", "TTFT_P90(s)", "TTFT_P99(s)"],
    }

    for section, keys in sections.items():
        print(f"\n  {section}")
        print(f"  {sep}")
        for k in keys:
            v = stats.get(k, "N/A")
            print(f"    {k:<30} {v}")

    if "错误类型" in stats:
        print(f"\n  ⚠️  错误详情")
        print(f"  {sep}")
        for err, cnt in stats["错误类型"].items():
            print(f"    [{cnt}次] {err}")

    print(f"\n{'═' * width}\n")


def save_report(stats: dict, config: BenchmarkConfig, output_path: str):
    """保存 JSON 格式的详细报告"""
    report = {
        "timestamp": datetime.now().isoformat(),
        "config": {
            "base_url": config.base_url,
            "model": config.model,
            "concurrency": config.concurrency,
            "total_requests": config.total_requests,
            "max_tokens": config.max_tokens,
            "stream": config.stream,
        },
        "stats": stats
    }
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"  📄 详细报告已保存至: {output_path}")


# ─────────────────────────────────────────────
#  CLI 入口
# ─────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="LLM API 压力测试工具 (OpenAI 兼容接口)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例用法:
  # 基础测试（10并发，100请求）
  python benchmark.py --url http://your-server:8000 --concurrency 10 --requests 100

  # 自定义模型和更高并发
  python benchmark.py --url http://your-server:8000 \\
      --model Qwen/Qwen2.5-7B-Instruct \\
      --concurrency 32 --requests 500 --max-tokens 256

  # 禁用流式、保存报告
  python benchmark.py --url http://your-server:8000 \\
      --no-stream --output report.json

  # 快速冒烟测试
  python benchmark.py --url http://your-server:8000 \\
      --concurrency 1 --requests 5
        """
    )

    parser.add_argument("--url", default="http://localhost:8000",
                        help="服务地址 (默认: http://localhost:8000)")
    parser.add_argument("--model", default="Qwen/Qwen2.5-7B-Instruct",
                        help="模型名称")
    parser.add_argument("--api-key", default="EMPTY",
                        help="API Key (默认: EMPTY)")
    parser.add_argument("-c", "--concurrency", type=int, default=10,
                        help="并发请求数 (默认: 10)")
    parser.add_argument("-n", "--requests", type=int, default=100,
                        help="总请求数 (默认: 100)")
    parser.add_argument("--max-tokens", type=int, default=512,
                        help="每次请求最大生成Token数 (默认: 512)")
    parser.add_argument("--temperature", type=float, default=0.7,
                        help="生成温度 (默认: 0.7)")
    parser.add_argument("--no-stream", action="store_true",
                        help="禁用流式输出（默认开启流式）")
    parser.add_argument("--timeout", type=int, default=120,
                        help="单请求超时秒数 (默认: 120)")
    parser.add_argument("--output", default="",
                        help="保存 JSON 报告到文件（可选）")
    parser.add_argument("--warmup", type=int, default=3,
                        help="预热请求数，不计入统计 (默认: 3)")

    return parser.parse_args()


async def main():
    args = parse_args()

    config = BenchmarkConfig(
        base_url=args.url.rstrip("/"),
        model=args.model,
        api_key=args.api_key,
        concurrency=args.concurrency,
        total_requests=args.requests,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        stream=not args.no_stream,
        timeout=args.timeout,
    )

    print(f"\n{'═' * 60}")
    print(f"  🔥 LLM 压力测试启动")
    print(f"  目标: {config.base_url}  模型: {config.model}")
    print(f"  并发: {config.concurrency}  总量: {config.total_requests}  MaxToken: {config.max_tokens}")
    print(f"{'═' * 60}")

    # ── 预热阶段 ──
    if args.warmup > 0:
        print(f"\n  🔆 预热中（{args.warmup} 个请求，不计入统计）...")
        warmup_config = BenchmarkConfig(
            **{k: v for k, v in config.__dict__.items()}
        )
        warmup_config.total_requests = args.warmup
        warmup_config.concurrency = min(args.warmup, config.concurrency)
        await run_benchmark(warmup_config)
        print("  ✅ 预热完成\n")

    # ── 正式压测 ──
    print(f"  🚀 开始正式压测...")
    wall_start = time.perf_counter()
    results = await run_benchmark(config)
    wall_time = time.perf_counter() - wall_start

    # ── 统计与报告 ──
    stats = compute_stats(results, wall_time)
    print_report(stats, config)

    if args.output:
        save_report(stats, config, args.output)

    # 返回非零退出码（如成功率过低）
    success_count = stats["成功请求数"]
    total = stats["总请求数"]
    if success_count / total < 0.8:
        print("  ⚠️  成功率低于 80%，请检查服务状态！")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
