import os
import ftplib
import json
import re
import time
import traceback
import urllib.parse
import urllib.request
import threading
import unicodedata
import queue
import sqlite3
import urllib.error
import math
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import aprslib
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(os.environ.get("TA1FM_DATA_DIR", "/data"))
BASE_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = BASE_DIR / "config.json"
OUT_DIR = BASE_DIR / "qsl_out"
DATA_FILE = BASE_DIR / "events.json"
OFFSET_FILE = BASE_DIR / "tg_offset.txt"
USERS_FILE = BASE_DIR / "telegram_users.json"
MAX_TG_USERS = 30
MAX_EVENTS = 500
SECONDS_24H = 86400

DEFAULT_CONFIG = {
    "bot_callsign": "TA1FM-2",
    "aprs_user": "TA1FM-2",
    "aprs_passcode": "-1",
    "keyword": "QSL",
    "qsl_enabled": True,
    "qsl_warning": "Merhaba, QSL kart icin {keyword} yaz",
    "tg_system_notifications": True,
    "require_keyword": True,
    "reply_on_invalid_keyword": False,
    "cooldown_sec": 120,
    "one_qsl_per_24h": True,
    "auto_reconnect": True,
    "reconnect_delay_sec": 10,
    "delay_between_msgs": 2,
    "base_url": "https://www.qsl.net/ta1fm/aprs/qsl",
    "ftp_enabled": False,
    "ftp_host": "ftp.qsl.net",
    "ftp_user": "ta1fm",
    "ftp_pass": "",
    "ftp_port": 21,
    "ftp_remote_dir": "aprs",
    "tg_enabled": False,
    "tg_bot_token": "",
    "tg_default_chat_id": "",
    "tg_registration_open": True,
    "tg_admin_approval": False,
    "history_days": 30,
    "beacon_enabled": False,
    "status_enabled": False,
    "beacon_lat": "",
    "beacon_lon": "",
    "beacon_symbol": "/-",
    "beacon_comment": "TA1FM APRS-Telegram Gateway",
    "beacon_status": "APRS-Telegram Messaging | QSL: Send 73",
    "beacon_minutes": 30,
    "status_minutes": 60,
    "beacon_on_connect": True,
    "status_on_connect": True,
}

TEMPLATE_CANDIDATES = [
    BASE_DIR / "template.png",
    BASE_DIR / "template.jpg",
    BASE_DIR / "QSL_TA1FM_to_TA1FM_2026-10-16.jpg",
]

FONT_CANDIDATES = [
    BASE_DIR / "arial.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("C:/Windows/Fonts/arialbd.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("C:/Windows/Fonts/calibri.ttf"),
]

OUT_DIR.mkdir(parents=True, exist_ok=True)
last_seen = {}
_active_ais = None
_users_lock = threading.RLock()
_registration_waiting = {}
_forwarded_messages = {}
# APRS bağlantısı ve gönderim işlemleri için ortak kilit
_ais_lock = threading.RLock()


# BETA3 runtime telemetry: counters are session-local, QSL totals are on disk.
_runtime_lock = threading.RLock()
_config_lock = threading.RLock()
_reconnect_requested = threading.Event()
_runtime = {}
_recent_logs = deque(maxlen=100)
_recent_errors = deque(maxlen=50)
_notice_queue = queue.Queue(maxsize=50)
_notice_last = {}


HISTORY_FILE = BASE_DIR / 'communications.sqlite3'
_history_lock = threading.RLock()
_tg_rate_lock = threading.RLock()
_tg_retry_until = 0.0
HISTORY_NOTICE = 'APRS haberleşmesi açıktır. Bot üzerinden geçen mesajlar kötüye kullanımın önlenmesi için yönetici tarafından kaydedilebilir ve denetlenebilir.'

def redact_secrets(cfg, text):
    text = str(text)
    for key in ('tg_bot_token', 'ftp_pass', 'aprs_passcode'):
        value = str(cfg.get(key, ''))
        if value and value != '-1':
            text = text.replace(value, '[GIZLI]')
    return text

def history_db():
    db = sqlite3.connect(HISTORY_FILE, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, ts REAL NOT NULL, direction TEXT NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL, body TEXT NOT NULL, result TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS messages_ts ON messages(ts)')
    return db

def history_prune(db, cfg):
    days = int(cfg.get('history_days', 30))
    if days not in (7,30,90): days = 30
    db.execute('DELETE FROM messages WHERE ts < ?', (time.time()-days*86400,))
    db.execute('DELETE FROM messages WHERE id <= (SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET 50000)')

def record_history(cfg, direction, sender, recipient, body, result, log_fn=print):
    try:
        safe = [redact_secrets(cfg,x)[:512] for x in (sender,recipient,body,result)]
        with _history_lock, closing(history_db()) as db, db:
            db.execute('INSERT INTO messages(ts,direction,sender,recipient,body,result) VALUES(?,?,?,?,?,?)', (time.time(),direction,*safe))
            history_prune(db,cfg)
        log_fn(f'[HABERLESME] {direction} | {safe[0]} -> {safe[1]} | {safe[2]} | {safe[3]}')
    except Exception as exc:
        log_fn('[HISTORY ERR] '+type(exc).__name__)

def read_history(query='', direction='', limit=200, before=None):
    cfg=load_config()
    with _history_lock, closing(history_db()) as db, db:
        history_prune(db,cfg)
        where=['1=1']; args=[]
        if query:
            where.append('(instr(upper(sender),upper(?))>0 OR instr(upper(recipient),upper(?))>0 OR instr(upper(body),upper(?))>0)'); args += [query]*3
        if direction:
            where.append('direction=?'); args.append(direction)
        if before is not None:
            where.append('id<?'); args.append(int(before))
        rows=db.execute('SELECT * FROM messages WHERE '+' AND '.join(where)+' ORDER BY id DESC LIMIT ?', (*args,int(limit))).fetchall()
        return [dict(r) for r in rows]

def clear_history():
    with _history_lock, closing(history_db()) as db, db:
        db.execute('DELETE FROM messages')

def tg_retry_seconds(exc):
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        try:
            data=json.loads(exc.read(65536))
            return max(1,int(data.get('parameters',{}).get('retry_after', 30)))
        except Exception:
            try: return max(1,int(exc.headers.get('Retry-After',30)))
            except Exception: return 30
    return None

def tg_rate_delay():
    with _tg_rate_lock:
        return max(0,_tg_retry_until-time.monotonic())

def tg_defer(seconds):
    global _tg_retry_until
    with _tg_rate_lock:
        _tg_retry_until=max(_tg_retry_until,time.monotonic()+seconds)

_beacon_lock = threading.RLock()
_beacon_last = {}
_beacon_attempt = {}

def aprs_coord(value, latitude):
    limit=90 if latitude else 180
    n=float(value)
    if not math.isfinite(n) or abs(n)>limit: raise ValueError('Koordinat sınır dışında.')
    units=round(abs(n)*6000)
    deg, minutes=divmod(units,6000)
    m, hundredths=divmod(minutes,100)
    hemi=('N' if n>=0 else 'S') if latitude else ('E' if n>=0 else 'W')
    return f'{deg:0{2 if latitude else 3}d}{m:02d}.{hundredths:02d}{hemi}'

def beacon_payload(cfg, kind):
    if kind=='status':
        text=telegram_ascii(cfg.get('beacon_status',''))
        if not text or len(text)>62: raise ValueError('Status 1–62 ASCII karakter olmalı.')
        return '>'+text
    if kind!='position': raise ValueError('Geçersiz beacon türü.')
    lat=aprs_coord(cfg.get('beacon_lat',''),True); lon=aprs_coord(cfg.get('beacon_lon',''),False)
    symbol=str(cfg.get('beacon_symbol','/-'))
    if len(symbol)!=2 or symbol[0] not in '/\\0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ' or not 33<=ord(symbol[1])<=126:
        raise ValueError('Sembol tablosu ve kodu geçersiz (ör. /- veya \\#).')
    if symbol[0] not in '/\\' and symbol[1] not in '#&0>AW^_acinsuv':
        raise ValueError('Overlay için uyumlu sembol seçin; / veya \\ tablosu kullanılabilir.')
    comment=telegram_ascii(cfg.get('beacon_comment',''))
    if len(comment)>43: raise ValueError('Comment en fazla 43 ASCII karakter olmalı.')
    return '='+lat+symbol[0]+lon+symbol[1]+comment

def send_beacon(cfg, kind, log_fn=print):
    payload=beacon_payload(cfg,kind)
    call=normalize_callsign(cfg.get('bot_callsign'))
    if not call or call!=normalize_callsign(cfg.get('aprs_user')) or str(cfg.get('aprs_passcode','-1'))=='-1':
        raise ValueError('Geçerli APRS gönderim kimliği gerekli.')
    with _beacon_lock:
        with _ais_lock:
            if _active_ais is None or not getattr(_active_ais,'_connected',True): raise ValueError('APRS-IS bağlantısı hazır değil.')
            _active_ais.sendall(f'{call}>APRS,TCPIP*:{payload}')
        _beacon_last[kind]=time.monotonic()
        runtime_set(**{f'{kind}_last':time.time()}); runtime_inc(f'{kind}_count')
    log_fn(f'[BEACON {kind.upper()}] {call}: {payload}')
    return True

def beacon_tick(cfg, log_fn=print):
    now=time.monotonic()
    for kind,enabled,minutes,on_connect in (('position','beacon_enabled','beacon_minutes','beacon_on_connect'),('status','status_enabled','status_minutes','status_on_connect')):
        with _beacon_lock:
            if not cfg.get(enabled,False):
                _beacon_attempt.pop(kind,None); continue
            if kind not in _beacon_last and not cfg.get(on_connect,True):
                _beacon_last[kind]=now
            if now-_beacon_last.get(kind,-1e12)<max(5,int(cfg.get(minutes,30)))*60 or now-_beacon_attempt.get(kind,-1e12)<60: continue
            _beacon_attempt[kind]=now
            try: send_beacon(cfg,kind,log_fn)
            except Exception as exc: log_fn(f'[BEACON ERR] {kind}: '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__))

def beacon_state():
    with _runtime_lock: r=dict(_runtime)
    return {k:{'last':r.get(k+'_last'),'count':r.get(k+'_count',0)} for k in ('position','status')}

def runtime_reset():
    with _beacon_lock:
        _beacon_last.clear(); _beacon_attempt.clear()
    with _runtime_lock:
        _runtime.clear()
        _runtime.update(started=time.monotonic(), aprs=False, tg_last=None,
                        last_packet=None, ftp_last=None, ftp_ok=None,
                        connections=0, rx=0, tx=0, errors=0, failed=0)
        _recent_logs.clear()
        _recent_errors.clear()
        _notice_last.clear()
        _reconnect_requested.clear()
        while True:
            try:
                _notice_queue.get_nowait()
            except queue.Empty:
                break


def runtime_set(**values):
    with _runtime_lock:
        _runtime.update(values)


def runtime_inc(key):
    with _runtime_lock:
        _runtime[key] = _runtime.get(key, 0) + 1


def notify_admin(key, text, interval=120):
    # Never send HTTP from the APRS consumer for a system notification.
    with _runtime_lock:
        now = time.monotonic()
        if now - _notice_last.get(key, -1e12) < interval:
            return
        try:
            _notice_queue.put_nowait(text)
            _notice_last[key] = now
        except queue.Full:
            pass


def drain_notices(cfg, log_fn=print):
    admin = telegram_admin(cfg)
    if not cfg.get('tg_enabled', True) or not admin:
        return
    for _ in range(3):
        if tg_rate_delay()>0: break
        try:
            text = _notice_queue.get_nowait()
        except queue.Empty:
            break
        send_telegram_message(cfg, text, chat_id=admin, log_fn=log_fn)


def runtime_logger(sink):
    def log(message):
        # Remote diagnostic logs contain event categories only, not message text,
        # callsigns, chat IDs, credentials or URLs. Local GUI logs are unchanged.
        message = str(message)
        tag = re.match(r'^\[([A-ZÇĞİÖŞÜ0-9 _>\-]+)\]', message)
        category = tag.group(1) if tag else (
            'APRS CONNECT' if message.startswith('APRS-IS bağlandı') else 'SISTEM')
        # TG -> numeric chat IDs must not be exposed in diagnostics.
        if category.startswith('TG ->') and category != 'TG -> APRS':
            category = 'TG SEND'
        if category.startswith('ACK ->'):
            category = 'ACK SEND'
        if ' ->' in category and category != 'TG -> APRS':
            category = category.split(' ->', 1)[0]
        error = any(word in category for word in ('ERR', 'HATA', 'WARN', 'ERROR'))
        entry = datetime.now().strftime('%H:%M:%S') + ' [' + category + ']'
        with _runtime_lock:
            _recent_logs.append(entry)
            if error:
                _recent_errors.append(entry)
                runtime_inc('errors')
        sink(message)
    return log


def elapsed_label(value):
    if value is None:
        return 'Henüz yok'
    seconds = max(0, int(time.monotonic() - value))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f'{days}g {hours}sa {minutes}dk {seconds}sn'


def onoff(value):
    return 'Açık' if value else 'Kapalı'


def system_status(cfg):
    with _runtime_lock:
        r = dict(_runtime)
    tg_last = r.get('tg_last')
    tg_status = ('Kapalı' if not cfg.get('tg_enabled', True) else
                 'Aktif' if not r.get('tg_poll_down') and tg_last is not None and time.monotonic()-tg_last < 60 else 'Doğrulanmadı / gecikiyor')
    ftp = ('Kapalı' if not cfg.get('ftp_enabled', True) else
           'Açık, henüz denenmedi' if r.get('ftp_ok') is None else
           ('Son yükleme başarılı' if r['ftp_ok'] else 'Son yükleme başarısız'))
    return ('📡 TA1FM APRS Bot – HA Edition 1.0 BETA2\n'
            f"Bot: {'Çalışıyor' if r.get('started') is not None else 'Hazır değil'}\n"
            f"APRS-IS: {'Bağlı' if r.get('aprs') else 'Bağlı değil'}\n"
            f'Telegram: {tg_status}\nFTP: {ftp}\n'
            f"Çalışma süresi: {elapsed_label(r.get('started'))}\n"
            f"Son alınan APRS paketi: {elapsed_label(r.get('last_packet'))}\n"
            f"Son Telegram API başarısı: {elapsed_label(tg_last)}\n"
            f"Son FTP denemesi: {elapsed_label(r.get('ftp_last'))}\n"
            f"Otomatik QSL: {onoff(cfg.get('qsl_enabled', True))}\n"
            f"Anahtar kelime: {cfg.get('keyword', 'QSL')}\n"
            f"Yeni kayıt: {onoff(cfg.get('tg_registration_open', True))}\n"
            f"Yönetici onayı: {onoff(cfg.get('tg_admin_approval', False))}\n"
            f"Otomatik yeniden bağlanma: {onoff(cfg.get('auto_reconnect', True))}\n"
            f"Konum beacon: {onoff(cfg.get('beacon_enabled', False))} | Gönderim: {r.get('position_count',0)}\n"
            f"Status: {onoff(cfg.get('status_enabled', False))} | Gönderim: {r.get('status_count',0)}")


def system_stats(users):
    with _runtime_lock:
        r = dict(_runtime)
    cards = [e for e in load_events() if e.get('status') == 'valid']
    today = datetime.now(timezone.utc).date().isoformat()
    today_cards = sum(str(e.get('timestamp_utc') or '').startswith(today) for e in cards)
    # events.json retains at most MAX_EVENTS entries, not a lifetime counter.
    return (f"📊 İstatistikler\nToplam kullanıcı: {len(users)}/{MAX_TG_USERS}\n"
            f"Amatör / Normal: {sum(u['type']=='ham' for u in users.values())} / {sum(u['type']=='normal' for u in users.values())}\n"
            f"Aktif: {sum(u['active'] for u in users.values())}\n"
            f"Bekleyen: {sum(u['status']=='pending' for u in users.values())}\n"
            f"Engelli: {sum(u['status']=='blocked' for u in users.values())}\n"
            f"APRS → Telegram: {r.get('rx', 0)}\nTelegram → APRS: {r.get('tx', 0)}\n"
            f"Başarısız mesaj gönderimi: {r.get('failed', 0)}\n"
            f"Hata kayıtları: {r.get('errors', 0)}\n"
            f"Başarılı yeniden bağlantı: {max(0,r.get('connections',0)-1)}\n"
            f"Saklanan QSL kayıtları: {len(cards)}\nBugünkü saklanan QSL (UTC): {today_cards}\n"
            'Sayaçlar bu çalışma oturumuna aittir. QSL sayısı saklanan son kayıtlar üzerinden hesaplanır.')


def keyword_matches(text, keyword):
    # Independent keyword, including punctuation and whitespace; never 12373/73ABC.
    keyword = str(keyword or '').strip()
    return bool(keyword and re.search(r'(?<!\w)' + re.escape(keyword) + r'(?!\w)', str(text), re.IGNORECASE))


def qsl_warning(cfg, keyword=None):
    kw = str(keyword or cfg.get('keyword') or 'QSL').strip().upper()
    template = str(cfg.get('qsl_warning', DEFAULT_CONFIG['qsl_warning']))
    return telegram_ascii(template.replace('{keyword}', kw))[:67]


def load_last_update_id() -> int:
    try:
        if OFFSET_FILE.exists():
            raw = OFFSET_FILE.read_text(encoding="utf-8").strip()
            if raw.isdigit():
                return int(raw)
    except Exception:
        pass
    return 0


def save_last_update_id(update_id: int):
    try:
        tmp = OFFSET_FILE.with_suffix(".txt.tmp")
        tmp.write_text(str(update_id), encoding="utf-8")
        tmp.replace(OFFSET_FILE)
        return True
    except OSError:
        return False


def load_config() -> dict:
    with _config_lock:
        if not CONFIG_FILE.exists():
            return update_config({})
        try:
            loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return {**DEFAULT_CONFIG, **loaded}
        except Exception:
            pass
        return dict(DEFAULT_CONFIG)


def update_config(changes):
    """Merge only changed keys under one lock, then atomically replace config."""
    with _config_lock:
        cfg = dict(DEFAULT_CONFIG)
        if CONFIG_FILE.exists():
            loaded = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
            if not isinstance(loaded, dict):
                raise ValueError('config.json geçersiz; üzerine yazılmadı.')
            cfg.update(loaded)
        cfg.update(changes)
        tmp = CONFIG_FILE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding='utf-8')
        tmp.replace(CONFIG_FILE)
        return cfg


def load_events():
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def save_event(record):
    events = load_events()
    events.insert(0, record)
    events = events[:MAX_EVENTS]
    DATA_FILE.write_text(json.dumps(events, indent=2, ensure_ascii=False), encoding="utf-8")


def next_card_number():
    events = load_events()
    if not events:
        return 1001
    last_num = max((item.get("card_no") or 1000) for item in events)
    return last_num + 1


def get_remaining_24h_seconds(callsign: str) -> int:
    """events.json içindeki son geçerli QSL kaydına bakarak 24 saat dolmadıysa kalan saniyeyi döner."""
    target = callsign.strip().upper()
    now_ts = datetime.now(timezone.utc).timestamp()
    for item in load_events():
        if item.get("status") != "valid":
            continue
        if (item.get("callsign") or "").strip().upper() != target:
            continue
        ts_raw = item.get("timestamp_utc")
        if not ts_raw:
            continue
        try:
            dt = datetime.fromisoformat(ts_raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            elapsed = now_ts - dt.timestamp()
            if elapsed < SECONDS_24H:
                return int(SECONDS_24H - elapsed)
            return 0
        except Exception:
            continue
    return 0


def find_template() -> Path | None:
    for p in TEMPLATE_CANDIDATES:
        if p.exists():
            return p
    return None


def get_font(size: int):
    for f in FONT_CANDIDATES:
        if f.exists():
            try:
                return ImageFont.truetype(str(f), size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def generate_qsl_card(callsign: str, keyword_label: str, raw_msg: str, cfg: dict) -> tuple[int, str, Path]:
    card_no = next_card_number()
    filename = f"q{card_no}.png"
    out_path = OUT_DIR / filename

    tpl_path = find_template()
    if tpl_path:
        img = Image.open(tpl_path).convert("RGBA")
        target_w = 1200
        ratio = target_w / img.width
        img = img.resize((target_w, int(img.height * ratio)), Image.Resampling.LANCZOS)
    else:
        img = Image.new("RGBA", (1200, 675), color=(15, 25, 45, 255))

    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(overlay)

    now_utc = datetime.now(timezone.utc)
    date_utc = now_utc.strftime("%Y-%m-%d")
    time_utc = f"{now_utc.strftime('%H:%M')} UTC"

    bx1 = int(w * 0.042)
    by1 = int(h * 0.675)
    bx2 = int(w * 0.958)
    by2 = int(h * 0.910)

    draw_ov.rectangle([bx1, by1, bx2, by2], fill=(8, 16, 30, 215))
    draw_ov.rectangle([bx1, by1, bx2, by2], outline=(245, 158, 11, 235), width=2)

    badge_cx = int(bx2 - w * 0.068)
    badge_cy = int((by1 + by2) / 2)
    badge_r = int(min(w, h) * 0.068)
    draw_ov.ellipse(
        [badge_cx - badge_r, badge_cy - badge_r, badge_cx + badge_r, badge_cy + badge_r],
        fill=(12, 22, 40, 230),
        outline=(245, 158, 11, 240),
        width=2
    )

    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    font_header = get_font(max(12, int(h * 0.018)))
    font_call = get_font(max(24, int(h * 0.044)))
    font_sub = get_font(max(13, int(h * 0.021)))
    font_note = get_font(max(12, int(h * 0.019)))
    font_val = get_font(max(14, int(h * 0.023)))
    font_badge_sm = get_font(max(10, int(h * 0.015)))
    font_badge_md = get_font(max(13, int(h * 0.020)))

    left_x = bx1 + int(w * 0.018)
    top_y = by1 + int(h * 0.016)
    clean_msg = " ".join(raw_msg.split())
    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    base_url = str(cfg.get("base_url", "https://www.qsl.net/ta1fm/aprs/qsl")).rstrip("/")

    draw.text((left_x, top_y), "CONFIRMING QSO WITH:", fill=(245, 158, 11, 255), font=font_header)
    draw.text((left_x, top_y + int(h * 0.026)), callsign, fill=(56, 189, 248, 255), font=font_call)
    draw.text((left_x, top_y + int(h * 0.082)), f"APRS MSG: {clean_msg[:26]}", fill=(255, 255, 255, 255), font=font_sub)
    draw.text(
        (left_x, top_y + int(h * 0.114)),
        f"QSL #{card_no} • Thanks for the QSO! 73",
        fill=(203, 213, 225, 255),
        font=font_note
    )

    col_x = [
        int(w * 0.340),
        int(w * 0.465),
        int(w * 0.565),
        int(w * 0.695),
        int(w * 0.775),
    ]
    headers = ["DATE (UTC)", "TIME", "FREQ", "MODE", "RST S/R"]
    values = [date_utc, time_utc, "144.800/433.775", "APRS PKT", "59/59"]

    hdr_y = by1 + int(h * 0.024)
    val_y = by1 + int(h * 0.082)

    for x_pos, h_text, v_text in zip(col_x, headers, values):
        draw.text((x_pos, hdr_y), h_text, fill=(226, 232, 240, 255), font=font_header)
        draw.text((x_pos, val_y), v_text, fill=(255, 255, 255, 255), font=font_val)

    draw.text(
        (badge_cx - int(badge_r * 0.58), badge_cy - int(badge_r * 0.55)),
        "VERIFIED",
        fill=(245, 158, 11, 255),
        font=font_badge_sm
    )
    draw.text(
        (badge_cx - int(badge_r * 0.65), badge_cy - int(badge_r * 0.12)),
        bot_call,
        fill=(255, 255, 255, 255),
        font=font_badge_md
    )
    draw.text(
        (badge_cx - int(badge_r * 0.52), badge_cy + int(badge_r * 0.32)),
        "APRS QSL",
        fill=(148, 163, 184, 255),
        font=font_badge_sm
    )

    img.convert("RGB").save(out_path, format="PNG")
    url = f"{base_url}/{filename}"
    return card_no, url, out_path


def _ensure_ftp_dir(ftp: ftplib.FTP, remote_path: str):
    parts = [p for p in remote_path.strip("/").split("/") if p]
    for part in parts:
        try:
            ftp.cwd(part)
        except ftplib.error_perm:
            ftp.mkd(part)
            ftp.cwd(part)


def upload_to_ftp(cfg: dict, local_img_path: Path | None = None, log_fn=print) -> bool:
    if not cfg.get("ftp_enabled", True):
        return True

    remote_dir = str(cfg.get("ftp_remote_dir", "aprs")).strip().strip("/") or "aprs"
    ftp_host = str(cfg.get("ftp_host", "ftp.qsl.net"))
    ftp_port = int(cfg.get("ftp_port", 21))
    ftp_user = str(cfg.get("ftp_user", "ta1fm"))
    ftp_pass = str(cfg.get("ftp_pass", ""))

    try:
        with ftplib.FTP(timeout=20) as ftp:
            ftp.connect(ftp_host, ftp_port)
            ftp.login(ftp_user, ftp_pass)
            ftp.set_pasv(True)

            _ensure_ftp_dir(ftp, remote_dir)

            if DATA_FILE.exists():
                with open(DATA_FILE, "rb") as f:
                    ftp.storbinary(f"STOR {DATA_FILE.name}", f)

            if local_img_path and local_img_path.exists():
                _ensure_ftp_dir(ftp, "qsl")
                with open(local_img_path, "rb") as f:
                    ftp.storbinary(f"STOR {local_img_path.name}", f)

        runtime_set(ftp_last=time.monotonic(), ftp_ok=True)
        if local_img_path:
            log_fn(f"[FTP OK] {local_img_path.name} ve {DATA_FILE.name} yüklendi.")
        else:
            log_fn(f"[FTP OK] {DATA_FILE.name} güncellendi.")
        return True
    except Exception as exc:
        runtime_set(ftp_last=time.monotonic(), ftp_ok=False)
        notify_admin("ftp_failure", "⚠️ FTP yükleme başarısız. /status veya /errors ile kontrol edin.", 300)
        log_fn(f"[FTP HATA] Yükleme başarısız: {exc}")
        traceback.print_exc()
        return False


def send_aprs_message(ais, cfg: dict, target_call: str, text: str, log_fn=print, origin=None) -> bool:
    """Send one APRS message through the active APRS-IS connection."""
    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    login_call = str(cfg.get("aprs_user", bot_call)).strip().upper() or bot_call
    passcode = str(cfg.get("aprs_passcode", "-1")).strip()
    target_call = str(target_call or "").strip().upper()
    clean_text = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())

    if not target_call or len(target_call) > 9 or not re.fullmatch(r"[A-Z0-9-]+", target_call):
        log_fn(f"[APRS TX HATA] Geçersiz hedef çağrı işareti: '{target_call}'")
        return False
    if not clean_text:
        log_fn("[APRS TX HATA] Mesaj metni boş.")
        return False
    if passcode == "-1":
        log_fn(f"[READ-ONLY -> {target_call}] APRS-IS şifresi -1; gönderim yapılamaz.")
        return False
    if login_call != bot_call:
        log_fn(
            f"[APRS TX HATA] APRS kullanıcı adı ({login_call}) ile bot çağrı işareti "
            f"({bot_call}) farklı. APRS-IS gönderiminde aynı çağrı işaretini kullan."
        )
        return False

    clean_text = clean_text[:67]
    padded_target = f"{target_call:<9}"
    packet = f"{bot_call}>APRS,TCPIP*::{padded_target}:{clean_text}"
    log_fn(f"[APRS TX PACKET] {packet}")
    try:
        with _ais_lock:
            ais.sendall(packet)
    except Exception:
        record_history(cfg, 'TG → APRS' if origin else 'BOT → APRS', origin or bot_call, target_call, clean_text, 'Gönderim başarısız', log_fn)
        raise
    record_history(cfg, 'TG → APRS' if origin else 'BOT → APRS', origin or bot_call, target_call, clean_text, 'APRS-IS soketine yazıldı', log_fn)
    log_fn(f"[APRS TX QUEUED -> {target_call}] Paket APRS-IS bağlantısına yazıldı; istasyon ACK'i henüz doğrulanmadı.")
    return True


def send_aprs_ack(ais, cfg: dict, target_call: str, msg_no: str, log_fn=print):
    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    passcode = str(cfg.get("aprs_passcode", "-1")).strip()
    clean_no = str(msg_no).strip()[:5]
    if not clean_no:
        return

    if passcode == "-1":
        log_fn(f"[READ-ONLY ACK -> {target_call}] ack{clean_no}")
        return

    padded_target = f"{target_call:<9}"
    packet = f"{bot_call}>APRS,TCPIP*::{padded_target}:ack{clean_no}"
    with _ais_lock:
        ais.sendall(packet)
    log_fn(f"[ACK -> {target_call}] ack{clean_no}")


def send_manual_aprs_message(target_callsign: str, message_text: str, log_fn=print) -> bool:
    """
    Bot açıkken aktif aprslib.IS bağlantısı üzerinden, kapalıyken geçici
    aprslib.IS bağlantısı açıp kapatarak hedef istasyona manuel APRS mesajı yollar.
    """
    global _active_ais

    cfg = load_config()
    target = target_callsign.strip().upper()
    text = " ".join(message_text.strip().split())

    if not target:
        log_fn("[MANUAL HATA] Hedef çağrı işareti boş olamaz.")
        return False

    if not text:
        log_fn("[MANUAL HATA] Mesaj metni boş olamaz.")
        return False

    if len(text) > 67:
        text = text[:67]
        log_fn("[MANUAL UYARI] Mesaj 67 karakter ile sınırlandırıldı.")

    ais = _active_ais
    if ais is not None:
        try:
            send_aprs_message(ais, cfg, target, text, log_fn=log_fn)
            log_fn(f"[MANUAL OK] Aktif bağlantı üzerinden {target} istasyonuna gönderildi: '{text}'")
            return True
        except Exception as exc:
            log_fn(f"[MANUAL HATA] Aktif bağlantı ile gönderilemedi: {exc}")
            return False

    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    aprs_user = str(cfg.get("aprs_user", bot_call)).strip().upper() or bot_call
    passcode = str(cfg.get("aprs_passcode", "-1")).strip() or "-1"

    temp_ais = None
    try:
        log_fn(f"[MANUAL] Bot kapalı; {aprs_user} olarak geçici APRS-IS bağlantısı açılıyor...")
        temp_ais = aprslib.IS(aprs_user, passwd=passcode, port=14580)
        temp_ais.set_filter(f"g/{bot_call}")
        temp_ais.connect()
        time.sleep(0.5)

        send_aprs_message(temp_ais, cfg, target, text, log_fn=log_fn)
        time.sleep(0.4)
        log_fn(f"[MANUAL OK] {target} istasyonuna gönderildi: '{text}'")
        return True
    except Exception as exc:
        log_fn(f"[MANUAL HATA] Geçici bağlantı/gönderim hatası: {exc}")
        return False
    finally:
        if temp_ais is not None:
            try:
                temp_ais.close()
            except Exception:
                pass


def send_telegram_message(cfg: dict, text: str, chat_id: str | None = None, log_fn=print, keyboard=None) -> bool:
    enabled = bool(cfg.get("tg_enabled", True))
    token = str(cfg.get("tg_bot_token", "")).strip()
    target_chat = str(cfg.get("tg_default_chat_id", "") if chat_id is None else chat_id).strip()

    if not enabled or not token or not target_chat or not text:
        return False

    if tg_rate_delay() > 0:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    fields = {"chat_id": target_chat, "text": text[:4096]}
    if keyboard is not None:
        fields["reply_markup"] = json.dumps({"keyboard": keyboard, "resize_keyboard": True, "one_time_keyboard": False}, ensure_ascii=False)
    payload = urllib.parse.urlencode(fields).encode("utf-8")

    try:
        req = urllib.request.Request(url, data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if data.get("ok"):
                runtime_set(tg_last=time.monotonic())
                log_fn(f"[TG -> {target_chat}] Mesaj iletildi.")
                return True
            if data.get("error_code") == 429: tg_defer(max(1,int(data.get("parameters",{}).get("retry_after",30))))
            log_fn(f"[TG ERR] API kodu: {data.get('error_code','bilinmiyor')}")
            return False
    except Exception as e:
        wait = tg_retry_seconds(e)
        if wait is not None: tg_defer(wait)
        log_fn(f"[TG ERR] Gönderim hatası: {str(e).replace(token, '[TOKEN]')}")
        return False


def normalize_callsign(value):
    """AX.25 callsign: up to six letters/digits and optional SSID 0..15."""
    call = str(value or "").strip().upper()
    match = re.fullmatch(r"([A-Z0-9]{3,6})(?:-([0-9]{1,2}))?", call)
    if not match:
        return None
    base, ssid = match.groups()
    if not any(c.isdigit() for c in base) or not any(c.isalpha() for c in base):
        return None
    n = int(ssid or 0)
    if n > 15:
        return None
    return f"{base}-{n}" if n else base


def normalize_alias(value):
    name = str(value or '').strip().upper()
    if re.fullmatch(r'[A-Z][A-Z0-9_]{2,11}', name) and not normalize_callsign(name):
        return name
    return None


def base_call(value):
    call = normalize_callsign(value)
    return call.split('-')[0] if call else None


def validate_users(data):
    if not isinstance(data, dict) or len(data) > MAX_TG_USERS:
        raise ValueError('Kullanıcı dosyası veya kapasitesi geçersiz.')
    chats = set()
    result = {}
    for name, original in data.items():
        if not isinstance(original, dict):
            raise ValueError('Geçersiz kullanıcı kaydı.')
        info = dict(original)
        kind = info.setdefault('type', 'ham')
        chat = str(info.get('chat_id', ''))
        if re.fullmatch(r'[0-9]+', chat):
            chat = str(int(chat))
        status = info.setdefault('status', 'active' if info.get('active') else 'pending')
        linked = info.setdefault('linked_call', base_call(name) if kind == 'ham' else '')
        if (kind not in ('ham', 'normal') or not re.fullmatch(r'[0-9]+', chat) or int(chat) <= 0
                or chat in chats or status not in ('active', 'pending', 'blocked')
                or (kind == 'ham' and (normalize_callsign(name) != name or linked != base_call(name)))
                or (kind == 'normal' and (normalize_alias(name) != name or not linked or base_call(linked) != linked))):
            raise ValueError(f'Geçersiz veya yinelenen kullanıcı: {name}')
        for field, default in [('rx', True), ('tx', kind == 'ham')]:
            if not isinstance(info.setdefault(field, default), bool):
                raise ValueError('Geçersiz kullanıcı yetkisi.')
        info['chat_id'] = chat
        if 'before_block' in info and info['before_block'] not in ('active', 'pending'):
            raise ValueError('Geçersiz önceki kullanıcı durumu.')
        info['active'] = status == 'active'
        info.setdefault('registered_utc', '')
        info.setdefault('last_activity_utc', '')
        result[name] = info
        chats.add(chat)
    return result


def load_telegram_users():
    with _users_lock:
        if not USERS_FILE.exists():
            return {}
        return validate_users(json.loads(USERS_FILE.read_text(encoding='utf-8')))


def save_telegram_users(users):
    with _users_lock:
        users = validate_users(users)
        tmp = USERS_FILE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(users, indent=2, ensure_ascii=False), encoding='utf-8')
        tmp.replace(USERS_FILE)


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def make_user(kind, name, chat_id, linked, status='active', rx=True, tx=None):
    return {'type': kind, 'chat_id': str(chat_id), 'linked_call': linked,
            'status': status, 'active': status == 'active', 'rx': bool(rx),
            'tx': kind == 'ham' if tx is None else bool(tx),
            'registered_utc': now_utc(), 'last_activity_utc': ''}


def put_user(name, info, old_name=None, cfg=None):
    cfg = cfg or load_config()
    with _users_lock:
        users = load_telegram_users()
        if name == normalize_callsign(cfg.get('bot_callsign')):
            raise ValueError('Bot çağrı işareti ayrılmıştır.')
        if old_name is not None and old_name not in users:
            raise ValueError('Kullanıcı artık mevcut değil.')
        if name in users and name != old_name:
            raise ValueError('Bu kullanıcı adı veya çağrı zaten kayıtlı.')
        if old_name is not None:
            previous = users.pop(old_name)
            info = dict(info)
            if previous['chat_id'] == str(info.get('chat_id')):
                info['last_activity_utc'] = previous['last_activity_utc']
            if info.get('status') == 'blocked':
                info['before_block'] = previous.get('before_block', previous['status'] if previous['status'] != 'blocked' else 'active')
        users[name] = info
        save_telegram_users(users)


def manage_user(name, action, **changes):
    with _users_lock:
        users = load_telegram_users()
        if name not in users:
            raise ValueError('Kullanıcı bulunamadı.')
        info = users[name]
        if action == 'delete':
            del users[name]
        elif action in ('approve', 'unblock', 'block'):
            if action == 'unblock' and info['status'] != 'blocked':
                raise ValueError('Kullanıcı engelli değil.')
            if action == 'approve' and info['status'] != 'pending':
                raise ValueError('Kullanıcı onay beklemiyor.')
            if action == 'block' and info['status'] != 'blocked':
                info['before_block'] = info['status']
            info['status'] = ('blocked' if action == 'block' else
                              info.pop('before_block', 'active') if action == 'unblock' else 'active')
        elif action == 'edit':
            info.update(changes)
        else:
            raise ValueError('Bilinmeyen işlem.')
        save_telegram_users(users)
        return dict(info)


def touch_user(name, chat_id):
    with _users_lock:
        users = load_telegram_users()
        info = users.get(name)
        if info and info['chat_id'] == str(chat_id):
            info['last_activity_utc'] = now_utc()
            save_telegram_users(users)


def user_status(info):
    return {'active': 'Aktif', 'pending': 'Onay bekliyor', 'blocked': 'Engelli'}[info['status']]


def user_listing(users):
    return '\n'.join(f"{name} | {'Amatör' if u['type']=='ham' else 'Normal'} | {u['linked_call']} | {user_status(u)} | RX:{int(u['rx'])} TX:{int(u['tx'])}" for name,u in sorted(users.items())) or 'Henüz kullanıcı yok.'


def backup_users(path):
    with _users_lock:
        target = Path(path).resolve()
        if target == USERS_FILE.resolve() or target == CONFIG_FILE.resolve() or target == DATA_FILE.resolve() or target == OFFSET_FILE.resolve():
            raise ValueError('Farklı bir yedek dosyası seçin.')
        target.write_text(json.dumps(load_telegram_users(), indent=2, ensure_ascii=False), encoding='utf-8')


def restore_users(path):
    with _users_lock:
        data = validate_users(json.loads(Path(path).read_text(encoding='utf-8')))
        if normalize_callsign(load_config().get('bot_callsign')) in data:
            raise ValueError('Yedekte bot çağrı işareti bulunuyor.')
        save_telegram_users(data)


def telegram_admin(cfg):
    return str(cfg.get("tg_default_chat_id", "")).strip()


def find_user_by_chat(users, chat_id):
    return next(((call, info) for call, info in users.items()
                 if str(info["chat_id"]) == str(chat_id)), (None, None))


def aprs_message_filter(cfg, log_fn=print):
    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    calls = {bot_call}
    if cfg.get("tg_enabled", True):
        try:
            calls.update(c for c, info in load_telegram_users().items() if info["active"] and info["rx"] and info["type"] == "ham")
        except Exception as exc:
            log_fn(f"[TG USERS ERR] {exc}")
    return "g/" + "/".join(sorted(calls))


def telegram_ascii(text):
    text = text.translate(str.maketrans({"ı": "i", "İ": "I"}))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(text.split())


class TelegramPollError(Exception):
    def __init__(self, code, retry=None):
        super().__init__(str(code)); self.retry=retry

def poll_telegram_updates(cfg, last_update_id, log_fn=print):
    token = str(cfg.get('tg_bot_token','')).strip()
    if not token: raise TelegramPollError('Token eksik',60)
    params = urllib.parse.urlencode({'offset':last_update_id+1,'timeout':10,'allowed_updates':json.dumps(['message'])})
    url=f'https://api.telegram.org/bot{token}/getUpdates?{params}'
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'TA1FM-APRS-Telegram-Bot/2.1'})
        with urllib.request.urlopen(req,timeout=20) as resp:
            data=json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        raise TelegramPollError(f'HTTP {exc.code}',tg_retry_seconds(exc)) from None
    except Exception as exc:
        raise TelegramPollError(type(exc).__name__) from None
    if not data.get('ok'):
        code=data.get('error_code','API')
        raise TelegramPollError(f'HTTP {code}',max(1,int(data.get('parameters',{}).get('retry_after',30))) if code==429 else None)
    runtime_set(tg_last=time.monotonic())
    return sorted(data.get('result',[]),key=lambda item:item['update_id'])


ADMIN_COMMANDS = {'/users', '/approve', '/remove', '/delete', '/block', '/unblock', '/stats', '/admin',
                  '/info', '/txon', '/txoff', '/rxon', '/rxoff', '/regon', '/regoff', '/approvalon', '/approvaloff',
                  '/status', '/logs', '/errors', '/qslon', '/qsloff', '/keyword', '/reconnect', '/backup', '/beacon', '/sendstatus'}


def admin_keyboard():
    return [['/status', '/stats', '/users'], ['/logs', '/errors', '/backup'],
            ['/qslon', '/qsloff'], ['/regon', '/regoff'], ['/approvalon', '/approvaloff'],
            ['/beacon', '/sendstatus'], ['/reconnect', '/admin']]


def user_keyboard(name):
    return [[f'/txon {name}', f'/txoff {name}'], [f'/rxon {name}', f'/rxoff {name}'],
            [f'/block {name}', f'/unblock {name}'], [f'/approve {name}', f'/info {name}'], ['/users', '/admin']]


def handle_admin_command(cfg, cmd, arg, users, chat_id, log_fn=print):
    # Defense in depth: do not rely solely on the caller's authorization check.
    if not telegram_admin(cfg) or str(chat_id) != telegram_admin(cfg):
        return False
    def reply(text, keyboard=None):
        if keyboard is None:
            return send_telegram_message(cfg, text, chat_id=chat_id, log_fn=log_fn)
        return send_telegram_message(cfg, text, chat_id=chat_id, log_fn=log_fn, keyboard=keyboard)
    if cmd == '/admin':
        reply('Yönetici menüsü (HA BETA2)\n/users ile kullanıcı seçin.\n/keyword 73 – QSL anahtar kelimesi\n/delete AD – sil (yeniden kayıt mümkün)\n/backup – Sunucuda kullanıcı yedeği\nDiğer işlemler için butonları kullanın.', admin_keyboard())
        return True
    if cmd == '/users':
        keys = [f'/info {name}' for name in sorted(users)]
        reply(user_listing(users), [keys[i:i+2] for i in range(0,len(keys),2)] + [['/admin']])
        return True
    if cmd == '/stats':
        reply(system_stats(users)); return True
    if cmd == '/status':
        reply(system_status(cfg)); return True
    if cmd in ('/logs','/errors'):
        with _runtime_lock:
            lines = list(_recent_errors if cmd == '/errors' else _recent_logs)[-20:]
        reply('Son 20 olay (içerik ve kişisel bilgiler gizli):\n' + ('\n'.join(lines) or 'Kayıt yok.')); return True
    toggles = {'/regon': ('tg_registration_open',True), '/regoff': ('tg_registration_open',False),
               '/approvalon': ('tg_admin_approval',True), '/approvaloff': ('tg_admin_approval',False),
               '/qslon': ('qsl_enabled',True), '/qsloff': ('qsl_enabled',False)}
    if cmd in toggles:
        key, value = toggles[cmd]
        update_config({key:value})
        log_fn(f'[ADMIN CONFIG] {key}: {onoff(value)}')
        label = {'tg_registration_open':'Yeni kullanıcı kaydı','tg_admin_approval':'Yönetici onayı (yeni kayıtlar)','qsl_enabled':'Otomatik QSL'}[key]
        reply(f'{label}: {onoff(value)}'); return True
    if cmd == '/keyword':
        value = arg.strip().upper()
        if not re.fullmatch(r'[A-Z0-9]{1,20}', value):
            reply('Kullanım: /keyword 73 (1-20 ASCII harf/rakam)'); return True
        update_config({'keyword':value})
        log_fn('[ADMIN CONFIG] QSL anahtar kelimesi güncellendi.')
        reply(f'QSL anahtar kelimesi: {value}'); return True
    if cmd in ('/beacon','/sendstatus'):
        try:
            send_beacon(cfg,'position' if cmd=='/beacon' else 'status',log_fn)
            reply('Paket APRS sistemine ulaştırıldı')
        except Exception as exc: reply('Beacon gönderilemedi: '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
        return True
    if cmd == '/reconnect':
        _reconnect_requested.set()
        reply('APRS-IS yeniden bağlantı talebi alındı. /status ile kontrol edin.'); return True
    if cmd == '/backup':
        folder = BASE_DIR / 'user_backups'
        folder.mkdir(exist_ok=True)
        path = folder / ('telegram_users_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f') + '.json')
        backup_users(path)
        reply(f'Kullanıcı yedeği bilgisayarda oluşturuldu:\nuser_backups/{path.name}'); return True
    name = arg.strip().upper()
    if name not in users:
        reply('Kullanıcı bulunamadı. /users ile seçin.'); return True
    if cmd == '/info':
        u = users[name]
        reply(f"{name}\nTür: {'Amatör' if u['type']=='ham' else 'Normal'}\nBağlı çağrı: {u['linked_call']}\nDurum: {user_status(u)}\nRX: {onoff(u['rx'])} | TX: {onoff(u['tx'])}\nKayıt (UTC): {u['registered_utc'] or '-'}\nSon aktivite (UTC): {u['last_activity_utc'] or '-'}", user_keyboard(name)); return True
    permissions = {'/txon':('tx',True),'/txoff':('tx',False),'/rxon':('rx',True),'/rxoff':('rx',False)}
    try:
        if cmd in permissions:
            field, value = permissions[cmd]
            changed = manage_user(name, 'edit', **{field:value})
            description = f'{field.upper()} yetkisi: {onoff(value)}'
        else:
            action = {'/remove':'delete','/delete':'delete','/approve':'approve','/block':'block','/unblock':'unblock'}[cmd]
            changed = manage_user(name, action)
            description = {'delete':'Kayıt silindi','approve':'Kayıt onaylandı','block':'Hesap engellendi','unblock':'Engel kaldırıldı'}[action]
    except ValueError as exc:
        reply(str(exc)); return True
    log_fn('[ADMIN USER] Kullanıcı ayarı güncellendi.')
    reply(f'{name}: {description}.')
    send_telegram_message(cfg, f'Yönetici: {description}. /start ile durumunuzu kontrol edin.', chat_id=changed['chat_id'], log_fn=log_fn)
    return True


def handle_telegram_update(cfg, item, log_fn=print):
    msg = item.get('message') or {}
    chat = msg.get('chat') or {}
    chat_id = str(chat.get('id', ''))
    text = str(msg.get('text') or '').strip()
    if chat.get('type') != 'private' or not chat_id.isdigit() or not text:
        return
    admin_id = telegram_admin(cfg)
    is_admin = bool(admin_id and chat_id == admin_id)
    bot_call = normalize_callsign(cfg.get('bot_callsign', 'TA1FM-2'))

    def reply(message):
        return send_telegram_message(cfg, message, chat_id=chat_id, log_fn=log_fn)

    parts = text.split(maxsplit=1)
    cmd = parts[0].split('@', 1)[0].lower() if text.startswith('/') else ''
    arg = parts[1].strip() if len(parts) == 2 else ''
    users = load_telegram_users()
    my_name, info = find_user_by_chat(users, chat_id)
    if cmd in ADMIN_COMMANDS:
        if not is_admin:
            reply('Bu komut yalnızca yönetici içindir.')
            return
        handle_admin_command(cfg, cmd, arg, users, chat_id, log_fn=log_fn)
        return
    if cmd == '/start':
        if info:
            reply(f"Kullanıcı: {my_name}\nTür: {'Amatör' if info['type']=='ham' else 'Normal'}\nBağlı çağrı: {info['linked_call']}\nDurum: {user_status(info)}\n/help ile komutları görebilirsiniz.\n\n{HISTORY_NOTICE}")
        elif not cfg.get('tg_registration_open', True) and not is_admin:
            reply('Yeni kullanıcı kaydı şu anda kapalı.')
        else:
            _registration_waiting[chat_id] = {'stage':'type'}
            reply('TA1FM APRS Bot HA Edition 1.0 BETA2\nAmatör telsizci misiniz?\n1 - Evet (Amatör)\n2 - Hayır (Normal kullanıcı)\n1 veya 2 yazın. /cancel ile iptal.\n\n' + HISTORY_NOTICE)
        return
    if cmd == '/cancel':
        _registration_waiting.pop(chat_id, None)
        reply('Kayıt işlemi iptal edildi.')
        return
    if cmd == '/help':
        if info and info['type'] == 'normal' and not is_admin:
            reply(f"APRS'den size mesaj: {bot_call} adresine @{my_name} mesaj yazılır. Yalnızca bağlı çağrınızın SSID'leri kabul edilir.\n" + ('/aprs CAGRI MESAJ - sadece bağlı çağrıya gönderim (yetki açık).\n' if info['tx'] else 'APRS gönderim yetkiniz kapalıdır.\n') + HISTORY_NOTICE)
        else:
            reply(f'/start - Kayıt/durum\n/aprs CAGRI MESAJ - APRS mesajı gönder\nAPRS yanıtı: kayıtlı çağrınıza veya {bot_call} adresine @KULLANICI mesaj.\nAPRS teslimi garanti edilmez.' + ('\n/admin - Yönetici menüsü' if is_admin else '') + '\n' + HISTORY_NOTICE)
        return
    if not cmd and chat_id in _registration_waiting:
        if info:
            _registration_waiting.pop(chat_id, None)
            reply('Zaten kayıtlısınız. /start ile kontrol edin.')
            return
        if not cfg.get('tg_registration_open', True) and not is_admin:
            _registration_waiting.pop(chat_id, None)
            reply('Yeni kullanıcı kaydı kapalı.')
            return
        state = _registration_waiting[chat_id]
        stage = state['stage']
        if stage == 'type':
            choice = text.casefold()
            if choice in ('1', 'evet', 'amatör'):
                state['stage'] = 'ham_call'
                reply('APRS çağrı işaretinizi SSID dahil girin (TA1XXX-7).')
            elif choice in ('2', 'hayır', 'hayir', 'normal'):
                state['stage'] = 'alias'
                reply('Kullanıcı adı seçin: 3-12 ASCII harf/rakam/alt çizgi, harfle başlasın. Örnek: DERMAN.')
            else:
                reply('Lütfen 1 (Amatör) veya 2 (Normal) yazın.')
            return
        if stage == 'alias':
            alias = normalize_alias(text)
            if not alias or alias in users:
                reply('Kullanıcı adı geçersiz veya kullanımda. Çağrı işaretine benzeyen adlar ayrılmıştır. Başka ad yazın.')
                return
            state.update(stage='linked', alias=alias)
            reply('Amatör telsizci yakınınızın çağrı işaretini girin (ör. TA1FM).')
            return
        kind = 'ham' if stage == 'ham_call' else 'normal'
        name = normalize_callsign(text) if kind == 'ham' else state.get('alias')
        linked = base_call(text)
        if not name or not linked or name == bot_call or (kind == 'normal' and linked == base_call(bot_call) and normalize_callsign(text) == bot_call):
            reply('Geçersiz veya ayrılmış çağrı işareti. Tekrar yazın.')
            return
        status = 'active' if is_admin or not cfg.get('tg_admin_approval', False) else 'pending'
        record = make_user(kind, name, chat_id, linked, status)
        try:
            put_user(name, record, cfg=cfg)
        except ValueError as exc:
            if kind == 'normal' and name in load_telegram_users():
                state['stage'] = 'alias'
            reply(f'{exc} Tekrar deneyin veya /cancel yazın.')
            return
        _registration_waiting.pop(chat_id, None)
        log_fn(f'[TG REGISTER] {name} | {kind} | {status}')
        reply(f"Kayıt: {name}\nBağlı çağrı: {linked}\nDurum: {user_status(record)}\n" + (f'APRS alıcı: {bot_call}, mesaj: @{name} mesajınız. Gönderim yetkiniz varsayılan kapalı.' if kind == 'normal' else '/aprs CAGRI MESAJ ile gönderebilirsiniz (aktif kayıt gerekir).'))
        if admin_id and not is_admin:
            send_telegram_message(cfg, f"Yeni kayıt: {name}\nTür: {kind}\nBağlı çağrı: {linked}\nDurum: {user_status(record)}" + (f'\n/approve {name}' if status == 'pending' else f'\n/block {name}'), chat_id=admin_id, log_fn=log_fn)
        return
    if cmd != '/aprs':
        reply('Komutlar için /help yazın.' if info or is_admin else 'Kayıt olmak için /start yazın.')
        return
    if not is_admin and (not info or not info['active'] or not info['tx']):
        if info:
            bits=arg.split(maxsplit=1)
            if len(bits)==2 and normalize_callsign(bits[0]): record_history(cfg,'TG → APRS',my_name,normalize_callsign(bits[0]),telegram_ascii(bits[1]),'TX yetkisi yok',log_fn)
        reply('APRS gönderim yetkiniz yok. /start ile durumunuzu kontrol edin.')
        return
    body_parts = arg.split(maxsplit=1)
    if len(body_parts) != 2:
        reply('Kullanım: /aprs CAGRI MESAJ')
        return
    target = normalize_callsign(body_parts[0])
    body = telegram_ascii(body_parts[1])
    if not target or not body or any(c in body for c in '{}|~'):
        reply('Geçersiz çağrı veya mesaj. { } | ~ karakterlerini kullanmayın.')
        return
    if not is_admin and info['type'] == 'normal' and base_call(target) != info['linked_call']:
        record_history(cfg,'TG → APRS',my_name,target,body,'Bağlı çağrı uyuşmuyor',log_fn)
        reply('Sadece bağlı amatör telsizci yakınınıza gönderim yapabilirsiniz.')
        return
    prefix = f'@{my_name} ' if not is_admin and my_name else ''
    body = prefix + body
    if len(body) > 67:
        if is_admin:
            body = body[:67]
        else:
            reply(f'Mesaj çok uzun. Etiket hariç en fazla {67-len(prefix)} ASCII karakter kullanın.')
            return
    with _ais_lock:
        ais = _active_ais
        try:
            sent = ais is not None and send_aprs_message(ais, cfg, target, body, log_fn=log_fn, origin=my_name or bot_call)
        except Exception as exc:
            log_fn(f'[TG APRS ERR] {exc}')
            sent = False
    if sent:
        runtime_inc('tx')
        log_fn(f'[TG -> APRS] {my_name or bot_call} -> {target}')
        if info:
            try:
                touch_user(my_name, chat_id)
            except Exception as exc:
                log_fn(f'[TG ACTIVITY ERR] {exc}')
        reply('Paket APRS sistemine ulaştırıldı')
    else:
        runtime_inc('failed')
        if ais is None: record_history(cfg,'TG → APRS',my_name or bot_call,target,body,'Bağlantı hazır değil',log_fn)
        reply('APRS gönderimi başarısız veya bağlantı hazır değil. Tekrar deneyin.')


def telegram_worker(stop_event, worker_stop, log_fn=print):
    last_update_id=load_last_update_id()
    _registration_waiting.clear()
    log_fn('[TG THREAD] Bağımsız Telegram kontrolü başlatıldı (HA Edition 1.0 BETA2).')
    errors=0; last_error=None; last_log=0.0; suppressed=0
    def stopped(): return worker_stop.is_set() or (stop_event and stop_event.is_set())
    def wait(seconds):
        deadline=time.monotonic()+seconds
        while not stopped() and time.monotonic()<deadline:
            worker_stop.wait(min(.25,max(0,deadline-time.monotonic())))
    while not stopped():
        cfg=load_config()
        if not cfg.get('tg_enabled',True):
            wait(1); continue
        delay=tg_rate_delay()
        if delay>0:
            wait(min(delay,1)); continue
        try:
            # Notices before a long poll avoid delaying startup messages.
            if cfg.get('tg_system_notifications',True): drain_notices(cfg,log_fn=log_fn)
            else:
                while True:
                    try: _notice_queue.get_nowait()
                    except queue.Empty: break
            if tg_rate_delay()>0: continue
            items=poll_telegram_updates(cfg,last_update_id,log_fn=log_fn)
        except Exception as exc:
            errors+=1
            retry=getattr(exc,'retry',None)
            delay=max(min(60,5*2**min(errors-1,4)),retry or 0)
            if retry is not None: tg_defer(delay)
            kind=str(exc) if isinstance(exc,TelegramPollError) else type(exc).__name__
            now=time.monotonic()
            if kind!=last_error or now-last_log>=60:
                log_fn(f'[TG POLL ERR] {kind}; tekrar {delay:g} sn sonra; bastırılan: {suppressed}')
                last_error=kind; last_log=now; suppressed=0
            else: suppressed+=1
            runtime_set(tg_poll_down=True)
            wait(delay); continue
        if errors:
            log_fn(f'[TG RECOVERED] Telegram sorgusu düzeldi; {errors} hata.')
            if cfg.get('tg_system_notifications',True): notify_admin('tg_recovered','✅ Telegram bağlantısı yeniden kuruldu.',60)
            errors=0; last_error=None; suppressed=0
        runtime_set(tg_poll_down=False)
        for item in items:
            if stopped(): break
            upd_id=int(item['update_id'])
            if upd_id<=last_update_id: continue
            try: handle_telegram_update(load_config(),item,log_fn=log_fn)
            except Exception as exc:
                log_fn(f'[TG UPDATE ERR] {type(exc).__name__}'); break
            last_update_id=upd_id
            if not save_last_update_id(last_update_id): log_fn('[TG OFFSET ERR] Offset dosyası yazılamadı; tekrar riski var.')
        wait(.25)
    log_fn('[TG THREAD] Telegram kontrolü durduruldu.')


def forward_registered_message(ais, cfg, sender, recipient, text, msg_no=None,
                               via_bot=False, log_fn=print):
    """Route a message to exactly one registered recipient; never ACK for another station."""
    if not cfg.get("tg_enabled", True):
        return False
    try:
        users = load_telegram_users()
    except Exception as exc:
        log_fn(f"[TG USERS ERR] {exc}")
        return False
    recipient = normalize_callsign(recipient) or (normalize_alias(recipient) if via_bot else None)
    info = users.get(recipient)
    if not info or not info["active"] or not info["rx"]:
        if via_bot or info:
            record_history(cfg,"APRS → TG",sender,recipient or "?",text,"Alıcı aktif değil / RX kapalı",log_fn)
        if via_bot:
            log_fn(f"[TG ROUTE] Aktif alıcı yok: {recipient}")
        return False
    if info["type"] == "normal" and (not via_bot or base_call(sender) != info["linked_call"]):
        record_history(cfg,"APRS → TG",sender,recipient,text,"Bağlı çağrı uyuşmuyor",log_fn)
        log_fn(f"[TG ROUTE] Bağlı çağrı uyuşmuyor: {sender} -> {recipient}")
        return False
    chat_id = str(info["chat_id"])
    now = time.monotonic()
    for key, ts in list(_forwarded_messages.items()):
        if now - ts > 300:
            del _forwarded_messages[key]
    key = (sender, recipient, text, str(msg_no or ""), chat_id, via_bot)
    if msg_no and key in _forwarded_messages:
        delivered = True
    else:
        delivered = send_telegram_message(cfg,
            f"📡 APRS mesajı\nGönderen: {sender}\nAlıcı: {recipient}\nMesaj: {text}" + (f"\n\nYanıt: /aprs {sender} mesajınız" if info["tx"] else "\n\nAPRS yanıt yetkiniz kapalı."),
            chat_id=chat_id, log_fn=log_fn)
        runtime_inc("rx" if delivered else "failed")
        record_history(cfg,'APRS → TG',sender,recipient,text,'Telegram API kabul etti' if delivered else 'Telegram gönderimi başarısız',log_fn)
        if delivered and msg_no:
            _forwarded_messages[key] = now
    if delivered:
        try:
            touch_user(recipient, chat_id)
        except Exception as exc:
            log_fn(f"[TG ACTIVITY ERR] {exc}")
    if delivered and via_bot and msg_no:
        send_aprs_ack(ais, cfg, sender, msg_no, log_fn=log_fn)
    return delivered


def handle_packet(ais, packet, stop_event=None, log_fn=print):
    if stop_event is not None and stop_event.is_set():
        return

    runtime_set(last_packet=time.monotonic())
    if packet.get("format") != "message":
        return

    cfg = load_config()
    bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
    keyword = str(cfg.get("keyword", "QSL")).strip().upper() or "QSL"
    require_keyword = bool(cfg.get("require_keyword", True))
    cooldown_sec = max(0, int(cfg.get("cooldown_sec", 120)))
    one_qsl_per_24h = bool(cfg.get("one_qsl_per_24h", True))
    delay_between_msgs = max(0.5, float(cfg.get("delay_between_msgs", 2)))

    addresse = (packet.get("addresse") or "").strip().upper()
    sender = (packet.get("from") or "").strip().upper()
    if not sender or sender == bot_call:
        return
    # aprslib represents ACK/REJ packets with response, not always message_text.
    if packet.get("response") in ("ack", "rej"):
        if addresse == bot_call:
            log_fn(f"[APRS {packet['response'].upper()} RX] {sender} -> {bot_call}")
        return
    msg_text = (packet.get("message_text") or "").strip()
    if not msg_text or re.fullmatch(r"(?:ack|rej)[A-Za-z0-9]{1,5}", msg_text, re.IGNORECASE):
        return
    msg_no = packet.get("msgNo") or packet.get("message_number")
    if addresse != bot_call:
        # Direct messages to registered calls are copied, not acknowledged by the gateway.
        forward_registered_message(ais, cfg, sender, addresse, msg_text, msg_no, log_fn=log_fn)
        return
    if msg_text.startswith("@"):
        # Explicit addressing via the gateway: @CALL message. Never fall back to admin/QSL.
        fields = msg_text[1:].split(maxsplit=1)
        if len(fields) != 2 or not (normalize_callsign(fields[0]) or normalize_alias(fields[0])):
            log_fn("[TG ROUTE] Geçersiz @CAGRI mesaj biçimi.")
            return
        recipient = normalize_callsign(fields[0]) or normalize_alias(fields[0])
        forward_registered_message(ais, cfg, sender, recipient, fields[1], msg_no,
                                   via_bot=True, log_fn=log_fn)
        return
    if sender == "TA1FM":
        return

    log_fn(f"[PKT] {sender} -> {bot_call}: {msg_text}")
    record_history(cfg,"APRS → BOT",sender,bot_call,msg_text,"Bot aldı",log_fn)

    msg_no = packet.get("msgNo") or packet.get("message_number")
    if msg_no:
        send_aprs_ack(ais, cfg, sender, msg_no, log_fn=log_fn)

    # QSL off must not disable the ordinary admin inbox or APRS ACK.
    if not cfg.get("qsl_enabled", True):
        if cfg.get("tg_enabled", True) and telegram_admin(cfg):
            delivered = send_telegram_message(cfg, f"📡 APRS [{sender} -> {bot_call}]\n{msg_text}", log_fn=log_fn)
            runtime_inc("rx" if delivered else "failed")
            record_history(cfg,"APRS → TG",sender,bot_call,msg_text,"Telegram API kabul etti" if delivered else "Telegram gönderimi başarısız",log_fn)
        return

    # 1. Kısa süreli flood/spam bekleme süresi kontrolü
    now = time.time()
    if cooldown_sec > 0 and sender in last_seen and (now - last_seen[sender]) < cooldown_sec:
        rem = int(cooldown_sec - (now - last_seen[sender]))
        log_fn(f"[SKIP COOLDOWN] {sender} ({rem} sn kaldı)")
        return

    matched_keyword = keyword_matches(msg_text, keyword)
    reply_on_invalid = bool(cfg.get("reply_on_invalid_keyword", False))

    if require_keyword and not matched_keyword:
        if reply_on_invalid:
            last_seen[sender] = now
            reply_text = qsl_warning(cfg, keyword)
            if reply_text:
                send_aprs_message(ais, cfg, sender, reply_text, log_fn=log_fn)

            save_event({
                "card_no": None,
                "callsign": sender,
                "keyword": msg_text,
                "status": "invalid_keyword",
                "message": msg_text,
                "image_url": None,
                "file": None,
                "timestamp_utc": datetime.now(timezone.utc).isoformat()
            })

            upload_to_ftp(cfg, None, log_fn=log_fn)
            log_fn(f"[INVALID] {sender} -> Yanlış kelime uyarısı gönderildi: '{msg_text}'")
        else:
            log_fn(f"[IGNORE] {sender} -> Anahtar kelime ({keyword}) yok, sessiz geçildi: '{msg_text}'")
        tg_text = f"📡 APRS [{sender} -> {bot_call}]\n{msg_text}"
        if cfg.get("tg_enabled", True) and telegram_admin(cfg):
            delivered = send_telegram_message(cfg, tg_text, log_fn=log_fn)
            runtime_inc("rx" if delivered else "failed")
            record_history(cfg,"APRS → TG",sender,bot_call,msg_text,"Telegram API kabul etti" if delivered else "Telegram gönderimi başarısız",log_fn)
        return

    # 2. 24 saatte 1 QSL kontrolü (kalıcı: events.json üzerinden)
    if one_qsl_per_24h:
        rem_24h = get_remaining_24h_seconds(sender)
        if rem_24h > 0:
            last_seen[sender] = now
            hours = rem_24h // 3600
            mins = (rem_24h % 3600) // 60
            log_fn(f"[SKIP 24H QSL] {sender} son 24 saat içinde zaten QSL aldı ({hours} sa {mins} dk kaldı).")
            return

    last_seen[sender] = now
    used_label = keyword if matched_keyword else "ALL_MSG"
    card_no, card_url, out_path = generate_qsl_card(sender, used_label, msg_text, cfg)

    save_event({
        "card_no": card_no,
        "callsign": sender,
        "keyword": used_label,
        "status": "valid",
        "message": msg_text,
        "image_url": card_url,
        "file": str(out_path),
        "timestamp_utc": datetime.now(timezone.utc).isoformat()
    })

    upload_to_ftp(cfg, out_path, log_fn=log_fn)

    send_aprs_message(ais, cfg, sender, 'QSL: "Link Hazırlanıyor..."', log_fn=log_fn)
    time.sleep(delay_between_msgs)
    send_aprs_message(ais, cfg, sender, f"QSL #{card_no}: {card_url}", log_fn=log_fn)

    log_fn(f"[VALID] {sender} -> Kart #{card_no} üretildi ve link gönderildi ({card_url})")


def force_close_ais():
    global _active_ais
    with _ais_lock:
        if _active_ais is not None:
            try:
                _active_ais.close()
            except Exception:
                pass


def _sleep_interruptible(seconds: float, stop_event=None):
    end_time = time.time() + max(0.0, seconds)
    while time.time() < end_time:
        if stop_event is not None and stop_event.is_set():
            return
        time.sleep(0.2)



def run_bot(stop_event=None, log_fn=print):
    global _active_ais

    runtime_reset()
    log_fn = runtime_logger(log_fn)
    notify_admin("startup", "🚀 TA1FM APRS Bot HA Edition 1.0 BETA2 başlatıldı.", 0)
    tg_stop_event = threading.Event()
    tg_thread = threading.Thread(
        target=telegram_worker,
        args=(stop_event, tg_stop_event, log_fn),
        daemon=True,
        name="TA1FM-Telegram"
    )
    tg_thread.start()

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                break

            cfg = load_config()
            bot_call = str(cfg.get("bot_callsign", "TA1FM-2")).strip().upper()
            aprs_user = str(cfg.get("aprs_user", bot_call)).strip().upper()
            aprs_passcode = str(cfg.get("aprs_passcode", "-1")).strip()
            keyword = str(cfg.get("keyword", "QSL")).strip().upper()
            auto_reconnect = bool(cfg.get("auto_reconnect", True))
            reconnect_delay = max(3, int(cfg.get("reconnect_delay_sec", 10)))
            mode_text = (
                "QSL KAPALI" if not cfg.get("qsl_enabled", True) else
                "SADECE ANAHTAR KELİME"
                if cfg.get("require_keyword", True)
                else "HER GELEN MESAJA QSL"
            )

            ais = aprslib.IS(aprs_user, passwd=aprs_passcode, port=14580)

            try:
                active_filter = aprs_message_filter(cfg, log_fn=log_fn)
                ais.set_filter(active_filter)
                ais.connect()
                log_fn(f"[APRS FILTER] {active_filter}")

                with _ais_lock:
                    _active_ais = ais
                runtime_set(aprs=True)
                runtime_inc("connections")
                with _runtime_lock:
                    connections = _runtime["connections"]
                notify_admin("aprs_recovered" if connections > 1 else "aprs_up", "✅ APRS-IS bağlantısı " + ("yeniden kuruldu." if connections > 1 else "kuruldu."), 60)

                log_fn(
                    f"APRS-IS bağlandı... Hedef: {bot_call} | "
                    f"Kelime: {keyword} | Mod: {mode_text}"
                )

                while True:
                    if stop_event is not None and stop_event.is_set():
                        break

                    if _reconnect_requested.is_set():
                        _reconnect_requested.clear()
                        log_fn("[ADMIN RECONNECT] APRS-IS bağlantısı yenileniyor.")
                        break
                    live_cfg=load_config()
                    beacon_tick(live_cfg,log_fn)
                    desired_filter = aprs_message_filter(live_cfg, log_fn=log_fn)
                    if desired_filter != active_filter:
                        with _ais_lock:
                            # sendall sets a socket timeout, unlike set_filter on a nonblocking socket.
                            ais.sendall(f"#filter {desired_filter}")
                            ais.filter = desired_filter
                        active_filter = desired_filter
                        log_fn(f"[APRS FILTER] {active_filter}")
                    try:
                        ais.consumer(
                            lambda pkt: handle_packet(
                                ais, pkt,
                                stop_event=stop_event,
                                log_fn=log_fn
                            ),
                            blocking=False
                        )
                    except Exception as exc:
                        if not getattr(ais, "_connected", True):
                            raise
                        if (
                            "10035" not in str(exc)
                            and "negative integer" not in str(exc).lower()
                        ):
                            log_fn(f"[APRS WARN] {exc}")

                    if stop_event is not None and stop_event.is_set():
                        break
                    if not getattr(ais, "_connected", True):
                        raise ConnectionError("APRS-IS bağlantısı kapandı.")

                    _sleep_interruptible(0.5, stop_event)

            except KeyboardInterrupt:
                log_fn("Durduruldu.")
                break

            except Exception as exc:
                if stop_event is not None and stop_event.is_set():
                    break

                runtime_set(aprs=False)
                with _ais_lock:
                    if _active_ais is ais:
                        _active_ais = None
                    try:
                        ais.close()
                    except Exception:
                        pass
                notify_admin("aprs_down", "⚠️ APRS-IS bağlantısı kesildi veya kurulamadı. /status ile kontrol edin.", 120)
                log_fn(f"[BAĞLANTI HATASI] {exc}")

                if not auto_reconnect:
                    log_fn("[INFO] Otomatik yeniden bağlanma kapalı; Telegram yönetimi çalışıyor. /reconnect bekleniyor.")
                    while not (stop_event and stop_event.is_set()):
                        if _reconnect_requested.wait(timeout=0.5):
                            _reconnect_requested.clear()
                            break
                        if load_config().get("auto_reconnect", True):
                            break
                    continue

                log_fn(
                    f"[RECONNECT] {reconnect_delay} sn sonra yeniden bağlanılacak..."
                )
                retry_until = time.monotonic() + reconnect_delay
                while time.monotonic() < retry_until:
                    if _reconnect_requested.is_set() or (stop_event and stop_event.is_set()):
                        _reconnect_requested.clear()
                        break
                    time.sleep(0.2)

            finally:
                runtime_set(aprs=False)
                with _ais_lock:
                    if _active_ais is ais:
                        _active_ais = None

                    try:
                        ais.close()
                    except Exception:
                        pass

            if stop_event is not None and stop_event.is_set():
                break

    finally:
        tg_stop_event.set()

        with _ais_lock:
            if _active_ais is not None:
                try:
                    _active_ais.close()
                except Exception:
                    pass
                _active_ais = None

        # The next GUI Start must not create a second polling worker.
        tg_thread.join()
        runtime_set(started=None, aprs=False)
        log_fn("APRS-IS bağlantısı kapatıldı. Bot durduruldu.")
if __name__ == "__main__":
    run_bot()