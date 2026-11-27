"""Local Xiaohongshu distribution workbench. All runtime data stays beside this file."""
import os, sys, json, sqlite3, uuid, threading, queue, subprocess, time, re, mimetypes, secrets
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote, parse_qs
ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DATA = ROOT / 'data'
for p in (DATA / 'media', DATA / 'runs', REPO / 'runtime' / 'temp'):
    p.mkdir(parents=True, exist_ok=True)
os.environ.update(LOCALAPPDATA=str(REPO/'runtime'), TEMP=str(REPO/'runtime'/'temp'), TMP=str(REPO/'runtime'/'temp'), PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
sys.path.insert(0, str(REPO/'scripts'))
import account_manager as accounts
import writer
import batch
import allocation
import mcp_bridge as browser
import account_identity
import task_history
import daily_tasks
import sms_login
import plan_media
import hot_topics
import content_text
TOKEN = secrets.token_urlsafe(32)
PORT = int(os.environ.get('XHS_WORKBENCH_PORT','8766'))
RESERVED_PORTS = {}
try:
    papapai_cfg = Path('D:/AutoTaobao/趴趴立牌工作台/config.json')
    if papapai_cfg.is_file():
        reserved = int(json.loads(papapai_cfg.read_text(encoding='utf-8')).get('port', 0))
        if reserved:
            RESERVED_PORTS[reserved] = 'D:/AutoTaobao/趴趴立牌工作台'
except (OSError, ValueError, TypeError):
    pass
if PORT in RESERVED_PORTS:
    raise SystemExit(f'端口 {PORT} 已保留给明星立牌工作台 {RESERVED_PORTS[PORT]}。分发工作台请使用 8766。')
DB = DATA/'workbench.sqlite3' 
LOCK = threading.RLock()
JOBS = queue.Queue()

def now(): return datetime.now().astimezone().isoformat(timespec='seconds')

def live_verification_image(job):
    if job['kind'] != 'publish' or job['status'] != '执行中':
        return None
    image = browser.account_dir(job['account'])/'temp'/'xhs-publish-diagnostics'/'publish-verification-live.png'
    try:
        started = datetime.fromisoformat(job['updated']).timestamp()
        written = image.stat().st_mtime
    except (OSError, ValueError, TypeError):
        return None
    return image if started <= written and 0 <= time.time() - written <= 12 else None

@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=20)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()

def init():
    with connect() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, body TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT NOT NULL, account TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, message TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS sessions(account TEXT PRIMARY KEY, port INTEGER UNIQUE NOT NULL, status TEXT NOT NULL DEFAULT '未检查', checked TEXT);
        CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY, name TEXT NOT NULL, ext TEXT NOT NULL, size INTEGER NOT NULL);''')
        task_history.init(db)
        daily_tasks.init(db,DATA/"runs")
        hot_topics.init_db(db)
        if 'browser_mode' not in {r[1] for r in db.execute('PRAGMA table_info(sessions)')}:
            db.execute("ALTER TABLE sessions ADD COLUMN browser_mode TEXT NOT NULL DEFAULT 'legacy'")
        used={r[0] for r in db.execute('SELECT port FROM sessions')}
        for old in db.execute("SELECT account FROM sessions WHERE browser_mode!='dedicated'").fetchall():
            port=9410
            while port in used:port+=1
            used.add(port)
            db.execute("UPDATE sessions SET port=?,status='待登录',checked=NULL,browser_mode='dedicated' WHERE account=?",(port,old['account']))
        db.execute("UPDATE jobs SET status='待核实', message='工作台上次退出时任务尚未结束，请核实平台结果后再操作。', updated=? WHERE status='执行中'", (now(),))
        pending = db.execute("SELECT id FROM jobs WHERE status='排队中' ORDER BY created,rowid").fetchall()
    for row in pending: JOBS.put(row['id'])

def session(name):
    with LOCK, connect() as db:
        row = db.execute('SELECT * FROM sessions WHERE account=?',(name,)).fetchone()
        if row: return dict(row)
        used = {r[0] for r in db.execute('SELECT port FROM sessions')}
        port = 9410
        while port in used: port += 1
        db.execute("INSERT INTO sessions(account,port,browser_mode) VALUES(?,?,'dedicated')",(name,port))
        return dict(account=name, port=port, status='未检查', checked=None)

def all_accounts():
    with LOCK:
        return [{**a, **session(a['name']), 'browser_identity':(accounts.get_account_info(a['name']) or {}).get('browser_identity'), 'browser_ready':bool((accounts.get_account_info(a['name']) or {}).get('mcp_user_id')), 'mcp_user_id':(accounts.get_account_info(a['name']) or {}).get('mcp_user_id'), 'browser_mode':'mcp'} for a in accounts.list_accounts()]

HOT_TOPIC_SEEDS=['手机壳','工位布置','明星周边']
def hot_topic_accounts():
    return [{'name':a['name'],'alias':a.get('alias') or a['name'],'identity':a.get('browser_identity') or '', 'ready':bool(a.get('browser_ready'))} for a in all_accounts()]

def hot_topic_source(account):
    record=next((a for a in all_accounts() if a['name']==account),None)
    if not record or not record.get('mcp_user_id'):
        raise ValueError('请选择已完成身份确认的账号')
    with connect() as db:
        if db.execute("SELECT 1 FROM jobs WHERE account=? AND status IN ('排队中','执行中')",(account,)).fetchone():
            raise ValueError('该账号正在执行发布任务，请结束后再扫描热点')
    _,config=browser.ensure(account,record['port'])
    def search(_account,seed,filters):
        return browser.http(config,'POST','/api/v1/feeds/search',{'keyword':seed,'filters':filters},timeout=90)
    def detail(_account,item):
        value=browser.http(config,'POST','/api/v1/feeds/detail',{'feed_id':item['id'],'xsec_token':item['xsec_token'],'load_all_comments':False},timeout=90)
        return hot_topics.detail_text(value)
    return search,detail

def scan_hot_topics(body):
    account=body.get('account')
    if not isinstance(account,str) or not account:raise ValueError('请选择只读搜索账号')
    search,detail=hot_topic_source(account)
    with connect() as db:
        return hot_topics.scan(account,body.get('seeds',[]),search,detail,db=db,detail_limit=int(body.get('detail_limit',3)))

def hot_topic_history(query):
    account=(query.get('account') or [''])[0]
    topic=(query.get('topic') or [''])[0]
    limit=max(1,min(200,int((query.get('limit') or ['50'])[0])))
    if not account:raise ValueError('请选择账号')
    with connect() as db:
        rows=db.execute('''SELECT s.scanned_at,p.topic,p.evidence_count,p.heat,p.likes,p.comments,p.collects,p.shares
            FROM topic_snapshots p JOIN topic_scans s ON s.scan_id=p.scan_id
            WHERE p.account=? AND (?='' OR p.topic=?)
            ORDER BY s.scanned_at DESC LIMIT ?''',(account,topic,topic,limit)).fetchall()
        return {'account':account,'topic':topic,'rows':[dict(r) for r in rows]}

def media_record(mid):
    with connect() as db: row=db.execute('SELECT * FROM media WHERE id=?',(mid,)).fetchone()
    if not row: raise ValueError('素材不存在')
    return dict(row)

def media_path(mid):
    r=media_record(mid)
    return DATA/'media'/(r['id']+r['ext'])

def validate_draft(body, ready=False):
    if not isinstance(body,dict): raise ValueError('草稿格式错误')
    result={k:body.get(k,default) for k,default in [('title',''),('content',''),('type','image'),('media',[]),('accounts',[])]}
    if not isinstance(result['title'],str) or not isinstance(result['content'],str): raise ValueError('文案格式错误')
    result['content']=content_text.normalize(result['content'])
    if len(result['content'])>20000 or len(result['title'])>200: raise ValueError('文案过长')
    if result['type'] not in ('image','video'): raise ValueError('内容类型错误')
    if not isinstance(result['media'],list) or len(result['media'])>18: raise ValueError('最多18张图片')
    if not isinstance(result['accounts'],list): raise ValueError('账号列表错误')
    result['accounts']=list(dict.fromkeys(result['accounts']))
    known={a['name'] for a in accounts.list_accounts()}
    if any(a not in known for a in result['accounts']): raise ValueError('目标账号不存在')
    for mid in result['media']:
        r=media_record(mid)
        if not media_path(mid).is_file(): raise ValueError('素材文件丢失')
        is_video=r['ext'] in ('.mp4','.mov','.webm')
        if is_video != (result['type']=='video'): raise ValueError('图片与视频不可混用')
    if result['type']=='video' and len(result['media'])>1: raise ValueError('每篇笔记只能选择一个视频')
    if ready:
        if not result['title'].strip() or not result['content'].strip(): raise ValueError('请填写标题和正文')
        if sum(1 if ord(c)<128 else 2 for c in result['title'])>38: raise ValueError('标题超出限制（中文最多19字）')
        if not result['media'] or not result['accounts']: raise ValueError('请选择素材和目标账号')
    return result

def enqueue(kind, name, payload):
    jid=uuid.uuid4().hex
    with connect() as db:
        db.execute('INSERT INTO jobs(id,kind,account,status,payload,created,updated) VALUES(?,?,?,?,?,?,?)',(jid,kind,name,'排队中',json.dumps(payload,ensure_ascii=False),now(),now()))
    JOBS.put(jid)
    return jid

def retry_failed_job(source_id, confirmed_not_published=False):
    with LOCK,connect() as db:
        db.execute('BEGIN IMMEDIATE')
        source=db.execute('SELECT * FROM jobs WHERE id=?',(source_id,)).fetchone()
        if not source or source['kind']!='publish' or not (source['status']=='失败' or (source['status']=='待核实' and confirmed_not_published is True)):
            raise ValueError('只允许重发明确未提交的失败任务，待核实任务请先核对平台')
        for row in db.execute("SELECT id,payload FROM jobs WHERE kind='publish'"):
            if json.loads(row['payload']).get('_retry_of')==source_id:
                return {'id':row['id'],'existing':True}
        payload=json.loads(source['payload'])
        payload['accounts']=[source['account']]
        validate_draft(payload,True)
        payload.pop('_due',None)
        payload['_retry_of']=source_id
        if source['status']=='待核实':payload['_user_confirmed_not_published']=True
        jid=uuid.uuid4().hex
        db.execute('INSERT INTO jobs(id,kind,account,status,payload,created,updated,message) VALUES(?,?,?,?,?,?,?,?)',
                   (jid,'publish',source['account'],'排队中',json.dumps(payload,ensure_ascii=False),now(),now(),'仅重发本篇，沿用原文案和素材'))
    JOBS.put(jid)
    return {'id':jid,'existing':False}


def update_job(jid,status,message):
    stamp=now()
    with connect() as db:
        db.execute('UPDATE jobs SET status=?,message=?,updated=? WHERE id=?',(status,message,stamp,jid))
        if status=='已提交':daily_tasks.record(db,jid,stamp,message)

def worker():
    while True:
        jid=JOBS.get()
        try:
            with connect() as db: row=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
            if not row or row['status']!='排队中': continue
            scheduled=json.loads(row['payload']).get('_due')
            if scheduled and (datetime.now().astimezone()-datetime.fromisoformat(scheduled)).total_seconds()>900:
                update_job(jid,'待核实','排队延迟超过15分钟，未自动补发')
                continue
            with connect() as db:
                claimed=db.execute("UPDATE jobs SET status='执行中',message='正在操作专用浏览器',updated=? WHERE id=? AND status IN ('排队中','已排期')",(now(),jid))
                if claimed.rowcount!=1: continue
            payload=json.loads(row['payload']); kind=row['kind']; name=row['account']; port=session(name)['port']
            run=DATA/'runs'/jid; run.mkdir(exist_ok=True)
            if kind not in ('publish','preview'):
                raise ValueError('旧登录队列入口已停用，请在账号管理点击登录账号或检查登录')
            body=validate_draft(payload,True)
            if kind in ('publish','preview'):
                binding=accounts.get_account_info(name) or {}
                if not binding.get('mcp_user_id'):raise ValueError('请先在账号管理登录并确认真实小红书账号')
                content,tags=content_text.split_trailing_tags(body['content'])
                jobfile=run/'browser-input.json'
                jobfile.write_text(json.dumps({'account':name,'port':port,'identity':binding.get('browser_identity',''),'user_id':binding['mcp_user_id'],'type':body['type'],'title':body['title'],'content':content,'tags':tags,'files':[str(media_path(m)) for m in body['media']],'preview':kind=='preview'},ensure_ascii=False),encoding='utf-8')
                cmd=[sys.executable,'-u',str(ROOT/'mcp_bridge.py'),str(jobfile)]
            elif kind in ('login','check'):
                raise ValueError('请在账号管理使用新的专用浏览器登录入口')
            log=run/'output.log'
            with browser.account_lock(name), log.open('w',encoding='utf-8') as out:
                proc=subprocess.Popen(cmd,cwd=REPO,env=os.environ.copy(),stdout=out,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                try: code=proc.wait(timeout=1200 if kind in ('publish','preview') else 180)
                except subprocess.TimeoutExpired:
                    proc.kill(); proc.wait()
                    update_job(jid,'待核实','执行超时，未自动重试。请先核实平台结果。')
                    continue
            output=log.read_text(encoding='utf-8',errors='replace')
            if kind=='login':
                ok=code==0 and 'LOGIN_READY' in output
                message='登录页面已打开，扫码完成后将自动更新状态' if ok else '未能打开登录页面，查看详情'
                status='完成' if ok else '失败'
                state='等待扫码' if ok else '检查失败'
            elif kind=='check':
                ok=code==0
                absent='NOT_LOGGED_IN' in output or 'not logged in' in output.lower() or '未登录' in output
                state='已登录' if ok else ('未登录' if absent else '检查失败')
                status='完成' if ok else '失败'; message='登录有效' if ok else ('请重新扫码登录' if absent else '登录检查未完成，查看详情')
            elif kind=='preview':
                ok=code==0 and 'FILL_STATUS: READY_TO_PUBLISH' in output
                status='待人工确认' if ok else '失败'; message='已填入浏览器，尚未发布' if ok else '预览未完成，查看详情'
            else:
                ok=code==0 and 'PUBLISH_STATUS: PUBLISHED' in output
                attempted=('SUBMISSION_ATTEMPTED' in output or 'Publish button clicked.' in output) and 'PRE_SUBMIT_FAILED:' not in output
                status='已提交' if ok else ('待核实' if attempted else '失败')
                detail=next((line.strip() for line in reversed(output.splitlines()) if line.strip()),'执行未完成')
                if ok:
                    message='平台已返回发布成功，请以审核结果为准'
                elif attempted and ('扫码验证' in output or '平台要求扫码验证' in output):
                    message='平台要求扫码验证身份；本次发布尚未确认，请打开任务截图扫码核验，不会自动重发。'
                elif attempted:
                    message='已尝试提交但未取得成功回执，请核实平台后再操作'
                else:
                    message='未提交发布：'+detail[:350]
                match=re.search(r'Note published at: (https?://\S+)',output)
                if match: message+=' '+match.group(1)
            if kind in ('login','check'):
                with connect() as db: db.execute('UPDATE sessions SET status=?,checked=? WHERE account=?',(state,now(),name))
            update_job(jid,status,message)
        except Exception as exc: update_job(jid,'失败',str(exc))
        finally: JOBS.task_done()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def respond(self,value,status=200):
        content=json.dumps(value,ensure_ascii=False).encode()
        self.send_bytes(content,'application/json; charset=utf-8',status)
    def send_bytes(self,content,mime,status=200):
        self.send_response(status)
        self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; frame-ancestors 'none'")
        self.end_headers(); self.wfile.write(content)
    def valid_host(self): return self.headers.get('Host') in (f'127.0.0.1:{PORT}',f'localhost:{PORT}')
    def do_GET(self):
        if not self.valid_host(): return self.respond({'error':'访问地址无效'},403)
        path=urlparse(self.path).path
        try:
            if path=='/':
                content=(ROOT/'static'/'index.html').read_text(encoding='utf-8').replace('__TOKEN__',TOKEN)
                content=content.replace('</head>','<link rel="stylesheet" href="/static/topic-editor.css"><link rel="stylesheet" href="/static/publish-verification.css"><link rel="stylesheet" href="/static/hot-topics.css"></head>')
                content=content.replace('<h2>② 账号与创作说明</h2>','<h2>② 账号与创作说明</h2><button class="btn quiet hot-topic-button" id="hotTopicsOpen"><i>⌁</i>热门话题</button>')
                content=content.replace('</body>','<script src="/static/topic-editor.js"></script><script src="/static/publish-verification.js"></script><script src="/static/hot-topics.js"></script></body>')
                return self.send_bytes(content.encode(),'text/html; charset=utf-8')
            if path in ('/static/style.css','/static/app.js','/static/accounts.js','/static/batch.js','/static/exclusive.js','/static/progress.js','/static/batch-ux.css','/static/task-history.js','/static/task-history.css','/static/sms-login.js','/static/sms-login.css','/static/plan-restore.js','/static/media-order.js','/static/media-order.css','/static/daily-tasks.js','/static/daily-tasks.css','/static/hot-topics.js','/static/hot-topics.css','/static/topic-editor.js','/static/topic-editor.css','/static/publish-verification.js','/static/publish-verification.css'):
                asset=ROOT/'static'/path.rsplit('/',1)[-1]
                mime='text/css; charset=utf-8' if path.endswith('.css') else 'text/javascript; charset=utf-8'
                return self.send_bytes(asset.read_bytes(),mime)
            if path.startswith('/api/plan/'):
                return self.respond(batch.read(path.rsplit('/',1)[-1]))
            if path=='/api/writer-config': return self.respond(writer.public_config())
            if path=='/api/hot-topics/config':return self.respond({'accounts':hot_topic_accounts(),'seeds':HOT_TOPIC_SEEDS,'read_only':True})
            if path=='/api/hot-topics/history':return self.respond(hot_topic_history(parse_qs(urlparse(self.path).query)))
            if path.startswith('/api/ego-'):raise ValueError('旧版账号接口已停用，请刷新工作台')
            if path=='/api/daily':
                with connect() as db:return self.respond(daily_tasks.summary(db,all_accounts()))
            if path=='/api/state':
                with connect() as db:
                    drafts=[{'id':r['id'],**json.loads(r['body']),'updated':r['updated']} for r in db.execute('SELECT * FROM drafts ORDER BY updated DESC')]
                    history_rows,history_info=task_history.state_rows(db)
                    jobs=[{'trashed_at':r['trashed_at'],**{k:r[k] for k in ('id','kind','account','status','created','updated','message')},'title':json.loads(r['payload']).get('title',''),'retry_of':json.loads(r['payload']).get('_retry_of'),'due':json.loads(r['payload']).get('_due'),'plan_id':json.loads(r['payload']).get('_plan')} for r in history_rows]
                    media=[dict(r) for r in db.execute('SELECT * FROM media ORDER BY rowid DESC')]
                for job in jobs:
                    job['verification_image']=''
                    if live_verification_image(job):
                        job['verification_image']=f'/api/verification/{job["id"]}'
                    if job['status']=='执行中':
                        log=DATA/'runs'/job['id']/'output.log'
                        if log.exists():
                            stages=[line.split('WORKBENCH_STAGE:',1)[1].strip() for line in log.read_text(encoding='utf-8',errors='replace').splitlines() if line.startswith('WORKBENCH_STAGE:')]
                            if stages:job['message']=stages[-1]
                account_rows=all_accounts()
                with connect() as db:daily=daily_tasks.summary(db,account_rows)
                return self.respond(dict(accounts=account_rows,drafts=drafts,jobs=jobs,media=media,task_history=history_info,daily=daily))
            if path.startswith('/api/jobs/'):
                jid=path.rsplit('/',1)[-1]
                if not re.fullmatch('[0-9a-f]{32}',jid): raise ValueError('任务不存在')
                log=DATA/'runs'/jid/'output.log'
                return self.respond({'log':log.read_text(encoding='utf-8',errors='replace')[-24000:] if log.exists() else '任务尚未开始'})
            if path.startswith('/api/verification/'):
                jid=path.rsplit('/',1)[-1]
                if not re.fullmatch('[0-9a-f]{32}',jid):raise ValueError('任务不存在')
                with connect() as db:
                    row=db.execute("SELECT account,kind,status,updated FROM jobs WHERE id=? AND id NOT IN (SELECT job_id FROM job_trash)",(jid,)).fetchone()
                image=live_verification_image(row) if row else None
                if image is None:raise ValueError('当前没有可扫描的实时验证码')
                return self.send_bytes(image.read_bytes(),'image/png')
            if path.startswith('/media/'):
                mid=path.rsplit('/',1)[-1]; record=media_record(mid); file=media_path(mid)
                return self.send_bytes(file.read_bytes(),mimetypes.guess_type('a'+record['ext'])[0] or 'application/octet-stream')
            return self.respond({'error':'页面不存在'},404)
        except (ValueError,FileNotFoundError) as exc: self.respond({'error':str(exc)},400)
    def do_POST(self):
        if not self.valid_host() or self.headers.get('X-Workbench-Token')!=TOKEN: return self.respond({'error':'请刷新工作台后重试'},403)
        try:
            path=urlparse(self.path).path
            size=int(self.headers.get('Content-Length','0'))
            if size<1 or size>100*1024*1024: raise ValueError('文件需小于100MB')
            if path=='/api/upload':
                name=Path(unquote(self.headers.get('X-File-Name',''))).name
                ext=Path(name).suffix.lower()
                if ext not in ('.png','.jpg','.jpeg','.webp','.mp4','.mov','.webm'): raise ValueError('支持PNG、JPG、WebP及MP4、MOV、WebM')
                mid=uuid.uuid4().hex
                target=DATA/'media'/(mid+ext)
                target.write_bytes(self.rfile.read(size))
                if target.stat().st_size!=size: target.unlink(); raise ValueError('上传中断，请重试')
                with connect() as db: db.execute('INSERT INTO media VALUES(?,?,?,?)',(mid,name,ext,size))
                return self.respond(media_record(mid))
            if size>1024*1024: raise ValueError('请求过大')
            body=json.loads(self.rfile.read(size))
            if path=='/api/hot-topics/scan':
                result=scan_hot_topics(body)
                if not result.get('notes'):
                    return self.respond({**result,'error':'；'.join(result.get('warnings') or []) or '热点扫描失败'},502)
                return self.respond(result)
            if path.startswith('/api/plan/'):
                return self.respond(batch.read(path.rsplit('/',1)[-1]))
            if path=='/api/task-history/preview':
                with connect() as db: result=task_history.cleanup_preview(db)
                return self.respond(result)
            if path in ('/api/task-history/trash','/api/task-history/restore'):
                with LOCK,connect() as db:
                    result=task_history.move(db,body.get('ids'),now(),body.get('confirmed_uncertain')) if path.endswith('/trash') else task_history.restore(db,body.get('ids'))
                return self.respond(result)
            if path=='/api/writer-config': return self.respond(writer.save_config(body))
            if path=='/api/choose-folder':
                selected=subprocess.run([sys.executable,str(ROOT/'choose_folder.py')],capture_output=True,text=True,encoding='utf-8',timeout=180)
                if selected.returncode: raise ValueError('目录选择窗口未能打开，请直接粘贴目录路径')
                return self.respond(json.loads(selected.stdout))
            if path=='/api/plan-catalog':return self.respond(batch.catalog(body['folder'],sys.modules[__name__]))
            if path.startswith('/api/sms-login/'):
                action=path.rsplit('/',1)[-1]
                if action not in ('profile','send','submit','status','open','cancel'):raise ValueError('登录操作不存在')
                name=body.get('account')
                if not isinstance(name,str) or name not in {a['name'] for a in accounts.list_accounts()}:raise ValueError('账号不存在')
                with browser.account_lock(name):
                    if action=='cancel':return self.respond(sms_login.manager.cancel(name,body.get('session_id')))
                    if action!='profile':
                        with connect() as db:
                            if db.execute("SELECT 1 FROM jobs WHERE account=? AND status IN ('排队中','执行中')",(name,)).fetchone():raise ValueError('该账号有发布任务，请结束后再操作登录')
                    with LOCK:
                        data=accounts._load_accounts()
                        record=data['accounts'][name]
                        if action=='profile':return self.respond({**sms_login.phone_info(record,name),'retry_after':sms_login.manager.retry_after(name)})
                        if action=='send':
                            if body.get('agree') is not True:raise ValueError('请先阅读并同意用户协议与隐私政策')
                            request_id=body.get('request_id')
                            if not isinstance(request_id,str) or not 8<=len(request_id)<=100:raise ValueError('发送请求标识无效，请重新打开登录窗口')
                            phone=sms_login.bind_phone(dict(record),name,body.get('phone',''))
                    if action=='send':return self.respond(sms_login.manager.send(name,phone,body.get('agree'),body.get('request_id')))
                    sid=body.get('session_id')
                    if action=='open':return self.respond(sms_login.manager.show(name,sid))
                    if action=='submit':return self.respond(sms_login.manager.submit(name,sid,body.get('code')))
                    result=sms_login.manager.status(name,sid)
                    if result.get('logged_in'):
                        with LOCK:
                            data=accounts._load_accounts()
                            result=account_identity.check(data['accounts'],name,result,confirm=True)
                            if not sms_login.bound_phone(data['accounts'][name],name):
                                sms_login.bind_phone(data['accounts'][name],name,sms_login.manager.get_phone(name,sid))
                            sms_login.manager.commit(name,sid,result['user_id'])
                            accounts._save_accounts(data)
                        with connect() as db:
                            session(name)
                            db.execute('UPDATE sessions SET status=?,checked=? WHERE account=?',('已登录',now(),name))
                        sms_login.manager.cancel(name,sid)
                    return self.respond(result)
            if path=='/api/creator-check':
                name=body.get('account')
                info=accounts.get_account_info(name) or {}
                if not info.get('mcp_user_id'):raise ValueError('请先连接小红书账号')
                with browser.account_lock(name):
                    with connect() as db:
                        if db.execute("SELECT 1 FROM jobs WHERE account=? AND status IN ('排队中','执行中')",(name,)).fetchone():raise ValueError('账号正在执行任务，请稍后检查')
                    return self.respond(browser.creator_status(name,session(name)['port']))
            if path in ('/api/browser-open','/api/browser-status','/api/browser-confirm','/api/browser-reset'):
                name=body.get('account')
                if name not in {a['name'] for a in accounts.list_accounts()}:raise ValueError('账号不存在')
                with browser.account_lock(name):
                    with connect() as db:
                        if db.execute("SELECT 1 FROM jobs WHERE account=? AND status IN ('排队中','执行中')",(name,)).fetchone():raise ValueError('此账号正在执行任务，请等待结束后操作登录')
                    if path.endswith('-reset'):
                        if body.get('confirmed') is not True:raise ValueError('请确认重新扫码')
                        return self.respond(browser.reset(name,session(name)['port']))
                    if path.endswith('-open') and body.get('refresh') is True:
                        (browser.account_dir(name)/'qr-session.json').unlink(missing_ok=True)
                    result=browser.confirm_identity(name,session(name)['port'],body.get('user_id')) if path.endswith('-confirm') else browser.inspect(name,session(name)['port'],open_only=path.endswith('-open'))
                    if path.endswith('-open'):return self.respond(result)
                    with LOCK:
                        data=accounts._load_accounts()
                        if path.endswith('-confirm'):
                            if not body.get('user_id') or body['user_id']!=result.get('user_id'):raise ValueError('扫码账号已变化，请重新核对用户ID')
                        result=account_identity.check(data['accounts'],name,result,confirm=path.endswith('-confirm'))
                        automatic=path.endswith('-status') and body.get('auto_connect') is True and result.get('needs_confirmation')
                        if automatic:result=account_identity.check(data['accounts'],name,result,confirm=True)
                        if path.endswith('-confirm') or automatic:accounts._save_accounts(data)
                    with connect() as db:db.execute('UPDATE sessions SET status=?,checked=? WHERE account=?',(result['status'],now(),name))
                    return self.respond(result)
            if path.startswith('/api/ego-'):raise ValueError('旧版账号接口已停用，请刷新工作台')
            if path=='/api/daily/goal':
                with connect() as db:daily_tasks.set_target(db,body.get('goal'))
                with connect() as db:return self.respond(daily_tasks.summary(db,all_accounts()))
            if path=='/api/daily-allocation':return self.respond(daily_tasks.allocate(body,sys.modules[__name__]))
            if path=='/api/plan-media':return self.respond(plan_media.update(body,sys.modules[__name__]))
            if path=='/api/plan-media/review':return self.respond(plan_media.reviewed(body,sys.modules[__name__]))
            if path=='/api/plan-edit':
                with batch.LOCK:
                    plan=batch.read(body['id'])
                    if plan['status'] not in ('待确认','部分账号待确认'):raise ValueError('只能编辑尚未确认的计划')
                    if plan.get('media_revision',0) and body.get('expected_media_revision')!=plan['media_revision']:raise ValueError('图片顺序已变化，请刷新后再保存文案')
                    i=int(body['index']);note=plan['notes'][i]
                    if plan.get('jobs') and plan['jobs'][i]:raise ValueError('此篇已创建任务，不可修改，其他账号仍可编辑')
                    draft=validate_draft(body['draft'],True)
                    if len(draft['accounts'])!=1:raise ValueError('每篇只能选择一个账号')
                    if plan.get('mode')!='immediate' and draft['accounts'][0]!=note['account']:raise ValueError('定时计划变更账号请重新整理排期')
                    note.update(draft=draft,account=draft['accounts'][0]);batch.save(plan)
                return self.respond(plan)
            if path=='/api/reuse-info':
                result=batch.usage_info(body['media'],sys.modules[__name__])
                return self.respond({mid:[{k:v for k,v in job.items() if not k.startswith('_')} for job in tasks] for mid,tasks in result.items()})
            if path=='/api/retry-failed':return self.respond(retry_failed_job(body.get('id'),body.get('confirmed_not_published') is True))
            if path=='/api/plan-clone':
                original=batch.read(body['id'])
                if not original.get('notes'):raise ValueError('没有可复用的笔记内容')
                plan=json.loads(json.dumps(original));plan.update(id=uuid.uuid4().hex,status='待确认',mode='immediate',created=now(),copied_from=original['id'],calls=0,error='')
                if body.get('job_id'):
                    with connect() as db:source_job=db.execute('SELECT kind,status FROM jobs WHERE id=?',(body['job_id'],)).fetchone()
                    if not source_job or source_job['kind']!='publish' or source_job['status']!='失败':raise ValueError('仅能恢复明确未提交的失败任务；结果待核实请先核对平台')
                    if body['job_id'] not in original.get('jobs',[]):raise ValueError('任务不属于此计划')
                    index=original['jobs'].index(body['job_id'])
                    plan['notes']=[plan['notes'][index]]
                    plan['groups']=[plan['groups'][index]]
                    plan['accounts']=[plan['notes'][0]['account']]
                    plan['recovered_job']=body['job_id']
                    plan.pop('allocation',None)
                    plan['warnings']=['仅恢复失败的这一篇；其他账号的成功或待核实任务没有复制。本次仅恢复草稿，确认前不会发布。']
                plan.pop('jobs',None)
                for note in plan['notes']:validate_draft(note['draft'],True)
                batch.save(plan)
                return self.respond(plan)
            if path=='/api/plan-review':return self.respond(batch.review_plan(body['id'],sys.modules[__name__]))
            if path=='/api/plan-allocation':return self.respond(allocation.allocate(body,sys.modules[__name__]))
            if path=='/api/plan-create': return self.respond(batch.create(body,sys.modules[__name__]))
            if path=='/api/plan-generate': return self.respond(batch.generate(body['id'],sys.modules[__name__]))
            if path=='/api/plan-confirm':
                if body.get('confirmed') is not True: raise ValueError('请确认排期和全部内容')
                return self.respond(batch.confirm(body['id'],sys.modules[__name__],body))
            if path=='/api/write-note': return self.respond(writer.generate(body, image_paths=[media_path(mid) for mid in body.get('media',[])[:6]]))
            if path=='/api/accounts':
                name=body.get('name','').strip(); alias=body.get('alias','').strip()
                if not re.fullmatch('[a-zA-Z0-9_-]{1,40}',name): raise ValueError('账号标识限1–40位英文、数字、下划线或短横线')
                if len(alias)>80: raise ValueError('显示名称过长')
                with LOCK:
                    if not accounts.add_account(name,alias or name): raise ValueError('账号标识已存在')
                session(name)
                return self.respond({'ok':True})
            if path=='/api/remove-account':
                name=body.get('account')
                if body.get('confirmed') is not True: raise ValueError('请先确认删除账号')
                with LOCK,connect() as db:
                    if db.execute("SELECT 1 FROM jobs WHERE account=? AND status IN ('排队中','执行中','已排期')",(name,)).fetchone(): raise ValueError('该账号仍有待执行任务，请完成或取消后再删除')
                    if not accounts.remove_account(name,delete_profile=False): raise ValueError('账号不存在，或它是最后一个默认账号，无法删除')
                    for row in db.execute('SELECT id,body FROM drafts').fetchall():
                        draft=json.loads(row['body'])
                        if name in draft.get('accounts',[]):
                            draft['accounts']=[a for a in draft['accounts'] if a!=name]
                            db.execute('UPDATE drafts SET body=? WHERE id=?',(json.dumps(draft,ensure_ascii=False),row['id']))
                    db.execute("UPDATE sessions SET status='已移除' WHERE account=?",(name,))
                return self.respond({'ok':True})
            if path=='/api/account-action':raise ValueError('旧登录队列入口已停用，请刷新工作台使用登录账号或检查登录')
            if path=='/api/drafts':
                draft=validate_draft(body); did=body.get('id') or uuid.uuid4().hex
                if not re.fullmatch('[0-9a-f]{32}',did): raise ValueError('草稿标识错误')
                with connect() as db: db.execute('INSERT INTO drafts VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body,updated=excluded.updated',(did,json.dumps(draft,ensure_ascii=False),now()))
                return self.respond({'id':did})
            if path=='/api/dispatch':
                kind=body.get('kind'); draft=validate_draft(body.get('draft'),True)
                if kind not in ('preview','publish'): raise ValueError('操作类型错误')
                if kind=='publish' and body.get('confirmed') is not True: raise ValueError('请先确认发布内容和目标账号')
                if kind=='preview' and len(draft['accounts'])!=1: raise ValueError('预览请只选一个账号')
                with LOCK,connect() as db:
                    for name in draft['accounts']:
                        if kind=='publish':
                            uncertain=db.execute("SELECT j.id FROM jobs j LEFT JOIN job_trash t ON t.job_id=j.id WHERE j.account=? AND j.kind='publish' AND j.status='待核实' AND t.job_id IS NULL ORDER BY j.updated DESC LIMIT 1",(name,)).fetchone()
                            if uncertain:
                                info=accounts.get_account_info(name) or {}
                                label=info.get('browser_identity') or info.get('alias') or name
                                raise ValueError(label+'有待核实的发布记录，请先在发布记录确认平台结果，再创建新发布')
                        for row in db.execute("SELECT payload FROM jobs WHERE account=? AND kind=? AND status IN ('排队中','执行中','已排期')",(name,kind)):
                            if json.loads(row['payload'])==draft: raise ValueError('相同内容已在队列中，请勿重复提交')
                    ids=[enqueue(kind,name,draft) for name in draft['accounts']]
                return self.respond({'ids':ids})
            if path=='/api/cancel':
                with connect() as db:
                    c=db.execute("UPDATE jobs SET status='已取消',updated=? WHERE id=? AND status IN ('排队中','已排期')",(now(),body.get('id')))
                    if c.rowcount!=1: raise ValueError('只能取消尚未开始的任务')
                return self.respond({'ok':True})
            self.respond({'error':'操作不存在'},404)
        except (ValueError,KeyError,TypeError) as exc: self.respond({'error':str(exc)},400)
        except Exception as exc: self.respond({'error':'操作失败：'+str(exc)},500)

if __name__=='__main__':
    init()
    batch.recover()
    server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    threading.Thread(target=worker,daemon=True).start()
    # Login checks are explicit; never navigate an account editor in the background.
    threading.Thread(target=batch.scheduler,args=(sys.modules[__name__],),daemon=True).start()
    print(f'小红书分发工作台 http://127.0.0.1:{PORT}',flush=True)
    server.serve_forever()
