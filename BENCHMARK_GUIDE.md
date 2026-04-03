# LLM 压力测试工具使用指南

> 适用于 **OpenClaw + Qwen** 等兼容 OpenAI API 的大模型服务部署

---

## 文件说明

| 文件 | 作用 |
|------|------|
| `benchmark.py` | 主压测脚本，输出终端报告 + JSON |
| `benchmark_report.py` | 将 JSON 报告转换为 HTML 可视化报告 |

---

## 快速开始

### 1. 安装依赖

```bash
pip install aiohttp
```

### 2. 基础压测

```bash
# 10 并发，100 请求，流式模式
python benchmark.py \
  --url http://your-server-ip:8000 \
  --model Qwen/Qwen2.5-7B-Instruct \
  --concurrency 10 \
  --requests 100
```

### 3. 保存 JSON 报告 + 生成 HTML

```bash
# 压测并保存 JSON
python benchmark.py \
  --url http://your-server-ip:8000 \
  --concurrency 20 \
  --requests 200 \
  --output result.json

# 生成 HTML 可视化报告
python benchmark_report.py result.json report.html
```

---

## 完整参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--url` | `http://localhost:8000` | 服务地址 |
| `--model` | `Qwen/Qwen2.5-7B-Instruct` | 模型名称 |
| `--api-key` | `EMPTY` | API Key |
| `-c / --concurrency` | `10` | 并发请求数 |
| `-n / --requests` | `100` | 总请求数 |
| `--max-tokens` | `512` | 每次请求最大生成 Token 数 |
| `--temperature` | `0.7` | 生成温度 |
| `--no-stream` | _(不启用)_ | 禁用流式，改用普通模式 |
| `--timeout` | `120` | 单请求超时秒数 |
| `--output` | _(不保存)_ | 保存 JSON 报告路径 |
| `--warmup` | `3` | 预热请求数（不计入统计） |

---

## 测试场景推荐

### 🔍 冒烟测试（部署验证）
```bash
python benchmark.py --url http://your-server:8000 -c 1 -n 5 --warmup 0
```

### 📈 阶梯并发测试
```bash
# 依次测试并发 1、4、8、16、32
for c in 1 4 8 16 32; do
  python benchmark.py --url http://your-server:8000 -c $c -n 50 --output result_c${c}.json
done
```

### 🔥 高压测试
```bash
python benchmark.py --url http://your-server:8000 \
  -c 32 -n 500 --max-tokens 256 --output stress_test.json
```

---

## 输出指标说明

| 指标 | 含义 |
|------|------|
| **RPS** | 每秒成功完成的请求数（越高越好） |
| **Token/s** | 每秒生成的输出 Token 数（反映推理速度） |
| **TTFT** | Time To First Token，流式模式下用户感知的响应延迟 |
| **E2E 延迟** | 从发请求到收到最后一个 Token 的总时间 |
| **P90/P99** | 90%/99% 请求的延迟上限，反映尾延迟稳定性 |

---

## 注意事项

1. **API 路径**: 脚本默认使用 `/v1/chat/completions`，OpenClaw 部署通常兼容此路径
2. **模型名称**: 需与部署时的模型名一致，可通过 `GET /v1/models` 确认
3. **流式模式**: 开启流式才能测到真实 TTFT；禁用流式时 TTFT = E2E 延迟
4. **Token 统计**: 部分部署的流式响应不在每个 chunk 携带 usage，统计可能为 0，这是正常的
5. **并发限制**: 不要超过服务器实际支持的并发上限，否则大量超时会影响结果准确性
