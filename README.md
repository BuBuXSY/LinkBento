# 🌐 LinkBento

同一个 HTTPS 地址分别测直连和你显式选择的代理，找出时间花在连接、握手还是等首字节。只对你控制或获准测试的服务发 HEAD 请求，不跟随跳转，不保存响应正文。

```sh
python3 linkbento.py https://your-host.example/
python3 linkbento.py https://your-host.example/ --proxy socks5h://127.0.0.1:1080
```

需要 Python 3.10+ 和 curl ≥ 7.70。可选 `--timeout`（默认 8 秒）和目标端信任配置 `--ca-file`。验证一直开启，拒绝含用户名、密码、查询参数或片段的 URL；不会读取 curl 配置文件或继承环境代理。支持 HTTP、HTTPS、SOCKS5 和 SOCKS5h（视本机 curl 支持）。第一版不支持需要认证的代理。

- 直连的 first-hop DNS/TCP 对应目标；代理时 first-hop TCP 对应代理，DNS 的归属和远端 DNS 是否可见由代理协议决定。
- `tunnel_and_tls_after_tcp` 可能包含代理隧道和两层 TLS，不可当作纯目标 TLS 耗时。
- HEAD 返回 301/405 等状态仍可测时，不代表网页可用；请求不跳转。一次样本不代表长期表现。同一轮一条路径失败时，另一条路径的结果仍会输出，进程返回非零。

```sh
python3 -m unittest discover -s tests -v
```

`examples/report.json` 是结构示例，不是线上测量。
