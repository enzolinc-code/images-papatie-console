"""Workbench-owned persistent browser per account; never touches personal profiles."""
import hashlib,json,os,subprocess,sys,threading,time
from pathlib import Path
import requests
from websockets.sync.client import connect
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'scripts'))
from chrome_launcher import get_chrome_path
from cdp_publish import XiaohongshuPublisher
URL='https://creator.xiaohongshu.com'
_LOCKS={}
_GATE=threading.Lock()

def account_lock(name):
    with _GATE:return _LOCKS.setdefault(name,threading.RLock())

def profile_dir(name):
    return ROOT/'data'/'account-browsers'/hashlib.sha256(name.encode()).hexdigest()[:24]

def verify_owner(port,path):
    """Refuse a debug port unless Chrome itself confirms the exact data directory."""
    try:
        info=requests.get(f'http://127.0.0.1:{port}/json/version',timeout=2).json()
        with connect(info['webSocketDebuggerUrl'],open_timeout=3) as ws:
            ws.send(json.dumps({'id':1,'method':'Browser.getBrowserCommandLine'}))
            while True:
                msg=json.loads(ws.recv(timeout=3))
                if msg.get('id')==1:break
        args=msg.get('result',{}).get('arguments',[])
        value=next((a.split('=',1)[1] for a in args if a.startswith('--user-data-dir=')),None)
        return bool(value and os.path.normcase(os.path.abspath(value))==os.path.normcase(str(path.resolve())))
    except Exception:return False

def ensure(name,port):
    path=profile_dir(name)
    with account_lock(name):
        try:
            requests.get(f'http://127.0.0.1:{port}/json/version',timeout=1).raise_for_status()
        except requests.ConnectionError:pass
        except requests.RequestException:raise ValueError('账号浏览器端口被占用，请关闭该账号窗口后重试') from None
        else:
            if not verify_owner(port,path):raise ValueError('账号浏览器端口归属不符，已停止操作；请重启工作台后重试')
            return
        path.mkdir(parents=True,exist_ok=True)
        subprocess.Popen([get_chrome_path(),f'--remote-debugging-port={port}','--remote-debugging-address=127.0.0.1',f'--user-data-dir={path}','--enable-automation','--no-first-run','--no-default-browser-check','--disable-background-timer-throttling','--disable-renderer-backgrounding',URL],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(40):
            if verify_owner(port,path):return
            time.sleep(.5)
        raise ValueError('专用浏览器启动未完成，请检查账号窗口后重试')

def publisher(name,port):
    ensure(name,port)
    p=XiaohongshuPublisher(port=port,account_name=name)
    p.connect(target_url_prefix=URL,reuse_existing_tab=True)
    p.login_cache_ttl_seconds=0
    return p

def read_identity(p,navigate=True):
    if navigate:p._navigate(URL)
    for _ in range(24):
        result=p._evaluate(r"""(() => {const text=document.body.innerText;const before=text.split('发布笔记')[0];const lines=before.split(/\n/).map(s=>s.trim()).filter(s=>s&&!['创作服务平台','打开创作助手'].includes(s));return {url:location.href,identity:text.includes('发布笔记')&&lines.length===1?lines[0]:''}})()""")
        if result.get('identity'):return result['identity']
        if 'login' in result.get('url','').lower():return ''
        time.sleep(.5)
    return ''

def inspect(name,port,open_only=False):
    with account_lock(name):
        p=publisher(name,port)
        try:
            if open_only:
                p._send('Page.bringToFront');return {'opened':True}
            identity=read_identity(p)
            return {'identity':identity,'logged_in':bool(identity)}
        finally:p.disconnect()

def require_identity(actual,expected):
    if not actual:raise ValueError('账号登录已过期，请在账号管理点击登录后扫码')
    if not expected:raise ValueError('请先在账号管理检查登录，并确认识别到的昵称')
    if actual!=expected:raise ValueError('当前登录为「'+actual+'」，预期为「'+expected+'」。请打开该账号窗口修正登录，不会自动退出其他账号')

def execute(job):
    p=publisher(job['account'],job['port'])
    try:
        print('WORKBENCH_STAGE: 正在核对账号',flush=True)
        require_identity(read_identity(p),job['identity'])
        print('WORKBENCH_STAGE: 正在上传素材并填写文案',flush=True)
        if job['type']=='image':p.publish(title=job['title'],content=job['content'],image_paths=job['files'])
        else:p.publish_video(title=job['title'],content=job['content'],video_path=job['files'][0])
        # A filled editor is still not a publication. Check account and schedule before any click.
        identity=read_identity(p,navigate=False)
        require_identity(identity,job['identity'])
        scheduled=p._evaluate("""(() => {const n=[...document.querySelectorAll('*')].find(e=>e.children.length===0&&e.textContent.trim()==='定时发布');let e=n;for(let i=0;e&&i<5;i++,e=e.parentElement){const s=e.querySelector('[role=switch],input[type=checkbox]');if(s)return s.checked===true||s.getAttribute('aria-checked')==='true'}return null})()""")
        if scheduled is not False:raise ValueError('未能确认平台定时发布处于关闭状态，已停止；请检查账号窗口')
        if job['preview']:print('FILL_STATUS: READY_TO_PUBLISH');return
        print('WORKBENCH_STAGE: 正在检查发布按钮',flush=True)
        try:p._wait_for_publish_button_ready(timeout_seconds=20.0)
        except Exception:raise ValueError('未点击发布：小红书页面没有可用发布按钮。内容已填好，请打开账号页面检查提示或完成新手引导') from None
        p._expected_publish_title=job['title']
        print('SUBMISSION_ATTEMPTED',flush=True)
        p._click_publish(False)
        print('WORKBENCH_STAGE: 已点击发布，正在等待平台结果',flush=True)
        for _ in range(30):
            receipt=p._evaluate("({url:location.href,text:document.body.innerText})")
            if ('/success' in receipt['url'] or 'published=true' in receipt['url']) and '发布成功' in receipt['text']:
                print('PUBLISH_STATUS: PUBLISHED');return
            time.sleep(1)
        raise ValueError('已点击发布，但未取得明确发布成功回执，请核实平台后再操作，系统不会自动重试')
    finally:p.disconnect()

if __name__=='__main__':
    try:execute(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
    except Exception as exc:print(str(exc),file=sys.stderr);sys.exit(2)
