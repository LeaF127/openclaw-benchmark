#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
将 benchmark.py 输出的 JSON 报告转换为 HTML 可视化报告
用法: python benchmark_report.py report.json
"""

import json
import sys
import os
from datetime import datetime


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>LLM 压力测试报告</title>
<style>
  :root {{
    --bg: #0f1117;
    --card: #1a1d27;
    --border: #2d3047;
    --accent: #6c63ff;
    --green: #4ade80;
    --yellow: #facc15;
    --red: #f87171;
    --text: #e2e8f0;
    --muted: #64748b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: 'Segoe UI', system-ui, sans-serif; padding: 2rem; }}
  h1 {{ font-size: 1.6rem; font-weight: 700; margin-bottom: 0.25rem; }}
  .subtitle {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 2rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 1.25rem; }}
  .card-label {{ font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.5rem; }}
  .card-value {{ font-size: 1.8rem; font-weight: 700; color: var(--accent); }}
  .card-unit {{ font-size: 0.8rem; color: var(--muted); margin-left: 0.25rem; }}
  .section {{ margin-bottom: 2rem; }}
  .section-title {{ font-size: 1.1rem; font-weight: 600; margin-bottom: 1rem; padding-left: 0.5rem; border-left: 3px solid var(--accent); }}
  table {{ width: 100%; border-collapse: collapse; background: var(--card); border-radius: 12px; overflow: hidden; }}
  th {{ background: #23263a; color: var(--muted); font-size: 0.8rem; text-align: left; padding: 0.75rem 1rem; }}
  td {{ padding: 0.7rem 1rem; border-top: 1px solid var(--border); font-size: 0.9rem; }}
  tr:hover td {{ background: #23263a; }}
  .bar-wrap {{ background: var(--border); border-radius: 4px; height: 8px; margin-top: 4px; }}
  .bar {{ height: 8px; border-radius: 4px; background: var(--accent); }}
  .config-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.5rem; }}
  .config-item {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 0.75rem 1rem; }}
  .config-key {{ font-size: 0.75rem; color: var(--muted); }}
  .config-val {{ font-size: 0.9rem; font-weight: 600; margin-top: 0.2rem; }}
  .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
  .badge-green {{ background: #14532d; color: var(--green); }}
  .badge-red {{ background: #450a0a; color: var(--red); }}
  .footer {{ text-align: center; color: var(--muted); font-size: 0.8rem; margin-top: 3rem; }}
  canvas {{ max-width: 100%; }}
</style>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
</head>
<body>

<h1>🔥 LLM 压力测试报告</h1>
<p class="subtitle">生成时间: {timestamp} &nbsp;|&nbsp; 模型: {model} &nbsp;|&nbsp; 服务: {base_url}</p>

<!-- 关键指标卡片 -->
<div class="grid">
  <div class="card">
    <div class="card-label">成功率</div>
    <div class="card-value" style="color:{rate_color}">{success_rate}</div>
  </div>
  <div class="card">
    <div class="card-label">吞吐量</div>
    <div class="card-value">{throughput_rps}<span class="card-unit">req/s</span></div>
  </div>
  <div class="card">
    <div class="card-label">Token 吞吐</div>
    <div class="card-value">{throughput_tokens}<span class="card-unit">tok/s</span></div>
  </div>
  <div class="card">
    <div class="card-label">E2E延迟均值</div>
    <div class="card-value">{e2e_mean}<span class="card-unit">s</span></div>
  </div>
  <div class="card">
    <div class="card-label">TTFT 均值</div>
    <div class="card-value">{ttft_mean}<span class="card-unit">s</span></div>
  </div>
  <div class="card">
    <div class="card-label">总耗时</div>
    <div class="card-value">{wall_time}<span class="card-unit">s</span></div>
  </div>
</div>

<!-- 测试配置 -->
<div class="section">
  <div class="section-title">测试配置</div>
  <div class="config-grid">
    {config_items}
  </div>
</div>

<!-- 延迟分布图 -->
<div class="section">
  <div class="section-title">延迟分位数分布</div>
  <div class="card" style="max-width:700px">
    <canvas id="latencyChart"></canvas>
  </div>
</div>

<!-- 详细指标表格 -->
<div class="section">
  <div class="section-title">详细指标</div>
  <table>
    <thead><tr><th>指标</th><th>数值</th><th>说明</th></tr></thead>
    <tbody>
      {table_rows}
    </tbody>
  </table>
</div>

<div class="footer">由 benchmark_report.py 生成 · OpenClaw + Qwen 压力测试</div>

<script>
const ctx = document.getElementById('latencyChart').getContext('2d');
new Chart(ctx, {{
  type: 'bar',
  data: {{
    labels: {chart_labels},
    datasets: [{{
      label: 'E2E 延迟 (s)',
      data: {chart_e2e},
      backgroundColor: 'rgba(108,99,255,0.7)',
      borderColor: '#6c63ff',
      borderWidth: 1,
    }},
    {{
      label: 'TTFT (s)',
      data: {chart_ttft},
      backgroundColor: 'rgba(74,222,128,0.5)',
      borderColor: '#4ade80',
      borderWidth: 1,
    }}]
  }},
  options: {{
    responsive: true,
    plugins: {{
      legend: {{ labels: {{ color: '#e2e8f0' }} }},
      title: {{
        display: true,
        text: '延迟分位数对比（越低越好）',
        color: '#e2e8f0'
      }}
    }},
    scales: {{
      x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#2d3047' }} }},
      y: {{
        ticks: {{ color: '#94a3b8' }},
        grid: {{ color: '#2d3047' }},
        title: {{ display: true, text: '秒 (s)', color: '#94a3b8' }}
      }}
    }}
  }}
}});
</script>

</body>
</html>"""


def build_config_items(config: dict) -> str:
    label_map = {
        "base_url": "服务地址",
        "model": "模型",
        "concurrency": "并发数",
        "total_requests": "总请求数",
        "max_tokens": "最大Token",
        "stream": "流式模式",
    }
    items = []
    for k, v in config.items():
        label = label_map.get(k, k)
        val = "开启" if v is True else ("关闭" if v is False else str(v))
        items.append(f'<div class="config-item"><div class="config-key">{label}</div><div class="config-val">{val}</div></div>')
    return "\n".join(items)


def build_table_rows(stats: dict) -> str:
    desc_map = {
        "总请求数": "本次压测发送的总请求量",
        "成功请求数": "HTTP 200 且正常解析的请求",
        "失败请求数": "超时或返回错误的请求",
        "成功率": "成功率 = 成功数 / 总数",
        "总耗时(s)": "整批压测的真实墙钟时间",
        "吞吐量_请求/秒(RPS)": "每秒完成的成功请求数",
        "吞吐量_Token/秒": "每秒生成的输出 Token 数",
        "总生成Token数": "所有成功请求的输出 Token 之和",
        "总输入Token数": "所有成功请求的输入 Token 之和",
        "E2E延迟_均值(s)": "从发送请求到接收最后一个 Token 的平均时间",
        "E2E延迟_中位数(s)": "P50 延迟",
        "E2E延迟_P90(s)": "90% 的请求在此时间内完成",
        "E2E延迟_P99(s)": "99% 的请求在此时间内完成",
        "E2E延迟_最小(s)": "最快的一次请求",
        "E2E延迟_最大(s)": "最慢的一次请求",
        "TTFT_均值(s)": "Time To First Token 平均值（流式模式）",
        "TTFT_P90(s)": "TTFT P90",
        "TTFT_P99(s)": "TTFT P99",
    }
    rows = []
    for k, v in stats.items():
        if k == "错误类型":
            continue
        desc = desc_map.get(k, "")
        rows.append(f"<tr><td>{k}</td><td><strong>{v}</strong></td><td style='color:#64748b'>{desc}</td></tr>")
    return "\n".join(rows)


def parse_float(val, default=0.0):
    try:
        return float(str(val).replace("s", "").replace("%", ""))
    except Exception:
        return default


def generate_html(json_path: str, output_path: str):
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    config = data.get("config", {})
    stats = data.get("stats", {})
    ts = data.get("timestamp", datetime.now().isoformat())

    success_rate_val = parse_float(stats.get("成功率", "0%"))
    rate_color = "#4ade80" if success_rate_val >= 95 else ("#facc15" if success_rate_val >= 80 else "#f87171")

    # 图表数据
    chart_labels = '["P50", "P90", "P99", "均值", "最小", "最大"]'
    e2e_vals = [
        parse_float(stats.get("E2E延迟_中位数(s)")),
        parse_float(stats.get("E2E延迟_P90(s)")),
        parse_float(stats.get("E2E延迟_P99(s)")),
        parse_float(stats.get("E2E延迟_均值(s)")),
        parse_float(stats.get("E2E延迟_最小(s)")),
        parse_float(stats.get("E2E延迟_最大(s)")),
    ]
    ttft_vals = [
        parse_float(stats.get("TTFT_均值(s)")),
        parse_float(stats.get("TTFT_P90(s)")),
        parse_float(stats.get("TTFT_P99(s)")),
        parse_float(stats.get("TTFT_均值(s)")),
        0,
        0,
    ]

    html = HTML_TEMPLATE.format(
        timestamp=ts[:19].replace("T", " "),
        model=config.get("model", "N/A"),
        base_url=config.get("base_url", "N/A"),
        rate_color=rate_color,
        success_rate=stats.get("成功率", "N/A"),
        throughput_rps=stats.get("吞吐量_请求/秒(RPS)", "N/A"),
        throughput_tokens=stats.get("吞吐量_Token/秒", "N/A"),
        e2e_mean=stats.get("E2E延迟_均值(s)", "N/A"),
        ttft_mean=stats.get("TTFT_均值(s)", "N/A"),
        wall_time=stats.get("总耗时(s)", "N/A"),
        config_items=build_config_items(config),
        table_rows=build_table_rows(stats),
        chart_labels=chart_labels,
        chart_e2e=str(e2e_vals),
        chart_ttft=str(ttft_vals),
    )

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ HTML 报告已生成: {output_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python benchmark_report.py <report.json> [output.html]")
        sys.exit(1)

    json_path = sys.argv[1]
    output_path = sys.argv[2] if len(sys.argv) > 2 else json_path.replace(".json", "_report.html")

    if not os.path.exists(json_path):
        print(f"❌ 文件不存在: {json_path}")
        sys.exit(1)

    generate_html(json_path, output_path)
