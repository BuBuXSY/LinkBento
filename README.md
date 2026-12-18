# 🌐 LinkBento

同一个 HTTPS 地址分别测直连和你显式选择的代理，找出时间花在连接、握手还是等首字节。只对你控制或获准测试的服务发 HEAD 请求，不跟随跳转，不保存响应正文。

## 🚀 Get started / 开始前

```sh
git clone https://github.com/BuBuXSY/LinkBento.git
cd LinkBento
python3 --version
curl --version
# 查看离线示例 / inspect the sample offline
python3 -m json.tool examples/report.json
```

## 🎛️ Run against your endpoint / 测试自己的端点

```sh
python3 linkbento.py https://your-host.example/
python3 linkbento.py https://your-host.example/ --proxy socks5h://127.0.0.1:1080 --repeat 5
```

需要 Python 3.10+ 和 curl ≥ 7.70。可选 `--timeout`（默认 8 秒）和目标端信任配置 `--ca-file`。验证一直开启，拒绝含用户名、密码、查询参数或片段的 URL；不会读取 curl 配置文件或继承环境代理。支持 HTTP、HTTPS、SOCKS5 和 SOCKS5h（视本机 curl 支持）。第一版不支持需要认证的代理。

- 直连的 first-hop DNS/TCP 对应目标；代理时 first-hop TCP 对应代理，DNS 的归属和远端 DNS 是否可见由代理协议决定。
- `tunnel_and_tls_after_tcp` 可能包含代理隧道和两层 TLS，不可当作纯目标 TLS 耗时。
- HEAD 返回 301/405 等状态仍可测时，不代表网页可用；请求不跳转。一次样本不代表长期表现。
- `--repeat` 支持每条路径 1–10 次，默认 1 次。双路径按轮交替测试顺序；每个样本单独建立连接。每条路径统计成功数、失败数和各阶段成功样本的中位数；没有成功样本时中位数为 `null`，不会把失败记成 0 毫秒。样本报告附轮次。
- 任一样本失败仍报告其余结果，退出码为 1；无需在失败路径补跑或自动尝试其它地址。中位数不包括失败，务必连同失败次数一起看。

## 🔎 Choose with the report / 对比线路时看什么

1. 先比较**失败数**：若一路 4/5 失败，即使唯一成功的样本更快，也不能判定它更稳。
2. 两路都有多次成功时，再看同一时段的首字节中位数。分时段复测，确认差异是否稳定。
3. 用连接与隧道/握手分段定位差异；不要把代理首跳的 DNS/TCP 当成目标服务结果。

Start with failures, then compare time-to-first-byte medians on successful samples. HEAD latency is not sustained throughput, a full browser page load, or evidence of the route a different app takes.

## 🧪 Test / 本地验证

```sh
python3 -m unittest discover -s tests -v
```

`examples/report.json` 是结构示例，不是线上测量。
