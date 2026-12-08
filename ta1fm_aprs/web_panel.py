"""HA Ingress control panel for the BETA3 engine. No direct external ports."""
import io
import csv
import sqlite3
import json
import os
import re
import secrets
import signal
import threading
import time
import zipfile
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from PIL import Image
import bot

DATA = bot.BASE_DIR
MARKER = DATA / 'bot_enabled'
CSRF = secrets.token_urlsafe(32)
LOCK = threading.RLock()
LOG_LOCK = threading.RLock()
LOG = deque(maxlen=250)
WORKER = None
STOP = threading.Event()
MAX_UPLOAD = 64 * 1024 * 1024
SECRET_KEYS = {'aprs_passcode', 'ftp_pass', 'tg_bot_token'}
IDENTITY_KEYS = {'bot_callsign','aprs_user','aprs_passcode','tg_bot_token','tg_default_chat_id'}
FILES = {'config.json','telegram_users.json','events.json','tg_offset.txt','communications.json','template.png','template.jpg','QSL_TA1FM_to_TA1FM_2026-10-16.jpg'}

def log(msg):
    text = str(msg)
    # Protect configured credentials even in dependency exception messages.
    cfg = bot.load_config()
    for key in SECRET_KEYS:
        val = str(cfg.get(key, ''))
        if val and val != '-1':
            text = text.replace(val, '[GIZLI]')
    line = f'[{datetime.now():%H:%M:%S}] {text}'
    with LOG_LOCK:
        LOG.append(line)
    if text.startswith(('[HABERLESME]','[PKT]','[APRS TX PACKET]','[IGNORE]','[INVALID]')):
        print(f'[{datetime.now():%H:%M:%S}] {text.split("]",1)[0]}] (ayrıntı yönetici panelinde)',flush=True)
    else: print(line, flush=True)

def running():
    return WORKER is not None and WORKER.is_alive()

def validate_config(changes, current):
    if not isinstance(changes, dict) or set(changes) - set(bot.DEFAULT_CONFIG):
        raise ValueError('Geçersiz ayar alanı.')
    cfg = dict(current)
    for key, value in changes.items():
        default = bot.DEFAULT_CONFIG[key]
        if isinstance(default, bool):
            if type(value) is not bool: raise ValueError('Geçersiz aç/kapat ayarı.')
        elif key in ('cooldown_sec','reconnect_delay_sec','ftp_port','delay_between_msgs','history_days','beacon_minutes','status_minutes'):
            limits = {'cooldown_sec':(0,86400),'reconnect_delay_sec':(3,3600),'ftp_port':(1,65535),'delay_between_msgs':(0.5,60),'history_days':(7,90),'beacon_minutes':(5,1440),'status_minutes':(5,1440)}
            if type(value) not in (int,float) or not limits[key][0] <= value <= limits[key][1] or (key != 'delay_between_msgs' and int(value) != value):
                raise ValueError('Sayısal ayar sınır dışında: '+key)
            value = float(value) if key == 'delay_between_msgs' else int(value)
        elif not isinstance(value,str) or len(value)>2048 or '\n' in value or '\r' in value:
            raise ValueError('Geçersiz metin alanı: '+key)
        cfg[key] = value
    for key in ('bot_callsign','aprs_user'):
        call = bot.normalize_callsign(cfg[key])
        if not call: raise ValueError('Geçerli APRS çağrı işareti gerekli.')
        cfg[key] = call
    if cfg['bot_callsign'] != cfg['aprs_user']:
        raise ValueError('Bot çağrısı ile APRS kullanıcı adı aynı olmalı.')
    cfg['keyword'] = cfg['keyword'].strip().upper()
    if not re.fullmatch(r'[A-Z0-9]{1,20}',cfg['keyword']): raise ValueError('Anahtar kelime 1–20 ASCII harf/rakam olmalı.')
    if not re.fullmatch(r'-1|[0-9]{1,5}',cfg['aprs_passcode']): raise ValueError('APRS passcode geçersiz.')
    if cfg['tg_enabled'] and (not re.fullmatch(r'[1-9][0-9]*',cfg['tg_default_chat_id']) or not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',cfg['tg_bot_token'])):
        raise ValueError('Telegram için geçerli token ve yönetici Chat ID gerekli.')
    if cfg['ftp_enabled'] and not all(str(cfg[k]).strip() for k in ('ftp_host','ftp_user','ftp_pass','base_url')):
        raise ValueError('FTP aktifken sunucu, kullanıcı, şifre ve URL gerekli.')
    if cfg['history_days'] not in (7,30,90): raise ValueError('Saklama süresi 7, 30 veya 90 gün olmalı.')
    if cfg['beacon_lat'] or cfg['beacon_lon'] or cfg['beacon_enabled']:
        bot.beacon_payload(cfg,'position')
    if cfg['status_enabled'] or cfg['beacon_status']: bot.beacon_payload(cfg,'status')
    return cfg

def worker_main():
    try:
        bot.run_bot(stop_event=STOP,log_fn=log)
    except Exception as exc:
        log('[BOT HATA] '+type(exc).__name__)
    finally:
        bot.runtime_set(started=None,aprs=False)

def start():
    global WORKER
    with LOCK:
        if running(): raise ValueError('Bot zaten çalışıyor veya durduruluyor.')
        cfg=validate_config({},bot.load_config())
        if cfg['aprs_passcode']=='-1': raise ValueError('Önce geçerli APRS passcode girin veya Windows ayarlarını aktarın.')
        if cfg['bot_callsign'] in bot.load_telegram_users(): raise ValueError('Bot çağrısı kullanıcı listesinde olamaz.')
        STOP.clear()
        MARKER.touch()
        WORKER=threading.Thread(target=worker_main,daemon=True,name='TA1FM-Engine')
        WORKER.start()
        log('[SISTEM] Bot başlatılıyor.')

def stop(persist=True):
    with LOCK:
        if persist: MARKER.unlink(missing_ok=True)
        STOP.set()
        if running(): threading.Thread(target=bot.force_close_ais,daemon=True).start()
        log('[SISTEM] Durdurma istendi.')

def require_stopped():
    if running(): raise ValueError('Bu işlem için botu durdurun ve tamamen kapanmasını bekleyin.')

def settings(changes):
    with LOCK, bot._users_lock, bot._config_lock:
        old=bot.load_config()
        if not isinstance(changes,dict): raise ValueError('Geçersiz ayar.')
        if running() and any(k in IDENTITY_KEYS and old.get(k)!=v for k,v in changes.items()):
            raise ValueError('Bağlantı kimliklerini değiştirmeden önce botu durdurun.')
        cfg=validate_config(changes,old)
        if cfg['bot_callsign'] in bot.load_telegram_users(): raise ValueError('Bot çağrısı kullanıcı listesinde olamaz.')
        bot.update_config({k:v for k,v in cfg.items() if k in bot.DEFAULT_CONFIG and v!=old.get(k)})
    if 'history_days' in changes: bot.read_history(limit=1)
    log('[AYAR] Web panelinden ayarlar kaydedildi.')

def user_action(data):
    action=data.get('action'); name=str(data.get('name','')).strip().upper()
    if action=='save':
        kind=data.get('type'); old_name=data.get('old_name') or None
        name=bot.normalize_callsign(name) if kind=='ham' else bot.normalize_alias(name) if kind=='normal' else None
        linked=bot.base_call(name if kind=='ham' else data.get('linked_call'))
        chat=str(data.get('chat_id','')).strip()
        if not name or not linked or not re.fullmatch(r'[1-9][0-9]*',chat): raise ValueError('Geçerli kullanıcı, çağrı ve Chat ID gerekli.')
        if type(data.get('rx')) is not bool or type(data.get('tx')) is not bool: raise ValueError('Geçersiz RX/TX.')
        with bot._users_lock:
            users=bot.load_telegram_users(); old=users.get(old_name,{})
            if kind=='normal' and data['tx'] and not (old.get('type')=='normal' and old.get('tx')) and not data.get('tx_confirm'):
                raise ValueError('Normal kullanıcı TX için mevzuat onayı gerekli.')
            info=bot.make_user(kind,name,chat,linked,data.get('status','active'),data['rx'],data['tx'])
            if old: info['registered_utc']=old.get('registered_utc') or info['registered_utc']
            bot.put_user(name,info,old_name=old_name)
    elif action in ('block','unblock','approve','delete'):
        bot.manage_user(name,action)
    else: raise ValueError('Bilinmeyen kullanıcı işlemi.')
    log('[KULLANICI] Web yönetimi: '+str(name))

def allowed_file(name):
    return name in FILES or bool(re.fullmatch(r'qsl_out/q[0-9]+\.png',name))

def check_file(name, raw, proposed_cfg=None):
    if name=='config.json':
        d=json.loads(raw.decode('utf-8-sig'))
        if not isinstance(d,dict): raise ValueError('Ayar dosyası geçersiz.')
        cfg=validate_config({k:v for k,v in d.items() if k in bot.DEFAULT_CONFIG},bot.DEFAULT_CONFIG)
        return json.dumps(cfg,ensure_ascii=False,indent=2).encode()
    if name=='telegram_users.json':
        d=bot.validate_users(json.loads(raw.decode('utf-8-sig')))
        if (proposed_cfg or bot.load_config())['bot_callsign'] in d: raise ValueError('Bot çağrısı kullanıcı olamaz.')
        return json.dumps(d,ensure_ascii=False,indent=2).encode()
    if name=='events.json':
        d=json.loads(raw.decode('utf-8-sig'))
        if not isinstance(d,list) or len(d)>bot.MAX_EVENTS or any(not isinstance(x,dict) for x in d): raise ValueError('Olay dosyası geçersiz.')
        if any(x.get('card_no') is not None and (type(x['card_no']) is not int or x['card_no']<0) for x in d): raise ValueError('Kart numarası geçersiz.')
        return json.dumps(d,ensure_ascii=False,indent=2).encode()
    if name=='communications.json':
        d=json.loads(raw.decode('utf-8-sig'))
        if not isinstance(d,list) or len(d)>50000: raise ValueError('Haberleşme yedeği geçersiz.')
        for row in d:
            if not isinstance(row,dict) or type(row.get('ts')) not in (int,float) or not 0<row['ts']<time.time()+86400 or row.get('direction') not in ('TG → APRS','APRS → TG','APRS → BOT','BOT → APRS') or any(not isinstance(row.get(k),str) or len(row[k])>512 for k in ('sender','recipient','body','result')): raise ValueError('Haberleşme kaydı geçersiz.')
        return json.dumps(d,ensure_ascii=False).encode()
    if name=='tg_offset.txt':
        d=raw.decode('utf-8-sig').strip()
        if not re.fullmatch(r'[0-9]{1,20}',d): raise ValueError('Telegram offset geçersiz.')
        return d.encode()
    if name.endswith(('.jpg','.png')):
        with Image.open(io.BytesIO(raw)) as im:
            if im.width*im.height>20_000_000 or im.format not in ('PNG','JPEG'): raise ValueError('Görsel boyutu/türü geçersiz.')
            im.verify()
    return raw

def write_files(files):
    # Validate every member before any persistent data is changed.
    with LOCK:
        require_stopped()
        cfg=bot.load_config()
        if 'config.json' in files:
            files['config.json']=check_file('config.json',files['config.json'])
            cfg=json.loads(files['config.json'])
        for name in list(files):
            if name!='config.json': files[name]=check_file(name,files[name],cfg)
        if 'telegram_users.json' not in files and cfg['bot_callsign'] in bot.load_telegram_users(): raise ValueError('Bot çağrısı kullanıcı listesinde.')
        with bot._users_lock,bot._config_lock:
            for name,raw in files.items():
                if name=='communications.json':
                    from contextlib import closing
                    with bot._history_lock, closing(bot.history_db()) as db, db:
                        db.execute('DELETE FROM messages')
                        db.executemany('INSERT INTO messages(ts,direction,sender,recipient,body,result) VALUES(?,?,?,?,?,?)',[(r['ts'],r['direction'],*(bot.redact_secrets(cfg,r[k]) for k in ('sender','recipient','body','result'))) for r in reversed(json.loads(raw))])
                        bot.history_prune(db,cfg)
                    continue
                target=DATA/name; target.parent.mkdir(parents=True,exist_ok=True)
                tmp=target.with_name(target.name+'.import.tmp'); tmp.write_bytes(raw); tmp.replace(target)
        log('[YEDEK] Dosya aktarımı tamamlandı: '+', '.join(files)[:300])

def import_zip(raw):
    files={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist())>2000: raise ValueError('Çok fazla dosya.')
        total=0
        for info in z.infolist():
            if info.is_dir(): continue
            name=info.filename.replace('\\','/')
            if not allowed_file(name): continue
            if name in files: raise ValueError('Yinelenen yedek dosyası.')
            total+=info.file_size
            if total>MAX_UPLOAD: raise ValueError('Açılmış ZIP 64 MB sınırını aşıyor.')
            files[name]=z.read(info)
    if not files: raise ValueError('ZIP kökünde desteklenen dosya yok. Üst klasör olmadan sıkıştırın.')
    write_files(files)

def export_zip():
    with LOCK:
        require_stopped()
        buf=io.BytesIO(); total=0
        with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
            hist=json.dumps(bot.read_history(limit=50000),ensure_ascii=False).encode()
            total+=len(hist); z.writestr('communications.json',hist)
            for path in [*(DATA/n for n in sorted(FILES-{'communications.json'})),*bot.OUT_DIR.glob('q*.png')]:
                name=path.relative_to(DATA).as_posix()
                if path.is_file() and allowed_file(name):
                    total+=path.stat().st_size
                    if total>MAX_UPLOAD: raise ValueError('Yedek 64 MB sınırını aşıyor.')
                    z.write(path,name)
        return buf.getvalue()

def state():
    cfg=bot.load_config(); users=bot.load_telegram_users()
    with LOG_LOCK: logs=list(LOG)
    return {'running':running(),'stopping':running() and STOP.is_set(), 'enabled':MARKER.exists(),
            'config':{k:('' if k in SECRET_KEYS else v) for k,v in cfg.items() if k in bot.DEFAULT_CONFIG},
            'secrets':{k:bool(cfg.get(k) and cfg.get(k)!='-1') for k in SECRET_KEYS},
            'users':users,'status':bot.system_status(cfg),'stats':bot.system_stats(users),'logs':logs,
            'warning':bot.qsl_warning(cfg),'beacons':bot.beacon_state(),'csrf':CSRF}

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup(); self.connection.settimeout(30)
    def log_message(self,*args): pass
    def trusted(self):
        return self.client_address[0]=='172.30.32.2' or (os.environ.get('TA1FM_LOCAL_TEST')=='1' and self.client_address[0]=='127.0.0.1')
    def respond(self,code,body,mime='application/json; charset=utf-8',extra=None):
        if isinstance(body,dict): body=json.dumps(body,ensure_ascii=False).encode()
        if isinstance(body,str): body=body.encode()
        self.send_response(code); self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if not self.trusted(): return self.respond(403,{'error':'Ingress gerekli.'})
        path=urlsplit(self.path).path
        try:
            if path=='/': return self.respond(200,Path(__file__).with_name('index.html').read_bytes(),'text/html; charset=utf-8')
            if path=='/api/state': return self.respond(200,state())
            if path=='/api/history':
                q=parse_qs(urlsplit(self.path).query)
                return self.respond(200,{'rows':bot.read_history(q.get('q',[''])[0][:128],q.get('direction',[''])[0][:32],limit=200,before=q.get('before',[None])[0])})
            if path=='/health': return self.respond(200,{'ok':True})
            return self.respond(404,{'error':'Bulunamadı.'})
        except Exception as exc:
            return self.respond(400,{'error':str(exc) if isinstance(exc,ValueError) else 'Veriler okunamadı: '+type(exc).__name__})
    def do_POST(self):
        if not self.trusted() or not secrets.compare_digest(self.headers.get('X-TA1FM-CSRF',''),CSRF): return self.respond(403,{'error':'Oturumu yenileyin.'})
        path=urlsplit(self.path).path
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<=n<=MAX_UPLOAD: raise ValueError('Dosya 64 MB sınırını aşıyor.')
            if path not in ('/api/import','/api/file') and n>64*1024: raise ValueError('İstek çok büyük.')
            raw=self.rfile.read(n)
            if len(raw)!=n: raise ValueError('Eksik aktarım.')
            if path=='/api/import': import_zip(raw)
            elif path=='/api/file':
                name=self.headers.get('X-TA1FM-File','')
                if name not in FILES: raise ValueError('Desteklenmeyen dosya.')
                write_files({name:raw})
            elif path=='/api/export': return self.respond(200,export_zip(),'application/zip',{'Content-Disposition':'attachment; filename="TA1FM-data.zip"'})
            else:
                d=json.loads(raw or b'{}')
                if not isinstance(d,dict): raise ValueError('Geçersiz istek.')
                if path=='/api/start': start()
                elif path=='/api/stop': stop()
                elif path=='/api/settings': settings(d)
                elif path=='/api/user':
                    with LOCK: user_action(d)
                elif path=='/api/reconnect':
                    if not running() or STOP.is_set(): raise ValueError('Bot çalışmıyor.')
                    bot._reconnect_requested.set()
                elif path=='/api/send':
                    target=bot.normalize_callsign(d.get('target')); text=bot.telegram_ascii(str(d.get('text','')))
                    if not target or not text or len(text)>67 or any(c in text for c in '{}|~'): raise ValueError('Geçerli hedef ve 1–67 karakter mesaj gerekli.')
                    with LOCK:
                        if not running() or STOP.is_set(): raise ValueError('Bot çalışmıyor.')
                        with bot._ais_lock:
                            if bot._active_ais is None: raise ValueError('APRS bağlantısı hazır değil.')
                            if not bot.send_aprs_message(bot._active_ais,bot.load_config(),target,text,log_fn=log): raise ValueError('Gönderim başarısız.')
                elif path=='/api/beacon':
                    if not running() or STOP.is_set(): raise ValueError('Bot çalışmıyor.')
                    bot.send_beacon(bot.load_config(),d.get('kind'),log_fn=log)
                elif path=='/api/history-clear':
                    if d.get('confirm') is not True: raise ValueError('Silme onayı gerekli.')
                    bot.clear_history(); log('[HISTORY] Haberleşme geçmişi temizlendi.')
                elif path=='/api/history-export':
                    rows=bot.read_history(str(d.get('q',''))[:128],str(d.get('direction',''))[:32],limit=50000)
                    f=io.StringIO(); w=csv.writer(f); w.writerow(['Tarih (UTC)','Yön','Gönderen','Alıcı','Mesaj','Durum'])
                    def cell(x):
                        x=str(x); return "'"+x if x.lstrip().startswith(('=','+','-','@','\t','\r')) else x
                    for r in rows: w.writerow([datetime.fromtimestamp(r['ts'],__import__('datetime').timezone.utc).isoformat(),*(cell(r[k]) for k in ('direction','sender','recipient','body','result'))])
                    return self.respond(200,f.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8',{'Content-Disposition':'attachment; filename="TA1FM-communications.csv"'})
                elif path=='/api/clear':
                    with LOG_LOCK: LOG.clear()
                else: return self.respond(404,{'error':'Bulunamadı.'})
            return self.respond(200,{'ok':True})
        except (ValueError,KeyError,zipfile.BadZipFile) as exc: return self.respond(400,{'error':str(exc)})
        except Exception as exc:
            log('[WEB HATA] '+type(exc).__name__)
            return self.respond(500,{'error':'İşlem başarısız: '+type(exc).__name__})

def main():
    os.umask(0o077)
    server=ThreadingHTTPServer(('0.0.0.0',8099),Handler)
    server.daemon_threads=True
    closing=threading.Event()
    def shutdown(*args): closing.set(); threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,shutdown); signal.signal(signal.SIGINT,shutdown)
    def supervise():
        next_prune=0
        while not closing.wait(10):
            if time.monotonic()>=next_prune:
                try: bot.read_history(limit=1)
                except Exception as exc: log("[HISTORY ERR] "+type(exc).__name__)
                next_prune=time.monotonic()+3600
            with LOCK:
                if MARKER.exists() and not running():
                    try: start()
                    except Exception as exc: log('[BASLATMA HATA] '+type(exc).__name__)
    if MARKER.exists():
        try: start()
        except Exception as exc: log('[BASLATMA HATA] '+type(exc).__name__)
    threading.Thread(target=supervise,daemon=True).start()
    log('[WEB] Home Assistant Ingress paneli hazır; port 8099.')
    try: server.serve_forever()
    finally:
        closing.set(); stop(persist=False)
        if WORKER: WORKER.join(timeout=45)
        server.server_close()

if __name__=='__main__': main()
