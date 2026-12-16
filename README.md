# CE KMITL Announcement Bot

บอท Discord ที่เฝ้าดูประกาศใหม่จาก <https://www.ce.kmitl.ac.th/Announcement>
แล้วส่งเข้าช่องทาง (channel) ที่บอทอยู่ โดยอัตโนมัติ

- ใช้ API จริงของเว็บ (`/api/announcement`) ไม่ต้องเปิดหน้าเว็บ/Render JS
- เช็คทุก 5 นาที (แก้ได้) ส่งเฉพาะประกาศที่ยังไม่เคยส่ง
- ประกาศใหม่ 1 อัน = 1 embed (หัวข้อคลิกได้, ประเภท, เวลาไทย, สีตามประเภท)
- รันครั้งแรกจะบันทึกประกาศที่มีอยู่ทั้งหมดก่อน **ไม่สแปมประกาศเก่า**

## การติดตั้ง

### 1. สร้างบอทใน Discord

1. ไปที่ <https://discord.com/developers/applications> → **New Application**
2. แถบ **Bot** → **Reset Token** → คัดลอกโทเคนเก็บไว้ (แสดงครั้งเดียว)
3. ยังไม่ต้องเปิด Intents อะไรเพิ่ม (บอทนี้ไม่ได้ทำอะไรกับข้อความ)

### 2. เชิญบอทเข้าเซิร์ฟเวอร์

1. แถบ **OAuth2 → URL Generator**
2. ติ๊ก scope: `bot`
3. ที่ Bot Permissions ติ๊ก: **View Channel**, **Send Messages**, **Embed Links**
4. คัดลอก URL ที่สร้างได้ไปเปิดในเบราว์เซอร์ → เพิ่มบอทเข้าเซิร์ฟเวอร์

### 3. หา Channel ID

1. ใน Discord: **Settings → Advanced → Developer Mode** เปิด
2. คลิกขวาที่ช่องทางที่จะรับข่าว → **Copy Channel ID**

### 4. ติดตั้งและรัน

```bash
cd ce-announce-bot
pip install -r requirements.txt
```

**วิธีที่แนะนำ — ใช้ไฟล์ `.env`** (ค่าถูกเก็บในไฟล์เดียว ไม่ติดในคำสั่ง)

```bash
cp .env.example .env   # แล้วแก้ค่าใน .env ให้เป็นโทเคน + Channel ID จริง
python bot.py
```

บอทจะอ่าน `.env` ให้อัตโนมัติ (ไฟล์ `.env` ถูกใส่ใน `.gitignore` แล้ว
เพื่อป้องกันการอัปโทเคนขึ้น Git)

**ทางเลือกอื่น — ตั้งเป็น Environment Variable ตรง ๆ**

```bash
# แบบชั่วคราว (เฉพาะเทอร์มินัลนี้)
export DISCORD_TOKEN='โทเคนของบอท'
export DISCORD_CHANNEL_ID='ไอดีของช่องทาง'
python bot.py

# หรือใส่หน้าคำสั่งครั้งเดียว
DISCORD_TOKEN='โทเคน' DISCORD_CHANNEL_ID='ไอดีช่อง' python bot.py
```

> ค่าที่ตั้งใน Environment จริงจะ**ชนะ**ค่าในไฟล์ `.env` เสมอ

## การตั้งค่าเพิ่มเติม (เลือกได้)

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `POLL_INTERVAL` | `300` | เช็คประกาศทุกกี่วินาที |
| `SEND_ON_FIRST_RUN` | `0` | `1` = ส่ง 10 ประกาศล่าสุดตอนรันครั้งแรก |
| `STATE_FILE` | `seen_announcements.json` | ที่เก็บ ID ที่เคยส่งแล้ว |

ถ้าจะลบค่าเพื่อส่งประกาศเก่าใหม่ ให้ลบไฟล์ `seen_announcements.json` แล้วรันใหม่

## ทดสอบก่อนรันบอท

```bash
python bot.py --test
```

จะดึงข้อมูลจริงจากเว็บมาแสดง 10 ประกาศล่าสุด + ตัวอย่างรายละเอียด
(ไม่ต้องมีโทเคน Discord)

## รันระยะยาว (VPS/เครื่องที่เปิดค้างไว้)

### วิธีเร็ว (nohup)

```bash
nohup python3 bot.py >> bot.log 2>&1 &
```

### วิธีแนะนำ (systemd — restart อัตโนมัติเมื่อตก/เครื่องรีบูต)

สร้างไฟล์ `/etc/systemd/system/ce-announce-bot.service`:

```ini
[Unit]
Description=CE KMITL Announcement Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
# แก้ path ให้ตรงกับโฟลเดอร์ที่คุณวางบอทไว้
WorkingDirectory=/home/USER/ce-announce-bot
ExecStart=/usr/bin/python3 bot.py
Restart=always
RestartSec=10
# .env ถูกอ่านโดยตัวสคริปต์เอง จึงไม่ต้องตั้ง Environment ในนี้

[Install]
WantedBy=multi-user.target
```

แล้วเปิดใช้งาน:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ce-announce-bot
sudo systemctl status ce-announce-bot   # ตรวจสถานะ
journalctl -u ce-announce-bot -f        # ดูล็อกสด ๆ
```

> หมายเหตุ: บน macOS ไม่มี `systemd` — ให้ใช้ `nohup` หรือ `launchd` แทน