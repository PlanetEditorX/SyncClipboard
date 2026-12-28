"""连接诊断逻辑（借鉴 NectarLink 的 Connection Doctor）。

把「为什么不同步」拆成一条条可验证的检查：连接配置、服务端可达、密钥、
设备登记与在线、本机文件服务、局域网地址。纯检查逻辑放在
`run_diagnostics()` 里，由 QML 诊断弹层调用，方便单测只打桩 HTTP。
"""

import requests

REQUEST_TIMEOUT = (2, 4)
HEADERS = ("检查项", "状态", "详情")


def _check(title, ok, detail):
    return {"title": title, "ok": bool(ok), "detail": str(detail)}


def run_diagnostics(config, services=None, timeout=REQUEST_TIMEOUT):
    """按配置逐项检查，返回 [{title, ok, detail}]；任何网络异常都收敛成失败项。"""
    results = []
    host = str(getattr(config, "server_host", "") or "").strip()
    port = getattr(config, "server_port", None)
    key = str(getattr(config, "key", "") or "")
    local_name = str(getattr(config, "local_name", "") or "").strip()
    file_port = getattr(config, "file_server_port", None)

    config_ok = bool(host) and isinstance(port, int) and 0 < port < 65536 and bool(key)
    results.append(
        _check(
            "连接配置",
            config_ok,
            f"{host or '未填写'}:{port or '未填写'} · 密钥{'已填写' if key else '为空'}",
        )
    )
    if not config_ok:
        return results

    base_url = f"http://{host}:{port}"

    diagnostics_data = None
    try:
        resp = requests.get(
            f"{base_url}/diagnostics",
            headers={"key": key},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        results.append(_check("服务端可达", False, f"无法连接 {host}:{port}：{exc}"))
        resp = None
    else:
        if resp.status_code == 403:
            results.append(_check("服务端可达", True, f"{host}:{port} 已响应"))
            results.append(_check("共享密钥", False, "服务端拒绝请求（403）：密钥不匹配"))
        elif resp.status_code != 200:
            results.append(_check("服务端可达", False, f"服务端返回 HTTP {resp.status_code}"))
        else:
            results.append(_check("服务端可达", True, f"{host}:{port} 正常"))
            try:
                data = resp.json()
                if isinstance(data, dict) and data.get("status") == "ok":
                    diagnostics_data = data
                else:
                    results.append(_check("共享密钥", False, "诊断响应格式异常"))
            except ValueError:
                results.append(_check("共享密钥", False, "诊断响应不是有效 JSON"))

    if diagnostics_data is not None:
        results.append(_check("共享密钥", True, "密钥校验通过"))
        server_info = diagnostics_data.get("server") or {}
        version = server_info.get("version") or "未知"
        address_text = "、".join(server_info.get("addresses") or []) or "未发现局域网地址"
        results.append(
            _check(
                "服务器信息",
                True,
                f"版本 v{version} · 设备 {server_info.get('local_name') or '—'}",
            )
        )
        results.append(
            _check(
                "局域网地址",
                bool(server_info.get("addresses")),
                f"{address_text}（其他设备需能访问这些地址；被防火墙拦截时请放行 {port} 端口）",
            )
        )
        for check in diagnostics_data.get("checks") or []:
            if isinstance(check, dict):
                results.append(
                    _check(
                        check.get("title") or check.get("id") or "服务端检查",
                        bool(check.get("ok")),
                        check.get("detail") or "",
                    )
                )
        latest = diagnostics_data.get("latest_text")
        if latest:
            results.append(
                _check(
                    "最新文本",
                    True,
                    f"来自 {latest.get('source') or '未知'} · "
                    f"{latest.get('length', 0)} 字 · {latest.get('timestamp') or ''}",
                )
            )
        else:
            results.append(_check("最新文本", True, "暂无同步文本（尚未复制或服务端刚启动）"))
        results.append(
            _check(
                "同步历史",
                True,
                f"已记录 {diagnostics_data.get('history_count', 0)} 条",
            )
        )

        if local_name:
            try:
                clients_resp = requests.get(
                    f"{base_url}/clients",
                    headers={"key": key},
                    params={"probe": 1},
                    timeout=timeout,
                )
                if clients_resp.status_code == 200:
                    payload = clients_resp.json()
                    clients = payload.get("clients") if isinstance(payload, dict) else None
                    matched = None
                    for client in clients or []:
                        if isinstance(client, dict) and client.get("local_name") == local_name:
                            matched = client
                            break
                    if matched is None:
                        results.append(
                            _check(
                                "设备登记",
                                False,
                                f"服务端名单里没有本机「{local_name}」；确认客户端已启动并注册",
                            )
                        )
                    elif matched.get("online") is False:
                        results.append(
                            _check(
                                "设备登记",
                                False,
                                f"本机「{local_name}」已登记但未探测到在线（检查文件服务端口 {file_port}）",
                            )
                        )
                    else:
                        results.append(
                            _check(
                                "设备登记",
                                True,
                                f"本机「{local_name}」已登记并在线，共 {len(clients or [])} 台设备",
                            )
                        )
                else:
                    results.append(_check("设备登记", False, f"/clients 返回 HTTP {clients_resp.status_code}"))
            except requests.RequestException as exc:
                results.append(_check("设备登记", False, f"读取设备名单失败：{exc}"))

    if file_port:
        try:
            ping = requests.get(f"http://127.0.0.1:{file_port}/ping", timeout=timeout)
            ok = ping.status_code == 200
            results.append(
                _check(
                    "本机文件服务",
                    ok,
                    f"127.0.0.1:{file_port} " + ("正常" if ok else f"返回 HTTP {ping.status_code}"),
                )
            )
        except requests.RequestException as exc:
            results.append(
                _check("本机文件服务", False, f"127.0.0.1:{file_port} 不可达：{exc}")
            )

    if isinstance(services, dict):
        server_enabled = services.get("server_enabled")
        client_enabled = services.get("client_enabled")
        server_alive = services.get("server_alive")
        client_alive = services.get("client_alive")
        ok = (not server_enabled or server_alive) and (not client_enabled or client_alive)
        results.append(
            _check(
                "服务进程",
                ok,
                f"服务器 {'开' if server_enabled else '关'}/{'运行中' if server_alive else '未运行'} · "
                f"客户端 {'开' if client_enabled else '关'}/{'运行中' if client_alive else '未运行'}",
            )
        )
    return results

