# -*- coding: utf-8 -*-
"""Outbound target guard (SSRF): tenant-supplied URLs/hosts must resolve to public addresses only."""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit

# Explicitly listed on top of ipaddress' private/loopback/link-local checks.
_EXTRA_BLOCKED_NETS = (
    ipaddress.ip_network("100.64.0.0/10"),   # CGNAT, includes Alibaba Cloud metadata 100.100.100.200
    ipaddress.ip_network("169.254.0.0/16"),  # link-local / AWS-GCP-Azure metadata
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def private_targets_allowed() -> bool:
    """Self-hosted single-tenant installs may opt in to LAN/localhost targets (e.g. local Evolution API)."""
    return os.environ.get("TRADEFLOW_ALLOW_PRIVATE_OUTBOUND", "").strip().lower() in ("1", "true", "yes", "on")


def _ip_is_blocked(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return True
    return any(ip in net for net in _EXTRA_BLOCKED_NETS if ip.version == net.version)


def check_public_host(host: str, port: int | None = None) -> str | None:
    """Return an error message if host is empty, unresolvable or resolves to any non-public address."""
    h = str(host or "").strip().strip("[]").lower()
    if not h:
        return "目标主机为空"
    if private_targets_allowed():
        return None
    if h in ("localhost",) or h.endswith(".localhost") or h.endswith(".local") or h.endswith(".internal"):
        return "接口地址需为公网域名，不支持本机或内网地址"
    try:
        infos = socket.getaddrinfo(h, port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return "目标主机无法解析"
    if not infos:
        return "目标主机无法解析"
    for info in infos:
        if _ip_is_blocked(str(info[4][0])):
            return "接口地址需为公网域名，不支持本机或内网地址"
    return None


def check_public_https_url(url: str, require_https: bool = True) -> str | None:
    """Validate a tenant-supplied base URL: https only (unless disabled), no credentials, public host."""
    raw = str(url or "").strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return "接口地址格式无效"
    allowed_schemes = ("https",) if require_https and not private_targets_allowed() else ("https", "http")
    if parts.scheme.lower() not in allowed_schemes:
        return "请使用 https:// 开头的接口地址"
    if parts.username or parts.password:
        return "接口地址中请勿包含账号或密码"
    try:
        port = parts.port
    except ValueError:
        return "接口端口格式无效"
    return check_public_host(parts.hostname or "", port)
