#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CE KMITL Announcement Bot
-------------------------
เฝ้าดูประกาศใหม่จาก https://www.ce.kmitl.ac.th/Announcement
แล้วส่งเข้าช่องทาง (channel).discord ที่บอทอยู่

การตั้งค่า (ตั้งเป็น environment variable หรือแก้ค่าข้างล่างก็ได้):
    DISCORD_TOKEN       โทเคนของบอท (จำเป็น)
    DISCORD_CHANNEL_ID  ID ของช่องทางที่จะรับข่าว (จำเป็น)
    POLL_INTERVAL       ความถี่ในการเช็ค (วินาที, ค่าเริ่มต้น 300)
    SEND_ON_FIRST_RUN   "1" = ส่งประกาศที่มีอยู่แล้ว 10 ล่าสุดตอนเริ่มรันครั้งแรก
    STATE_FILE          ไฟล์เก็บ ID ที่เคยเห็นแล้ว (ค่าเริ่มต้น: seen_announcements.json)

การใช้งาน:
    pip install -r requirements.txt
    python bot.py          # รันบอท
    python bot.py --test   # ทดสอบดึงข้อมูล (ไม่ต้องใช้ Discord)
"""

from __future__ import annotations

import asyncio
import html as html_mod
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

try:
    import discord
    from discord import Embed
except ImportError:  # โหมด --test ไม่ต้องใช้ Discord
    discord = None
    Embed = None


def load_dotenv(path: str | None = None) -> None:
    """
    โหลดค่าจากไฟล์ .env (ถ้ามี) มาใส่ใน os.environ
    - ไม่ทับค่าที่ตั้งใน environment จริงแล้ว (environment จริงชนะ)
    - รองรับคอมเมนต์ (#) และค่าที่มีช่องว่าง/เครื่องหมายคำพูด
    """
    env_path = Path(path) if path else Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            # ตัดเครื่องหมายคำพูดรอบค่า (ถ้ามี)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
    except Exception as e:  # noqa: BLE001
        print(f"คำเตือน: อ่านไฟล์ .env ไม่ได้ ({e})")


load_dotenv()  # โหลด .env ก่อนอ่านค่าตั้งค่าใด ๆ

# ---------------------------------------------------------------------------
# ค่าตั้งค่า
# ---------------------------------------------------------------------------
API_LIST_URL = "https://www.ce.kmitl.ac.th/api/announcement"
API_DETAIL_URL = "https://www.ce.kmitl.ac.th/api/announcement/detail/{aid}"
WEB_DETAIL_URL = "https://www.ce.kmitl.ac.th/Announcement/Detail?AnnounceId={aid}"

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
CHANNEL_ID = int(os.environ.get("DISCORD_CHANNEL_ID") or 0)

POLL_INTERVAL_SEC = int(os.environ.get("POLL_INTERVAL", "300"))
SEND_ON_FIRST_RUN = os.environ.get("SEND_ON_FIRST_RUN", "0") == "1"
STATE_FILE = Path(
    os.environ.get("STATE_FILE")
    or Path(__file__).resolve().parent / "seen_announcements.json"
)

TIMEZONE = ZoneInfo("Asia/Bangkok")
MAX_EMBED_DESC = 3900  # limit ของ Discord คือ 4096

# ID ประเภท -> (ชื่อไทย, สี)
TYPE_META = {
    1: ("รายวิชา", 0x3498DB),
    2: ("โปรเจค", 0x9B59B6),
    3: ("ฝึกงานและสหกิจ", 0x2ECC71),
    4: ("ทุนการศึกษา", 0xF1C40F),
    5: ("รับสมัครงาน", 0xE67E22),
    6: ("ทั่วไป", 0x95A5A6),
}
DEFAULT_TYPE_NAME = "ทั่วไป"
DEFAULT_COLOR = 0x95A5A6
TYPE_COLOR = {name: color for name, color in TYPE_META.values()}


# ---------------------------------------------------------------------------
# ฟังก์ชันช่วยเหลือ
# ---------------------------------------------------------------------------
def log(msg: str) -> None:
    now = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {msg}", flush=True)


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": "CE-KMITL-AnnounceBot/1.0",
            "Accept": "application/json",
        }
    )
    return s


def fetch_json(session: requests.Session, url: str, retries: int = 3):
    """GET + retry แบบง่าย (ฟังก์ชันซิงโครนัส ใช้กับ asyncio.to_thread)"""
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last_err = e
            log(f"คำเตือน: ดึงข้อมูล {url} ไม่ได้ (ครั้งที่ {attempt}/{retries}): {e}")
            time.sleep(2 * attempt)
    assert last_err is not None
    raise last_err


def fetch_announcements(session: requests.Session):
    """คืนค่า (รายการประเภท, รายการประกาศ)"""
    data = fetch_json(session, API_LIST_URL)
    return data.get("TYPE", []), data.get("ANNOUNCE", [])


def load_seen_ids() -> set[int] | None:
    """อ่านไฟล์สถานะ; คืน None ถ้ายังไม่มีไฟล์ (รันครั้งแรก)"""
    if not STATE_FILE.exists():
        return None
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return {int(i) for i in data.get("seen_ids", [])}
    except Exception as e:  # noqa: BLE001
        log(f"คำเตือน: อ่านไฟล์สถานะไม่ได้ ({e}) — จะเริ่มบันทึกใหม่")
        return None


def save_seen_ids(ids: set[int]) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"seen_ids": sorted(ids)}, ensure_ascii=False), encoding="utf-8"
    )
    tmp.replace(STATE_FILE)


def strip_html(raw: str) -> str:
    """แปลง HTML ของประกาศเป็นข้อความเป็นข้อความที่อ่านได้"""
    if not raw:
        return ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    text = re.sub(r"(?i)</(p|div|li|ul|ol|h[1-6]|tr|table)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_mod.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_time(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TIMEZONE)


def build_embed(detail: dict, announce_id: int, type_name: str | None = None) -> "Embed":
    topic = (detail.get("ANNOUNCE_TOPIC") or "(ไม่มีหัวเรื่อง)").strip()
    body = strip_html(detail.get("ANNOUNCE_DATA") or "")
    if len(body) > MAX_EMBED_DESC:
        body = body[:MAX_EMBED_DESC].rstrip() + "…"

    type_name = type_name or detail.get("ANNOUNCE_TYPE") or DEFAULT_TYPE_NAME
    color = TYPE_COLOR.get(type_name, DEFAULT_COLOR)

    embed = Embed(
        title=topic[:256],
        description=body or "(ไม่มีเนื้อหา — กดที่หัวเรื่องเพื่อดูประกาศ)",
        color=color,
        url=WEB_DETAIL_URL.format(aid=announce_id),
    )
    try:
        dt = parse_time(detail.get("ANNOUNCE_TIME") or "")
        embed.add_field(name="ประเภท", value=type_name, inline=True)
        embed.add_field(name="เมื่อ", value=dt.strftime("%d/%m/%Y %H:%M น."), inline=True)
    except Exception:  # noqa: BLE001
        pass
    embed.set_footer(text=f"ประกาศ ID {announce_id} • ภาควิชาวิศวกรรมคอมพิวเตอร์ KMITL")
    return embed


# ---------------------------------------------------------------------------
# ตัวบอท
# ---------------------------------------------------------------------------
async def resolve_channel(client):
    ch = client.get_channel(CHANNEL_ID)
    if ch is not None:
        return ch
    try:
        return await client.fetch_channel(CHANNEL_ID)
    except Exception as e:  # noqa: BLE001
        log(f"คำเตือน: ยังเข้าช่องทาง {CHANNEL_ID} ไม่ได้ ({e}) — จะลองใหม่รอบถัดไป")
        return None


async def send_announcement(channel, session, announce: dict, type_map: dict) -> None:
    aid = announce["ANNOUNCE_ID"]
    type_name = type_map.get(announce.get("ANNOUNCE_TYPE"), DEFAULT_TYPE_NAME)

    detail = None
    try:
        detail = await asyncio.to_thread(
            fetch_json, session, API_DETAIL_URL.format(aid=aid)
        )
    except Exception as e:  # noqa: BLE001
        log(f"คำเตือน: โหลดรายละเอียดประกาศ {aid} ไม่ได้ ({e})")

    if detail:
        embed = build_embed(detail, aid, type_name)
    else:
        # โหลดรายละเอียดไม่ได้ → ส่งแค่หัวเรื่อง + ลิงก์
        embed = Embed(
            title=(announce.get("ANNOUNCE_TOPIC") or "(ไม่มีหัวเรื่อง)")[:256],
            description="ไม่สามารถโหลดรายละเอียดได้ — กดที่หัวเรื่องเพื่อดูประกาศ",
            url=WEB_DETAIL_URL.format(aid=aid),
            color=TYPE_COLOR.get(type_name, DEFAULT_COLOR),
        )

    await channel.send(embed=embed)
    log(f"ส่งประกาศใหม่: [{aid}] {announce.get('ANNOUNCE_TOPIC', '')[:60]}")


async def poll_loop(client, session) -> None:
    await client.wait_until_ready()

    channel = None
    seen = load_seen_ids()
    first_run = seen is None

    while not client.is_closed():
        try:
            if channel is None:
                channel = await resolve_channel(client)
                if channel is None:
                    await asyncio.sleep(30)
                    continue

            types, anns = await asyncio.to_thread(fetch_announcements, session)
            type_map = {t["ID"]: t["T_TYPE"] for t in types}
            current_ids = {a["ANNOUNCE_ID"] for a in anns}

            if first_run:
                seen = current_ids
                save_seen_ids(seen)
                log(
                    f"รันครั้งแรก: บันทึกรายการที่มีอยู่แล้ว {len(seen)} รายการ "
                    f"(จะไม่ส่งซ้ำ)"
                )
                if SEND_ON_FIRST_RUN:
                    latest = sorted(
                        anns, key=lambda a: a.get("ANNOUNCE_TIME") or ""
                    )[-10:]
                    for a in latest:
                        try:
                            await send_announcement(channel, session, a, type_map)
                            await asyncio.sleep(1.2)
                        except Exception as e:  # noqa: BLE001
                            log(f"ส่งประกาศ {a['ANNOUNCE_ID']} ไม่ได้: {e}")
                first_run = False
            else:
                new_anns = [
                    a for a in anns if a["ANNOUNCE_ID"] not in seen
                ]
                if new_anns:
                    # ส่งจากเก่า->ใหม่ เพื่อให้ลำดับข้อความในแชทถูก
                    new_anns.sort(key=lambda a: a.get("ANNOUNCE_TIME") or "")
                    log(f"พบประกาศใหม่ {len(new_anns)} รายการ")
                    for a in new_anns:
                        try:
                            await send_announcement(channel, session, a, type_map)
                            seen.add(a["ANNOUNCE_ID"])
                            save_seen_ids(seen)
                            await asyncio.sleep(1.2)  # กันเรตลิมิต
                        except Exception as e:  # noqa: BLE001
                            log(f"ส่งประกาศ {a['ANNOUNCE_ID']} ไม่ได้: {e}")
        except Exception as e:  # noqa: BLE001
            log(f"เกิดข้อผิดพลาดในรอบเช็ค: {e}")

        await asyncio.sleep(POLL_INTERVAL_SEC)


def run_status() -> None:
    """โหมดตรวจสอบ: แสดงการตั้งค่า + สถานะรันครั้งแรก (ไม่ต้องใช้ Discord)"""
    print("=== การตั้งค่าที่อ่านได้ ===")
    print(
        "DISCORD_TOKEN      : "
        + (f"ตั้งแล้ว ({len(DISCORD_TOKEN)} ตัวอักษร)" if DISCORD_TOKEN
           else "!!! ยังไม่ได้ตั้ง !!!")
    )
    print(
        "DISCORD_CHANNEL_ID : "
        + (str(CHANNEL_ID) if CHANNEL_ID else "!!! ยังไม่ได้ตั้ง !!!")
    )
    print(f"SEND_ON_FIRST_RUN  : {SEND_ON_FIRST_RUN}")
    print(f"POLL_INTERVAL      : {POLL_INTERVAL_SEC} วินาที")
    print(f"STATE_FILE         : {STATE_FILE}")
    print()
    print("=== สถานะ 'รันครั้งแรก' ===")
    if not STATE_FILE.exists():
        print("-> ไม่มีไฟล์สถานะ: รอบถัดไปจะเป็น 'รันครั้งแรก'")
        if SEND_ON_FIRST_RUN:
            print("   + SEND_ON_FIRST_RUN=1 -> จะส่ง 10 ประกาศล่าสุดตอนรันครั้งแรก")
        else:
            print("   + SEND_ON_FIRST_RUN=0 -> จะไม่ส่งอะไรเลยตอนรันครั้งแรก (แค่จดสถานะ)")
    else:
        seen = load_seen_ids()
        if seen is None:
            print("!!! ไฟล์สถานะมีอยู่แต่อ่านไม่ได้ -> จะถูกนับเป็น 'รันครั้งแรก'")
        else:
            print(f"-> ไฟล์สถานะมีอยู่ (เคยเห็น {len(seen)} ID): ไม่ใช่รันครั้งแรก")
            print("   => รอบนี้จะไม่ส่งประกาศเก่า (ส่งเฉพาะใหม่ที่ไม่เคยเห็น)")


def main() -> None:
    if "--test" in sys.argv:
        run_test()
        return
    if "--status" in sys.argv:
        run_status()
        return

    if discord is None:
        print("ยังติดตั้ง discord.py ไม่ครบ — รัน: pip install -r requirements.txt")
        sys.exit(1)
    if not DISCORD_TOKEN:
        print("ยังไม่มี DISCORD_TOKEN — ตั้งค่าด้วย: export DISCORD_TOKEN='โทเคนของบอท'")
        sys.exit(1)
    if not CHANNEL_ID:
        print(
            "ยังไม่มี DISCORD_CHANNEL_ID — ตั้งค่าด้วย: "
            "export DISCORD_CHANNEL_ID='ไอดีของช่องทาง' (เปิด Developer Mode แล้วคลิกขวาที่ช่องทาง -> คัดลอก ID)"
        )
        sys.exit(1)

    session = make_session()
    intents = discord.Intents.default()
    client = discord.Client(intents=intents)
    task_started = False

    @client.event
    async def on_ready():
        nonlocal task_started
        if task_started:
            return
        task_started = True
        log(f"ล็อกอินเป็น {client.user} (ID: {client.user.id})")
        log(f"เฝ้าดูประกาศทุก {POLL_INTERVAL_SEC} วินาที -> ช่องทาง {CHANNEL_ID}")
        asyncio.create_task(poll_loop(client, session))

    @client.event
    async def on_error(event, *args, **kwargs):
        log(f"เกิดข้อผิดพลาดในเหตุการณ์ {event}")

    client.run(DISCORD_TOKEN)


def run_test() -> None:
    """โหมดทดสอบ: ดึงข้อมูลจริงมาแสดง ไม่ต้องใช้ Discord"""
    session = make_session()
    types, anns = fetch_announcements(session)
    type_map = {t["ID"]: t["T_TYPE"] for t in types}
    print(f"ดึงได้ {len(anns)} ประกาศ, {len(types)} ประเภท\n")
    print("=== 10 ประกาศล่าสุด ===")
    for a in sorted(anns, key=lambda x: x.get("ANNOUNCE_TIME") or "")[-10:][::-1]:
        aid = a["ANNOUNCE_ID"]
        tname = type_map.get(a.get("ANNOUNCE_TYPE"), "?")
        try:
            when = parse_time(a["ANNOUNCE_TIME"]).strftime("%d/%m/%Y %H:%M")
        except Exception:  # noqa: BLE001
            when = a.get("ANNOUNCE_TIME", "?")
        print(f"[{aid}] ({tname}) {when}\n    {a.get('ANNOUNCE_TOPIC', '')}\n")

    # ทดสอบโหลดรายละเอียดประกาศล่าสุด 1 อัน
    newest = max(anns, key=lambda x: x.get("ANNOUNCE_TIME") or "")
    detail = fetch_json(session, API_DETAIL_URL.format(aid=newest["ANNOUNCE_ID"]))
    print("=== ตัวอย่างรายละเอียด (ประกาศล่าสุด) ===")
    print("หัวข้อ:", detail.get("ANNOUNCE_TOPIC"))
    print("ประเภท:", detail.get("ANNOUNCE_TYPE"))
    print("เนื้อหา (ตัด HTML แล้ว):")
    print(strip_html(detail.get("ANNOUNCE_DATA", ""))[:500])


if __name__ == "__main__":
    main()