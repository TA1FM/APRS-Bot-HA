import os, sys, tempfile, types, json, io, time, unittest, urllib.error, threading, zipfile
from unittest.mock import patch
from pathlib import Path
os.environ['TA1FM_DATA_DIR']=tempfile.mkdtemp()
sys.path.insert(0,str(Path(__file__).resolve().parent / 'ta1fm_aprs'))
try: import aprslib
except ImportError: sys.modules['aprslib']=types.SimpleNamespace(IS=None)
import bot, web_panel as web
class FakeAIS:
    _connected=True
    def __init__(self): self.packets=[]
    def sendall(self,p): self.packets.append(p)
def noop(*a,**k): pass
class Test(unittest.TestCase):
    def setUp(self):
        bot.clear_history(); bot.runtime_reset(); bot._tg_retry_until=0
        bot.last_seen.clear(); bot._forwarded_messages.clear(); bot._registration_waiting.clear()
        bot._active_ais=FakeAIS(); self.ais=bot._active_ais
        self.cfg=bot.update_config({**bot.DEFAULT_CONFIG,'aprs_passcode':'98765','tg_enabled':True,'tg_bot_token':'123:fake_token','tg_default_chat_id':'100','keyword':'73','ftp_enabled':False})
        bot.save_telegram_users({'TA2AAA-7':bot.make_user('ham','TA2AAA-7','200','TA2AAA'), 'TA3BBB':bot.make_user('ham','TA3BBB','300','TA3BBB'), 'AYSE':bot.make_user('normal','AYSE','400','TA2AAA',tx=True)})
    def update(self,chat,text): return {'message':{'chat':{'id':chat,'type':'private'},'text':text}}
    def test_keyword(self):
        for x in ['73','73!','(73)','Gorusuruz 73']: self.assertTrue(bot.keyword_matches(x,'73'))
        for x in ['12373','73ABC','7373']: self.assertFalse(bot.keyword_matches(x,'73'))
    def test_coordinates(self):
        self.assertEqual(bot.aprs_coord(40.5,True),'4030.00N'); self.assertEqual(bot.aprs_coord(-27.25,False),'02715.00W'); self.assertEqual(bot.aprs_coord(89.999999,True),'9000.00N')
        for x in ['nan','inf',91,'']: self.assertRaises(ValueError,bot.aprs_coord,x,True)
    def test_payload(self):
        c={**self.cfg,'beacon_lat':'40.5','beacon_lon':'27.25','beacon_comment':'Test','beacon_symbol':'/-','beacon_status':'Test status'}
        self.assertEqual(bot.beacon_payload(c,'position'),'=4030.00N/02715.00E-Test'); self.assertEqual(bot.beacon_payload(c,'status'),'>Test status')
        self.assertRaises(ValueError,bot.beacon_payload,{**c,'beacon_comment':'x'*44},'position'); self.assertRaises(ValueError,bot.beacon_payload,{**c,'beacon_status':'x'*63},'status')
    def test_schedule(self):
        c={**self.cfg,'beacon_enabled':True,'status_enabled':True,'beacon_lat':'40','beacon_lon':'27'}
        bot.beacon_tick(c,noop); bot.beacon_tick(c,noop); self.assertEqual(len(self.ais.packets),2)
        self.assertEqual(bot.beacon_state()['position']['count'],1)
        bot._beacon_last['position']-=1801; bot._beacon_attempt['position']-=61; bot.beacon_tick(c,noop); self.assertEqual(len(self.ais.packets),3)
    def test_disabled(self):
        bot.beacon_tick(self.cfg,noop); self.assertEqual(self.ais.packets,[])
    def test_no_initial(self):
        c={**self.cfg,'beacon_enabled':True,'beacon_on_connect':False,'beacon_lat':'40','beacon_lon':'27'}; bot.beacon_tick(c,noop); self.assertEqual(len(self.ais.packets),0)
    def test_tx(self):
        with patch.object(bot,'send_telegram_message',return_value=True) as tg:
            bot.handle_telegram_update(self.cfg,self.update(200,'/aprs TA3BBB merhaba'),noop)
            self.assertEqual(tg.call_args.args[1],'Paket APRS sistemine ulaştırıldı')
        self.assertIn('@TA2AAA-7 merhaba',self.ais.packets[0]); r=bot.read_history()[0];self.assertEqual((r['direction'],r['sender'],r['recipient']),('TG → APRS','TA2AAA-7','TA3BBB'))
    def test_rx_routing(self):
        with patch.object(bot,'send_telegram_message',return_value=True) as tg:
            for user in ('TA2AAA-7','TA3BBB'):
                bot.handle_packet(self.ais,{'format':'message','from':'TA4CCC','addresse':user,'message_text':'test'},log_fn=noop)
            self.assertEqual([x.kwargs['chat_id'] for x in tg.call_args_list],['200','300'])
        self.assertEqual({r['recipient'] for r in bot.read_history()},{'TA2AAA-7','TA3BBB'})
    def test_alias(self):
        with patch.object(bot,'send_telegram_message',return_value=True) as tg:
            for sender in ('TA2AAA-9','TA3BBB'):
                bot.handle_packet(self.ais,{'format':'message','from':sender,'addresse':'TA1FM-2','message_text':'@AYSE merhaba'},log_fn=noop)
            self.assertEqual(tg.call_count,1);self.assertEqual(tg.call_args.kwargs['chat_id'],'400')
        self.assertEqual(len(bot.read_history()),2)
    def test_denied(self):
        bot.manage_user('TA2AAA-7','block')
        with patch.object(bot,'send_telegram_message',return_value=True):bot.handle_telegram_update(self.cfg,self.update(200,'/aprs TA3BBB test'),noop)
        self.assertEqual(self.ais.packets,[]); self.assertEqual(bot.read_history()[0]['result'],'TX yetkisi yok')
    def test_qsl(self):
        with patch.object(bot,'generate_qsl_card',return_value=(1001,'https://example.invalid/q1001.png',Path('/tmp/no.png'))) as card,patch.object(bot,'upload_to_ftp',return_value=True),patch.object(bot,'save_event'),patch.object(bot,'get_remaining_24h_seconds',return_value=0),patch.object(bot.time,'sleep'):
            bot.handle_packet(self.ais,{'format':'message','from':'TA4CCC','addresse':'TA1FM-2','message_text':'Gorusuruz 73!'},log_fn=noop)
            self.assertEqual(card.call_count,1);self.assertEqual(len(self.ais.packets),2)
    def test_history_filter(self):
        bot.record_history(self.cfg,'TG → APRS','TA2AAA','TA3BBB','test','OK',noop);bot.record_history(self.cfg,'APRS → TG','TA3BBB','AYSE','other','OK',noop)
        self.assertEqual(len(bot.read_history('ayse')),1);self.assertEqual(len(bot.read_history(direction='TG → APRS')),1)
        self.assertEqual(len(bot.read_history(before=bot.read_history()[0]['id'])),1)
    def test_history_retention(self):
        bot.record_history(self.cfg,'TG → APRS','a','b','test','OK',noop)
        from contextlib import closing
        with closing(bot.history_db()) as db, db: db.execute('UPDATE messages SET ts=?',(time.time()-31*86400,))
        self.assertEqual(bot.read_history(),[])
    def test_secrets(self):
        bot.record_history(self.cfg,'TG → APRS','a','b','123:fake_token 98765','OK',noop);r=bot.read_history()[0];self.assertNotIn('fake_token',r['body']);self.assertNotIn('98765',r['body'])
    def test_poll(self):
        with patch.object(bot.urllib.request,'urlopen',return_value=io.BytesIO(b'{"ok":true,"result":[]}')) as url:
            self.assertEqual(bot.poll_telegram_updates(self.cfg,12),[]);self.assertIn('timeout=10',url.call_args.args[0].full_url);self.assertEqual(url.call_args.kwargs['timeout'],20)
    def test_429(self):
        err=urllib.error.HTTPError('https://example.invalid',429,'rate',{},io.BytesIO(b'{"parameters":{"retry_after":42}}'))
        with patch.object(bot.urllib.request,'urlopen',side_effect=err):
            with self.assertRaises(bot.TelegramPollError) as e:bot.poll_telegram_updates(self.cfg,0)
            self.assertEqual(e.exception.retry,42)
        bot.tg_defer(42)
        with patch.object(bot.urllib.request,'urlopen') as url:
            self.assertFalse(bot.send_telegram_message(self.cfg,'test'));url.assert_not_called()
    def test_502(self):
        with patch.object(bot.urllib.request,'urlopen',side_effect=urllib.error.HTTPError('https://example.invalid',502,'bad',{},None)):
            with self.assertRaises(bot.TelegramPollError) as e:bot.poll_telegram_updates(self.cfg,0)
            self.assertIsNone(e.exception.retry);self.assertEqual(str(e.exception),'HTTP 502')
    def test_admin(self):
        with patch.object(bot,'send_telegram_message',return_value=True):
            bot.handle_telegram_update(self.cfg,self.update(200,'/txoff TA3BBB'),noop); self.assertTrue(bot.load_telegram_users()['TA3BBB']['tx'])
            bot.handle_telegram_update(self.cfg,self.update(100,'/txoff TA3BBB'),noop); self.assertFalse(bot.load_telegram_users()['TA3BBB']['tx'])
    def test_config(self):
        c=web.validate_config({'history_days':7,'beacon_lat':'40','beacon_lon':'27','beacon_enabled':True},self.cfg);self.assertEqual(c['history_days'],7)
        self.assertRaises(ValueError,web.validate_config,{'history_days':8},self.cfg);self.assertRaises(ValueError,web.validate_config,{'beacon_enabled':True},self.cfg)
    def test_backup(self):
        bot.record_history(self.cfg,'TG → APRS','a','b','test','OK',noop); raw=web.export_zip()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:self.assertIn('communications.json',z.namelist())
        bot.clear_history();web.import_zip(raw);self.assertEqual(bot.read_history()[0]['body'],'test')
    def test_qsl_image(self):
        _,_,path=bot.generate_qsl_card('TA2AAA','73','73!',self.cfg);self.assertTrue(path.exists())
    def test_filter(self): self.assertEqual(bot.aprs_message_filter(self.cfg),'g/TA1FM-2/TA2AAA-7/TA3BBB')
    def test_status(self): self.assertIn('BETA2',bot.system_status(self.cfg));self.assertIn('Konum beacon',bot.system_status(self.cfg))
    def test_registration(self):
        with patch.object(bot,'send_telegram_message',return_value=True) as tg:
            for text in ['/start','1','TA4CCC-7']:bot.handle_telegram_update(self.cfg,self.update(500,text),noop)
            self.assertIn('TA4CCC-7',bot.load_telegram_users());self.assertIn('denetlenebilir',tg.call_args_list[0].args[1])
    def test_web_state(self):
        s=web.state();self.assertEqual(s['config']['tg_bot_token'],'');self.assertIn('beacons',s)
    def test_worker_backoff(self):
        clock=[100.0]; delays=[]; logs=[]; pending=threading.Event()
        class FakeStop:
            def is_set(self): return pending.is_set()
            def wait(self,secs): clock[0]+=secs; return pending.is_set()
        calls=[]
        def poll(*a,**k):
            calls.append(clock[0])
            if len(calls)<=4: raise bot.TelegramPollError('HTTP 502')
            if len(calls)==5: raise bot.TelegramPollError('HTTP 429',75)
            pending.set(); return []
        with patch.object(bot.time,'monotonic',side_effect=lambda:clock[0]),patch.object(bot,'poll_telegram_updates',side_effect=poll),patch.object(bot,'drain_notices'),patch.object(bot,'notify_admin') as notice:
            bot.telegram_worker(None,FakeStop(),logs.append)
            self.assertEqual([round(b-a) for a,b in zip(calls,calls[1:])],[5,10,20,40,75]); self.assertTrue(any('TG RECOVERED' in l for l in logs)); self.assertLess(sum('HTTP 502' in l for l in logs),4);notice.assert_called_once()
    def test_manual_beacon(self):
        with patch.object(bot,'send_telegram_message',return_value=True) as tg:
            bot.handle_telegram_update(self.cfg,self.update(200,'/sendstatus'),noop);self.assertEqual(self.ais.packets,[])
            bot.handle_telegram_update(self.cfg,self.update(100,'/sendstatus'),noop);self.assertEqual(len(self.ais.packets),1);self.assertIn(':>',self.ais.packets[0])
    def test_history_http(self):
        import http.client
        os.environ['TA1FM_LOCAL_TEST']='1'; server=web.ThreadingHTTPServer(('127.0.0.1',0),web.Handler); worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        bot.record_history(self.cfg,'TG → APRS','TA2AAA','TA3BBB','=1+1','OK',noop)
        def call(method,path,data=None,csrf=None):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            headers={'Content-Type':'application/json'}
            if csrf: headers['X-TA1FM-CSRF']=csrf
            conn.request(method,path,json.dumps(data) if data is not None else None,headers);r=conn.getresponse();result=(r.status,r.read());conn.close();return result
        try:
            self.assertEqual(call('GET','/api/history')[0],200)
            self.assertEqual(call('POST','/api/history-clear',{'confirm':True})[0],403)
            code,raw=call('POST','/api/history-export',{},web.CSRF);self.assertEqual(code,200);self.assertIn("'=1+1",raw.decode('utf-8-sig'))
            self.assertEqual(call('POST','/api/history-clear',{},web.CSRF)[0],400)
            self.assertEqual(call('POST','/api/history-clear',{'confirm':True},web.CSRF)[0],200);self.assertEqual(bot.read_history(),[])
        finally: server.shutdown();server.server_close();os.environ.pop('TA1FM_LOCAL_TEST',None)
if __name__=='__main__': unittest.main(verbosity=2)
