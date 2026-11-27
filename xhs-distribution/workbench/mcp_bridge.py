"""Per-account xiaohongshu-mcp services with isolated sessions and stable user IDs."""
import hashlib,json,os,secrets,subprocess,sys,time,threading
from pathlib import Path
import requests
import dedicated_browser as legacy
ROOT=Path(__file__).resolve().parent
INSTALL=ROOT.parent/'engine'
EXE_V4=INSTALL/'xiaohongshu-mcp-autotaobao4.exe'
EXE_V3=INSTALL/'xiaohongshu-mcp-autotaobao2.exe'
EXE_V5=INSTALL/'xiaohongshu-mcp-autotaobao5.exe'
EXE=EXE_V5 if EXE_V5.exists() else (EXE_V4 if EXE_V4.exists() else EXE_V3)
EXPECTED_VERSION=('v2.7.4-autotaobao.5' if EXE==EXE_V5 else ('v2.7.4-autotaobao.4' if EXE==EXE_V4 else 'v2.7.4-autotaobao.3'))
CACHE=Path('D:/AutoTaobao/tools/xiaohongshu-mcp/cache')
account_lock=legacy.account_lock


def account_dir(name):
    return ROOT/'data'/'mcp-accounts'/hashlib.sha256(name.encode()).hexdigest()[:24]


def settings(name,port):
    d=account_dir(name);d.mkdir(parents=True,exist_ok=True)
    p=d/'service.json'
    with account_lock(name):
        if not p.exists():
            p.write_text(json.dumps({'port':20000+port,'token':secrets.token_urlsafe(40)}),encoding='utf-8')
        value=json.loads(p.read_text(encoding='utf-8'))
    return d,value


def http(settings,method,path,body=None,timeout=45):
    try:
        r=requests.request(method,'http://127.0.0.1:'+str(settings['port'])+path,headers={'Authorization':'Bearer '+settings['token']},json=body,timeout=timeout)
    except requests.RequestException as exc:
        raise ValueError('小红书执行服务连接中断或超时，请查看任务记录；发布请求不会自动重试') from None
    try:value=r.json()
    except ValueError:raise ValueError('小红书执行服务返回了无法识别的结果') from None
    if not r.ok or value.get('success') is not True:
        raise ValueError(str(value.get('details') or value.get('error') or '小红书执行服务未完成请求')[:700])
    return value.get('data',{})


def owned(config):
    try:
        r=requests.post('http://127.0.0.1:'+str(config['port'])+'/mcp',headers={'Authorization':'Bearer '+config['token'],'Content-Type':'application/json','Accept':'application/json, text/event-stream'},json={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}},timeout=2)
        return r.status_code==200 and bool(r.json().get('result',{}).get('tools'))
    except (requests.RequestException,ValueError):return False


def ensure(name,port):
    d,config=settings(name,port)
    with account_lock(name):
        if owned(config):
            health=requests.get('http://127.0.0.1:'+str(config['port'])+'/health',timeout=3).json()
            if health.get('data',{}).get('version')==EXPECTED_VERSION:return d,config
            if not EXE.exists():raise ValueError('MCP兼容修复版仍在构建，请稍候')
            result=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'mcp-stop-owned.ps1'),'-Port',str(config['port'])],capture_output=True,text=True,encoding='utf-8',errors='replace')
            if result.returncode:raise ValueError('MCP旧服务未能安全切换，未发布')
            time.sleep(.5)
        try:requests.get('http://127.0.0.1:'+str(config['port'])+'/health',timeout=1)
        except requests.ConnectionError:pass
        except requests.RequestException:raise ValueError('账号服务端口被占用，请重启工作台后重试') from None
        else:raise ValueError('账号服务归属核验失败，已停止，未复用其他账号服务')
        if not EXE.is_file():raise ValueError('小红书MCP尚未安装完整')
        tmp=d/'temp';tmp.mkdir(exist_ok=True)
        env=os.environ.copy();env.update(LOCALAPPDATA=str(CACHE),APPDATA=str(d/'appdata'),TEMP=str(tmp),TMP=str(tmp),COOKIES_PATH=str(d/'cookies.json'),AUTH_TOKEN=config['token'])
        with (d/'service.log').open('a',encoding='utf-8') as log:
            proc=subprocess.Popen([str(EXE),'-port','127.0.0.1:'+str(config['port']),'-headless=true'],cwd=d,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        for _ in range(40):
            if proc.poll() is not None:raise ValueError('小红书账号服务启动失败，请查看账号服务日志')
            if owned(config):return d,config
            time.sleep(.5)
        raise ValueError('小红书账号服务仍在准备，请稍后重试')


def cookie_exists(name):
    p=account_dir(name)/'cookies.json'
    if not p.exists():return False
    try:
        value=json.loads(p.read_text(encoding='utf-8'))
        return bool(value.get('cookies') if isinstance(value,dict) else value)
    except (ValueError,OSError):return False


def assist_login_dialog(directory,stop):
    """Some regional home pages need an explicit click on their public login link."""
    from websockets.sync.client import connect
    root=directory/'temp'/'rod'/'user-data'
    deadline=time.monotonic()+60
    while not stop.wait(.7) and time.monotonic()<deadline:
        try:
            files=sorted(root.glob('*/DevToolsActivePort'),key=lambda p:p.stat().st_mtime,reverse=True)
            if not files:continue
            port=int(files[0].read_text().splitlines()[0])
            pages=requests.get(f'http://127.0.0.1:{port}/json',timeout=1).json()
            page=next((p for p in pages if p.get('type')=='page' and p.get('url','').startswith('https://www.rednote.com/')),None)
            if not page:continue
            with connect(page['webSocketDebuggerUrl'],open_timeout=2) as ws:
                expression="""(() => {if(document.querySelector('.login-container .qrcode-img'))return true;const e=[...document.querySelectorAll('a#login-btn')].find(e=>e.getBoundingClientRect().width>0);if(e){e.click();return true}return false})()"""
                ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':expression,'returnByValue':True}}))
                while True:
                    msg=json.loads(ws.recv(timeout=2))
                    if msg.get('id')==1:
                        if msg.get('result',{}).get('result',{}).get('value'):return
                        break
        except Exception:continue


def live_login(name):
    """Read only this account's current QR browser; a guest ID is never an identity."""
    from websockets.sync.client import connect
    root=account_dir(name)/'temp'/'rod'/'user-data'
    guest=None
    for file in sorted(root.glob('*/DevToolsActivePort'),key=lambda p:p.stat().st_mtime,reverse=True)[:8]:
        try:
            port=int(file.read_text().splitlines()[0])
            pages=requests.get(f'http://127.0.0.1:{port}/json',timeout=1).json()
            for page in pages:
                if page.get('type')!='page' or not page.get('url','').startswith(('https://www.xiaohongshu.com/','https://www.rednote.com/')):continue
                with connect(page['webSocketDebuggerUrl'],open_timeout=2) as ws:
                    def call(mid,method,params):
                        ws.send(json.dumps({'id':mid,'method':method,'params':params}))
                        while True:
                            reply=json.loads(ws.recv(timeout=3))
                            if reply.get('id')==mid:return reply.get('result',{})
                    expression="""JSON.stringify((()=>{const u=window.__INITIAL_STATE__?.user;const i=u?.userInfo?.value??u?.userInfo;const verification_required=/请通过验证|扫码验证身份/.test(document.body.innerText);const q=[...document.querySelectorAll('.qrcode-img')].filter(e=>e.getBoundingClientRect().width>0).at(-1);const status=q?.parentElement?.querySelector('.status');return {verification_required,qr:q?.src||'',qr_expired:!!status&&status.getBoundingClientRect().height>0&&/过期|失效/.test(status.innerText),identity:i?.nickname||'',user_id:i?.userId||i?.user_id||'',logged_in:!!i&&i.guest!==true&&!!i.nickname&&!!(i.userId||i.user_id)}})())"""
                    actual=json.loads(call(1,'Runtime.evaluate',{'expression':expression,'returnByValue':True}).get('result',{}).get('value','{}'))
                    if actual.get('logged_in'):
                        time.sleep(1.0)
                        cookies=call(2,'Network.getAllCookies',{}).get('cookies',[])
                        target=account_dir(name)/'cookies.json'
                        old=json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
                        if not isinstance(old,dict):old={}
                        old.update(version=2,cookies=cookies,saved_at=time.strftime('%Y-%m-%dT%H:%M:%S'))
                        temp=target.with_suffix('.new');temp.write_text(json.dumps(old),encoding='utf-8');temp.replace(target)
                    if actual.get('logged_in'):return actual
                    guest=guest or actual
        except Exception:continue
    return guest


def qr_cache(name):
    p=account_dir(name)/'qr-session.json'
    try:return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None
    except (ValueError,OSError):return None


def cookie_fingerprint(name):
    path=account_dir(name)/'cookies.json'
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        cookies=value.get('cookies',[]) if isinstance(value,dict) else value
        authentication=[c for c in cookies if 'session' in c.get('name','').lower() or c.get('name','').lower() in ('a1','webid')]
        normalized=sorted((str(c.get('domain','')),str(c.get('path','/')),str(c.get('name','')),str(c.get('value',''))) for c in (authentication or cookies))
        return hashlib.sha256(json.dumps(normalized).encode()).hexdigest() if normalized else None
    except (OSError,ValueError):return None


def remember_identity(name,actual):
    fingerprint=cookie_fingerprint(name)
    if fingerprint and actual.get('logged_in') and actual.get('identity') and actual.get('user_id'):
        proof={'identity':actual['identity'],'user_id':actual['user_id'],'logged_in':True,'checked_at':time.time(),'fingerprint':fingerprint}
        (account_dir(name)/'identity-proof.json').write_text(json.dumps(proof),encoding='utf-8')
    return actual


def proven_identity(name,max_age=300):
    try:
        proof=json.loads((account_dir(name)/'identity-proof.json').read_text(encoding='utf-8'))
        if time.time()-proof['checked_at']<=max_age and proof['fingerprint']==cookie_fingerprint(name):
            return {k:proof[k] for k in ('identity','user_id','logged_in')}
    except (OSError,ValueError,KeyError):pass
    return None


def confirm_identity(name,port,user_id):
    proof=proven_identity(name)
    if proof and proof['user_id']==user_id:return proof
    return inspect(name,port)


def verify_saved_login(name):
    """Read the saved session on either supported web domain, without making a new login."""
    import re
    from websockets.sync.client import connect
    directory=account_dir(name)
    if not cookie_exists(name):return None
    binary=CACHE/'xiaohongshu-mcp'/'browser'/'148.0.7778.215'/'browser'/'chrome.exe'
    profile=directory/'temp'/('verify-'+secrets.token_hex(6));profile.mkdir(parents=True)
    seed=0
    log=directory/'service.log'
    if log.exists():
        matches=re.findall(r'fingerprint seed pinned: (\d+)',log.read_text(encoding='utf-8',errors='replace'))
        if matches:seed=int(matches[-1])
    env=os.environ.copy();env.update(TEMP=str(directory/'temp'),TMP=str(directory/'temp'),LOCALAPPDATA=str(CACHE))
    cmd=[str(binary),'--headless=new','--remote-debugging-port=0','--enable-automation','--no-first-run',f'--user-data-dir={profile}','--fingerprint-brand=Chrome','--fingerprint-platform=windows']
    if seed:cmd.append('--fingerprint='+str(seed))
    cmd.append('about:blank')
    proc=subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    p=None
    try:
        active=profile/'DevToolsActivePort'
        for _ in range(40):
            if active.exists():break
            if proc.poll() is not None:return None
            time.sleep(.25)
        if not active.exists():return None
        port=int(active.read_text().splitlines()[0])
        page=next(p for p in requests.get(f'http://127.0.0.1:{port}/json',timeout=3).json() if p.get('type')=='page')
        p=legacy.XiaohongshuPublisher(port=port,account_name=name);p.ws=connect(page['webSocketDebuggerUrl'])
        stored=json.loads((directory/'cookies.json').read_text(encoding='utf-8'))
        cookies=stored.get('cookies',[]) if isinstance(stored,dict) else stored
        clean=[]
        for c in cookies:
            value={k:v for k,v in c.items() if k in {'name','value','domain','path','secure','httpOnly','sameSite','expires'}}
            if value.get('sameSite') not in ('Strict','Lax','None'):value.pop('sameSite',None)
            if value.get('expires',1)<=0:value.pop('expires',None)
            clean.append(value)
        p._send('Network.setCookies',{'cookies':clean})
        for url in ['https://www.rednote.com/','https://www.xiaohongshu.com/explore']:
            p._navigate(url)
            for _ in range(10):
                actual=p._evaluate("""(()=>{const u=window.__INITIAL_STATE__?.user;const i=u?.userInfo?.value??u?.userInfo;return {identity:i?.nickname||'',user_id:i?.userId||i?.user_id||'',logged_in:!!i&&i.guest!==true&&!!i.nickname&&!!(i.userId||i.user_id)}})()""")
                if actual.get('logged_in'):return remember_identity(name,actual)
                time.sleep(.3)
        return None
    finally:
        if p:
            try:p._send('Browser.close')
            except Exception:pass
            p.disconnect()
        if proc.poll() is None:proc.terminate()


def inspect(name,port,open_only=False,fresh=False):
    with account_lock(name):
        live=live_login(name)
        if not open_only and live and live.get('logged_in'):return remember_identity(name,live)
        if live and live.get('verification_required'):
            return {**live,'opened':True}
        cached_scan=qr_cache(name) or {}
        if not open_only and live is not None and not cookie_exists(name) and cached_scan.get('expires_at',0)>time.time():
            return {**live,'expires_at':cached_scan.get('expires_at'),'session_id':cached_scan.get('session_id')}
        if not open_only and not fresh:
            proof=proven_identity(name)
            if proof:return proof
        if not open_only and live is not None and not cookie_exists(name):
            cached=qr_cache(name) or {}
            return {**live,'expires_at':cached.get('expires_at'),'session_id':cached.get('session_id')}
        if not open_only and not cookie_exists(name):
            cached=qr_cache(name) or {}
            return {'identity':'','user_id':'','logged_in':False,'expires_at':cached.get('expires_at'),'session_id':cached.get('session_id')}
        if not open_only and cookie_exists(name):
            recovered=verify_saved_login(name)
            if recovered:return recovered
        d,c=ensure(name,port)
        if open_only:
            cached=qr_cache(name)
            if cached and cached.get('expires_at',0)>time.time() and live is not None and bool(live.get('qr')) and live.get('qr')==cached.get('qr') and not live.get('qr_expired'):
                return {**cached,'qr':live.get('qr') or cached.get('qr')}
            stop=threading.Event();watch=threading.Thread(target=assist_login_dialog,args=(d,stop),daemon=True);watch.start()
            requested_at=time.time()
            try:data=http(c,'GET','/api/v1/login/qrcode',timeout=75)
            finally:stop.set();watch.join(timeout=3)
            image=data.get('img','')
            if image and not image.startswith('data:image/'):image='data:image/png;base64,'+image
            result={'opened':True,'qr':image,'logged_in':bool(data.get('is_logged_in')),'session_id':secrets.token_urlsafe(16),'expires_at':time.time()+90}
            (d/'qr-session.json').write_text(json.dumps(result),encoding='utf-8')
            return result
        try:
            data=http(c,'GET','/api/v1/login/status',timeout=60)
        except ValueError:
            recovered=verify_saved_login(name)
            if recovered:return recovered
            raise ValueError('登录检查网络超时，保存会话未能验证；未提交发布，请稍后检查账号连接') from None
        actual={'identity':data.get('username',''),'user_id':data.get('user_id',''),'logged_in':bool(data.get('is_logged_in'))}
        if not actual['logged_in']:
            recovered=verify_saved_login(name)
            if recovered:return recovered
        return remember_identity(name,actual)


def reset(name,port):
    with account_lock(name):
        _,c=ensure(name,port)
        http(c,'DELETE','/api/v1/login/cookies')
        (account_dir(name)/'qr-session.json').unlink(missing_ok=True)
        (account_dir(name)/'identity-proof.json').unlink(missing_ok=True)
    return {'ok':True}


def require_user(actual,expected):
    if not expected:raise ValueError('请先扫码，并确认此账号的小红书用户ID')
    if not actual.get('logged_in'):raise ValueError('登录已过期，请重新扫码')
    if not actual.get('user_id'):raise ValueError('未读取到小红书用户ID，未发布，请重新检查登录')
    if actual['user_id']!=expected:raise ValueError('实际登录的小红书用户ID与目标账号不同，已阻止发布')


def flatten_feeds(value):
    if isinstance(value,dict):
        if value.get('id') and isinstance(value.get('noteCard'),dict):yield value
        for v in value.values():yield from flatten_feeds(v)
    elif isinstance(value,list):
        for v in value:yield from flatten_feeds(v)


def preview(job):
    # Preserve browser fill without creating another login: import only this verified account's session.
    p=legacy.publisher(job['account'],job['port'])
    try:
        value=json.loads((account_dir(job['account'])/'cookies.json').read_text(encoding='utf-8'))
        cookies=value.get('cookies',[]) if isinstance(value,dict) else value
        keys={'name','value','domain','path','secure','httpOnly','sameSite','expires'}
        cleaned=[]
        for item in cookies:
            c={k:v for k,v in item.items() if k in keys}
            if c.get('sameSite') not in ('Strict','Lax','None'):c.pop('sameSite',None)
            if c.get('expires',1)<=0:c.pop('expires',None)
            cleaned.append(c)
        p._send('Network.setCookies',{'cookies':cleaned})
        p._navigate('https://www.xiaohongshu.com/explore')
        actual=p._evaluate("JSON.stringify((()=>{const u=window.__INITIAL_STATE__?.user;const i=u?.userInfo?.value??u?.userInfo;return {user_id:i?.userId||i?.user_id||'',logged_in:!!i&&!i.guest}})())")
        require_user(json.loads(actual),job['user_id'])
        if job['type']=='image':p.publish(title=job['title'],content=job['content'],image_paths=job['files'])
        else:p.publish_video(title=job['title'],content=job['content'],video_path=job['files'][0])
        print('FILL_STATUS: READY_TO_PUBLISH',flush=True)
    finally:p.disconnect()


def creator_status(name,port):
    _,c=ensure(name,port)
    return http(c,'GET','/api/v1/creator/status',timeout=45)


def read_account_notes(config):
    """Retry only the read-only notes query; never repeat a publish POST."""
    last=None
    for attempt in range(3):
        try:return http(config,'GET','/api/v1/user/me',timeout=90)
        except ValueError as exc:
            last=exc
            if attempt<2:time.sleep(2*(attempt+1))
    raise ValueError('读取账号笔记连续超时或失败：'+str(last))


def execute(job):
    print('WORKBENCH_STAGE: 正在准备账号会话',flush=True)
    actual=proven_identity(job['account']) or inspect(job['account'],job['port'],fresh=True)
    require_user(actual,job['user_id'])
    if job['preview']:return preview(job)
    _,c=ensure(job['account'],job['port'])
    before=read_account_notes(c)
    ids={f['id'] for f in flatten_feeds(before)}
    payload={'title':job['title'],'content':job['content'],'tags':job.get('tags',[])}
    endpoint='/api/v1/publish'
    if job['type']=='image':payload['images']=job['files']
    else:endpoint='/api/v1/publish_video';payload['video']=job['files'][0]
    print('WORKBENCH_STAGE: MCP正在上传素材、填写文案并发布',flush=True)
    # From here a transport failure is ambiguous: never retry or switch engines.
    print('SUBMISSION_ATTEMPTED',flush=True)
    try:http(c,'POST',endpoint,payload,timeout=900)
    except ValueError as exc:
        if 'PRE_SUBMIT_FAILED:' in str(exc):print('PRE_SUBMIT_FAILED: 创作者中心检查失败，未提交',flush=True)
        raise
    print('WORKBENCH_STAGE: 正在核对平台新增笔记',flush=True)
    for _ in range(3):
        after=read_account_notes(c)
        for f in flatten_feeds(after):
            if f['id'] not in ids and f['noteCard'].get('displayTitle','').strip()==job['title'].strip() and f['noteCard'].get('user',{}).get('userId')==job['user_id']:
                print('Note published at: https://www.xiaohongshu.com/explore/'+f['id'],flush=True)
                print('PUBLISH_STATUS: PUBLISHED',flush=True);return
        time.sleep(3)
    raise ValueError('MCP已返回完成，但尚未在账号笔记中核对到新增记录，请在平台核实；不会自动重发')

if __name__=='__main__':
    try:execute(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
    except Exception as exc:print(str(exc),file=sys.stderr);sys.exit(2)
