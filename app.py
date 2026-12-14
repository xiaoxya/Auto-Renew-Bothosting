#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, sys, time, requests
from seleniumbase import SB

# 环境变量配置(可以直接私库在双引号里填写)
EMAIL         = os.environ.get("EMAIL") or ""           # 邮箱必填，登录和通知使用
PASSWORD      = os.environ.get("PASSWORD") or ""        # 主用密码登录方式, 失败时才使用,必须填写
TG_CHAT_ID    = os.environ.get("TG_CHAT_ID") or ""      # TG chat id,不填写不通知，需和bot token一起填写生效
TG_BOT_TOKEN  = os.environ.get("TG_BOT_TOKEN") or ""    # TG bot token 

BASE_URL = "https://bot-hosting.net"

# 发送tg通知
def send_telegram_message(message: str):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("⚠️ Telegram 未配置，跳过通知")
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message}, timeout=10)
        print("✅ Telegram 通知已发送")
    except Exception as e:
        print(f"❌ Telegram 发送失败: {e}")

# 通知格式
def format_notification(status: str, extra: str = "", error: str = "", expiry_date: str = "") -> str:
    local_time = time.gmtime(time.time() + 8 * 3600)
    now = time.strftime("%Y-%m-%d %H:%M:%S", local_time)
    if '@' in EMAIL:
        name, domain = EMAIL.split('@', 1)
        if len(name) > 4:
            masked_email = f"{name[:2]}****{name[-2:]}@{domain}"
        else:
            masked_email = f"{name}@{domain}"
    else:
        masked_email = EMAIL[:2] + '****' 
    
    lines = [
        "🇫🇮 Bot-hosting 续期通知",
        "",
        f"{status}",
        f"👤 登录账户: {masked_email}",
    ]
    if expiry_date:
        lines.append(f"📅 到期时间: {expiry_date}")
    if extra:
        lines.append(extra)
    if error:
        lines.append(f"⚠️ 错误信息: {error}")
    lines.append(f"⏱️ 登录时间: {now}")
    return "\n".join(lines)

# 验证由用户在浏览器中完成，不自动操作验证码。
def wait_for_manual_login(sb, timeout=180):
    print("请在浏览器中完成登录及网站要求的验证。")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        url = sb.get_current_url()
        if url.startswith(BASE_URL + "/dash"):
            return True
        time.sleep(2)
    return False

# ---------- 账单读取 ----------
from datetime import datetime
from urllib.parse import urlsplit

DATE_RE = (r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
           r"|\d{4}年\s*\d{1,2}月\s*\d{1,2}日?"
           r"|\d{1,2}/\d{1,2}/\d{4}"
           r"|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}"
           r"|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})")
LABEL_RE = (r"(?:Expires(?:\s+(?:on|at))?|Expiry\s*Date|Expiration\s*Date"
            r"|Valid\s*Until|到期(?:时间|日期|時間)?|过期(?:时间|日期)"
            r"|過期(?:時間|日期)|有效期至|有效期限)")
COUNTDOWN_RE = (r"(?:Renew in|Renewal cooldown|续期冷却|續期冷卻|距离续期|距離續期|可续期时间|可續期時間)"
                r"[^\d\n]{0,25}(\d{1,3}:\d{2}:\d{2})")


def normalize_date(value):
    value = re.sub(r"\s+", " ", value).strip()
    value = value.replace("年", "/").replace("月", "/").replace("日", "")
    value = re.sub(r"\s*/\s*", "/", value)
    for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%Y.%m.%d", "%m/%d/%Y",
                "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
                "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y/%m/%d")
        except ValueError:
            continue
    return None


def extract_expiry_date(text):
    for match in re.finditer(LABEL_RE + r"\s*[:：–-]?\s*(" + DATE_RE + r")", text or "", re.I):
        result = normalize_date(match.group(1))
        if result:
            return result
    return None


def page_text(sb):
    return sb.execute_script("return document.body ? document.body.innerText : ''; ") or ""


def get_expiry_from_dom(sb):
    # 仅匹配含到期标签的文本，避免误取创建日期或账单日期。
    for el in sb.find_elements(".st-meta, [class*='st-meta']"):
        if el.is_displayed():
            result = extract_expiry_date(el.text)
            if result:
                return result
    return None


def wait_for_billing(sb, timeout=45):
    deadline = time.monotonic() + timeout
    expiry = countdown = None
    while time.monotonic() < deadline:
        url = urlsplit(sb.get_current_url())
        if url.hostname != "bot-hosting.net" or url.path.rstrip("/") != "/dash/billings":
            raise RuntimeError("浏览器已离开账单页面")
        try:
            text = page_text(sb)
            expiry = get_expiry_from_dom(sb) or extract_expiry_date(text)
            match = re.search(COUNTDOWN_RE, text, re.I)
            countdown = match.group(1) if match else None
            if expiry:
                return expiry, countdown
        except Exception as exc:
            print(f"[读取重试] {type(exc).__name__}")
        time.sleep(2)
    return expiry, countdown


def debug_billing_page(sb):
    # 默认不向 CI 日志输出完整页面，避免泄露账户资料。
    print("[诊断] URL:", urlsplit(sb.get_current_url()).path)
    print("[诊断] Title:", sb.get_title())
    text = page_text(sb)
    print("[诊断] 可见文本长度:", len(text))
    print("[诊断] 日期候选数量:", len(re.findall(DATE_RE, text)))
    print("[诊断] 到期标签数量:", len(re.findall(LABEL_RE, text, re.I)))
    if os.environ.get("DEBUG_BILLING", "false").lower() == "true":
        print("[诊断] 与到期相关的行（分享日志前请脱敏）:")
        for line in text.splitlines():
            if re.search(LABEL_RE, line, re.I) or re.search(DATE_RE, line):
                print(line[:300])


def main():
    proxy = os.environ.get("IS_PROXY", "false").lower() == "true"
    server = os.environ.get("PROXY_SERVER", "http://127.0.0.1:1080").strip()
    kwargs = {"headless": False, "locale_code": "en-US"}
    if proxy:
        kwargs["proxy"] = server
    with SB(**kwargs) as sb:
        try:
            sb.open(BASE_URL + "/login")
            if not wait_for_manual_login(sb):
                raise RuntimeError("登录或人工验证超时")
            sb.open(BASE_URL + "/dash/billings")
            sb.wait_for_ready_state_complete()
            print(f"📝 当前URL: {sb.get_current_url()!r}")
            print(f"📄 页面标题: {sb.get_title()}")
            expiry, countdown = wait_for_billing(sb)
            if expiry:
                print(f"📅 当前到期日期: {expiry}")
            else:
                print("⚠️ 未能提取当前到期日期")
                debug_billing_page(sb)
            if countdown:
                print(f"⏳ 续期冷却: {countdown}")
            else:
                print("ℹ️ 续期状态未知，请在账单页面手动检查")
            send_telegram_message(format_notification(
                "账单状态检查", extra=f"续期冷却: {countdown}" if countdown else "续期状态未知",
                expiry_date=expiry or "（未获取到）"))
        except Exception as exc:
            print(f"❌ {type(exc).__name__}: {exc}")
            sys.exit(1)


if __name__ == "__main__":
    main()
