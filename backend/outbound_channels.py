# -*- coding: utf-8 -*-
"""TradeFlow 6.6 真实外发通道适配器（SMTP 邮件 + Evolution API WhatsApp）与通道密钥脱敏。"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

import httpx

from backend.ai_engine import mask_api_key
from backend.net_guard import check_public_host, check_public_https_url


def sanitize_channel_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(cfg or {})
    smtp_pass = str(out.pop("email_smtp_pass", "") or "").strip()
    wa_key = str(out.pop("whatsapp_api_key", "") or "").strip()
    wh_secret = str(out.pop("whatsapp_webhook_secret", "") or "").strip()
    out["email_smtp_port"] = int(out.get("email_smtp_port") or 465)
    out["email_smtp_pass_masked"] = mask_api_key(smtp_pass)
    out["has_smtp_pass"] = bool(smtp_pass)
    out["whatsapp_api_key_masked"] = mask_api_key(wa_key)
    out["has_whatsapp_api_key"] = bool(wa_key)
    # The inbound webhook secret is a credential too: never returned in clear text.
    out["whatsapp_webhook_secret_masked"] = mask_api_key(wh_secret)
    out["has_whatsapp_webhook_secret"] = bool(wh_secret)
    return out


def merge_channel_settings(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = {**(existing or {}), **(incoming or {})}
    out["email_smtp_port"] = max(1, min(65535, int(out.get("email_smtp_port") or 465)))
    prev_pass = str((existing or {}).get("email_smtp_pass") or "").strip()
    cand_pass = str((incoming or {}).get("email_smtp_pass") or "").strip()
    if cand_pass and "****" not in cand_pass:
        out["email_smtp_pass"] = cand_pass
    else:
        out["email_smtp_pass"] = prev_pass

    prev_wa = str((existing or {}).get("whatsapp_api_key") or "").strip()
    cand_wa = str((incoming or {}).get("whatsapp_api_key") or "").strip()
    if cand_wa and "****" not in cand_wa:
        out["whatsapp_api_key"] = cand_wa
    else:
        out["whatsapp_api_key"] = prev_wa

    # The admin form no longer receives the clear secret, so an empty/masked value means "keep".
    prev_wh = str((existing or {}).get("whatsapp_webhook_secret") or "").strip()
    cand_wh = str((incoming or {}).get("whatsapp_webhook_secret") or "").strip()
    out["whatsapp_webhook_secret"] = cand_wh[:128] if (cand_wh and "****" not in cand_wh and "*" * len(cand_wh) != cand_wh) else prev_wh

    for k in ("email_smtp_pass_masked", "has_smtp_pass", "whatsapp_api_key_masked", "has_whatsapp_api_key",
              "whatsapp_webhook_secret_masked", "has_whatsapp_webhook_secret"):
        out.pop(k, None)
    return out


def dispatch_outbound_reply(
    channel_cfg: dict[str, Any],
    mode: str,
    recipient: str,
    subject: str,
    text: str,
) -> dict[str, Any]:
    """根据用户选定通道执行真实 SMTP / Evolution API WhatsApp 发送，未配置或失败时显式回报状态。"""
    mode_norm = (mode or "record_only").strip().lower()
    to_addr = (recipient or "").strip()

    if mode_norm == "record_only":
        return {"channel": "record_only", "delivered": False, "status": "recorded", "detail": "仅保存至订单沟通记录"}

    if mode_norm == "email":
        host = str(channel_cfg.get("email_smtp_host") or "").strip()
        port = int(channel_cfg.get("email_smtp_port") or 465)
        sender = str(channel_cfg.get("email_account") or "").strip()
        password = str(channel_cfg.get("email_smtp_pass") or "").strip()
        if not (host and sender and password and "@" in to_addr):
            return {
                "channel": "email",
                "delivered": False,
                "status": "unconfigured",
                "detail": "尚未配置发信邮箱或授权密码，回复已保存在订单沟通记录",
            }
        host_err = check_public_host(host, port)
        if host_err:
            return {"channel": "email", "delivered": False, "status": "failed", "detail": f"发信服务器不可用（回复已留档）：{host_err}"}
        try:
            msg = EmailMessage()
            msg["From"] = sender
            msg["To"] = to_addr
            msg["Subject"] = subject or "TradeFlow Order Update"
            msg.set_content(text)
            if port == 465:
                with smtplib.SMTP_SSL(host, port, timeout=10, context=ssl.create_default_context()) as srv:
                    srv.login(sender, password)
                    srv.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=10) as srv:
                    srv.starttls(context=ssl.create_default_context())
                    srv.login(sender, password)
                    srv.send_message(msg)
            return {"channel": "email", "delivered": True, "status": "sent", "detail": f"邮件已发送至 {to_addr}"}
        except Exception:
            return {
                "channel": "email",
                "delivered": False,
                "status": "failed",
                "detail": "邮件发送失败，请检查企业邮箱配置（回复已保存在沟通记录）",
            }

    if mode_norm == "whatsapp":
        base_url = str(channel_cfg.get("whatsapp_base_url") or "").strip().rstrip("/")
        instance = str(channel_cfg.get("whatsapp_instance") or "").strip()
        api_key = str(channel_cfg.get("whatsapp_api_key") or "").strip()
        phone = "".join(ch for ch in to_addr if ch.isdigit())
        if not (base_url and instance and api_key and len(phone) >= 7):
            return {
                "channel": "whatsapp",
                "delivered": False,
                "status": "unconfigured",
                "detail": "尚未配置 WhatsApp 接口密钥或客户号码，回复已保存在订单沟通记录",
            }
        url_err = check_public_https_url(base_url, require_https=True)
        if url_err:
            return {"channel": "whatsapp", "delivered": False, "status": "failed", "detail": f"WhatsApp 服务地址不可用（回复已留档）：{url_err}"}
        try:
            endpoint = f"{base_url}/message/sendText/{quote(instance, safe='')}"
            with httpx.Client(timeout=10.0, follow_redirects=False) as client:
                resp = client.post(
                    endpoint,
                    headers={"apikey": api_key, "Content-Type": "application/json"},
                    json={"number": phone, "text": text},
                )
            if resp.status_code < 300:
                return {"channel": "whatsapp", "delivered": True, "status": "sent", "detail": f"WhatsApp 消息已发送至 +{phone}"}
            return {
                "channel": "whatsapp",
                "delivered": False,
                "status": "failed",
                "detail": f"WhatsApp 发送未成功（状态码 {resp.status_code}，回复已留档）",
            }
        except Exception:
            return {
                "channel": "whatsapp",
                "delivered": False,
                "status": "failed",
                "detail": "WhatsApp 服务连接失败，回复已保存在订单沟通记录",
            }

    return {"channel": mode_norm, "delivered": False, "status": "recorded", "detail": "已保存在订单沟通记录"}
