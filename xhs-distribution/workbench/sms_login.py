"""官方网页短信登录；验证码仅留在当次请求和官方页面，不写日志。"""
import json
import math
import os
import re
import secrets
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import requests
from websockets.sync.client import connect
import mcp_bridge as bridge

PHONE = re.compile(r'1[3-9]\d{9}')
TERMS = 'https://agree.xiaohongshu.com/h5/terms/ZXXY20260422001/-1'
PRIVACY = 'https://agree.xiaohongshu.com/h5/terms/ZXXY20260511001/-1'
LOGIN_URL = 'https://creator.xiaohongshu.com/login'
BINARY = bridge.CACHE/'xiaohongshu-mcp/browser/148.0.7778.215/browser/chrome.exe'


def bound_phone(record: dict, name: str) -> str:
    value = record.get('login_phone', '')
    if not value and PHONE.fullmatch(name):
        value = name
    return str(value) if PHONE.fullmatch(str(value)) else ''


def phone_info(record: dict, name: str) -> dict:
    phone = bound_phone(record, name)
    return {'has_phone': bool(phone), 'phone_masked': phone[:3]+'****'+phone[-4:] if phone else '',
            'country_code': '+86', 'terms_url': TERMS, 'privacy_url': PRIVACY}


def bind_phone(record: dict, name: str, provided: str = '') -> str:
    phone = bound_phone(record, name)
    if provided and (not isinstance(provided, str) or not PHONE.fullmatch(provided)):
        raise ValueError('请输入有效的11位中国大陆手机号')
    if phone and provided and provided != phone:
        raise ValueError('此账号已有绑定手机号，不能在登录时覆盖')
    phone = phone or provided
    if not phone:
        raise ValueError('此账号尚未绑定手机号，请首次填写')
    record.update(login_phone=phone, login_country_code='+86')
    return phone


class CDP:
    def __init__(self, url):
        self.url = url
        self.sequence = 0

    def __enter__(self):
        self.context = connect(self.url, open_timeout=4, max_size=8*1024*1024)
        self.ws = self.context.__enter__()
        return self

    def __exit__(self, *args):
        return self.context.__exit__(*args)

    def call(self, method, params=None):
        self.sequence += 1
        mid = self.sequence
        self.ws.send(json.dumps({'id': mid, 'method': method, 'params': params or {}}))
        while True:
            reply = json.loads(self.ws.recv(timeout=10))
            if reply.get('id') == mid:
                if reply.get('error'):
                    raise ValueError('官方登录窗口暂时不可用，请重新打开')
                return reply.get('result', {})

    def evaluate(self, function, argument=None):
        expression = '('+function+')('+json.dumps(argument, ensure_ascii=False)+')'
        result = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True})
        if result.get('exceptionDetails'):
            raise ValueError('官方登录页面结构已变化，请在官方窗口操作或使用扫码登录')
        return result.get('result', {}).get('value')


class OfficialBrowser:
    """只操作本账号专用目录中的官方页面，不复用个人浏览器。"""
    def __init__(self, name):
        self.directory = bridge.account_dir(name)/'sms-browser'
        self.directory.mkdir(parents=True, exist_ok=True)
        self.process = None
        self.identity_target = None
        self.send_confirmed=False
        self.creator_ready = False
        self.identity_checks=0
        active = self.directory/'DevToolsActivePort'
        attached = False
        if active.exists():
            try:
                self.port = int(active.read_text().splitlines()[0])
                self.verify_owner()
                attached = True
            except (OSError, ValueError, requests.RequestException):
                pass
        if not attached:
            # 去掉旧的端口记录，必须等本次Chrome实际就绪，不能误读上次退出的端口。
            active.unlink(missing_ok=True)
            flags = [str(BINARY), '--remote-debugging-port=0', '--enable-automation', '--no-first-run',
                     '--start-minimized', '--window-size=1200,900', '--user-data-dir='+str(self.directory), LOGIN_URL]
            seed=int.from_bytes(__import__('hashlib').sha256(name.encode()).digest()[:4],'big') & 0x7fffffff
            log=self.directory.parent/'service.log'
            if log.exists():
                values=re.findall(r'fingerprint seed pinned: (\d+)',log.read_text(encoding='utf-8',errors='replace'))
                if values:seed=int(values[-1])
            flags.extend(['--fingerprint-brand=Chrome','--fingerprint-platform=windows','--fingerprint='+str(seed)])
            env = os.environ.copy()
            env.update(TEMP=str(self.directory), TMP=str(self.directory), LOCALAPPDATA=str(bridge.CACHE))
            self.process = subprocess.Popen(flags, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            for _ in range(60):
                try:
                    self.port = int(active.read_text().splitlines()[0])
                    self.verify_owner()
                    break
                except (OSError, ValueError, requests.RequestException):
                    if self.process.poll() is not None:
                        raise ValueError('独立登录窗口启动失败，请使用扫码登录') from None
                    time.sleep(.2)
            else:
                raise ValueError('独立登录窗口尚未就绪，请稍后重新打开')
        targets = self.targets()
        creator = next((p for p in targets if p.get('url', '').startswith('https://creator.xiaohongshu.com/')), None)
        if creator is None:
            with CDP(self.browser_url) as c:
                target = c.call('Target.createTarget', {'url': LOGIN_URL, 'background': True})['targetId']
            creator = next(p for p in self.targets() if p['id'] == target)
        self.creator_target = creator['id']
        self.show_target=self.creator_target
        with self.page(self.creator_target) as c:
            window = c.call('Browser.getWindowForTarget', {'targetId': self.creator_target})
            c.call('Browser.setWindowBounds', {'windowId': window['windowId'], 'bounds': {'windowState': 'minimized'}})

    def targets(self):
        return [p for p in requests.get(f'http://127.0.0.1:{self.port}/json', timeout=3).json() if p.get('type') == 'page']

    def verify_owner(self):
        info = requests.get(f'http://127.0.0.1:{self.port}/json/version', timeout=2).json()
        self.browser_url = info['webSocketDebuggerUrl']
        with CDP(self.browser_url) as c:
            args = c.call('Browser.getBrowserCommandLine').get('arguments', [])
        path = next((a.split('=', 1)[1] for a in args if a.startswith('--user-data-dir=')), '')
        if not path or Path(path).resolve() != self.directory.resolve():
            raise ValueError('登录窗口归属核验失败')

    @contextmanager
    def page(self, target=None):
        self.verify_owner()
        item = next((p for p in self.targets() if p['id'] == (target or self.creator_target)), None)
        if not item:
            raise ValueError('官方登录窗口已关闭，请重新获取验证码')
        host = urlparse(item.get('url', '')).hostname
        if host not in ('creator.xiaohongshu.com', 'www.xiaohongshu.com', 'www.rednote.com'):
            raise ValueError('登录页面不在官方域名，已停止操作')
        with CDP(item['webSocketDebuggerUrl']) as c:
            yield c

    def wait_form(self):
        for _ in range(40):
            with self.page() as c:
                ready = c.evaluate("""()=>({form:!!document.querySelector('input[placeholder="手机号"]'),
                  creator:(document.body?.innerText||'').includes('发布笔记')&&(document.body?.innerText||'').includes('笔记管理')})""")
            if ready.get('form') or ready.get('creator'):
                return ready
            time.sleep(.25)
        raise ValueError('官方登录页加载未完成，请打开官方窗口检查或切换扫码')

    def fill(self, selector, value):
        with self.page() as c:
            c.evaluate("""a=>{const e=document.querySelector(a.selector);if(!e)throw Error('missing');
             Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,a.value);
             e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return true}""",
                       {'selector': selector, 'value': value})

    def click(self, kind):
        with self.page() as c:
            # 最小化的Chrome会忽略坐标输入；通过已定位的官方元素触发控件事件。
            c.evaluate(r"""kind=>{const visible=e=>e&&e.getBoundingClientRect().width&&e.getBoundingClientRect().height;
             let e;if(kind==='agree')e=document.querySelector('.creator-agreement-text input[type=checkbox]');
             if(kind==='send')e=[...document.querySelectorAll('div,span,a,button')].find(e=>visible(e)&&e.children.length===0&&/^(发送|获取)验证码$/.test(e.textContent.trim()));
             if(kind==='login')e=[...document.querySelectorAll('button')].find(e=>visible(e)&&e.textContent.replace(/ /g,'').trim()==='登录');
             if(!visible(e)||e.disabled||e.getAttribute('aria-disabled')==='true')throw Error('not ready');
             if(kind!=='agree'||!e.checked)e.click();return kind==='agree'?e.checked:true}""",kind)

    def send(self, phone):
        ready = self.wait_form()
        if ready.get('creator'):
            return {'phase': 'checking', 'message': '官方窗口已有登录，正在核对账号身份'}
        self.fill('input[placeholder="手机号"]', phone)
        self.click('agree')
        with self.page() as c:
            agreed=c.evaluate("()=>document.querySelector('.creator-agreement-text input[type=checkbox]')?.checked===true")
            if not agreed:raise ValueError('请在官方窗口确认协议后再获取验证码')
        self.click('send')
        for _ in range(10):
            with self.page() as c:
                sent=c.evaluate(r"""()=>{const t=document.body.innerText;return /[0-9]{1,3} *(秒|s|S)|重新发送|重新获取|短信已发送|验证码已发送/.test(t)}""")
            if sent:
                self.send_confirmed=True
                return {'phase':'code_requested','message':'官方页面已进入发送倒计时，请查看手机短信；实际送达以手机为准'}
            time.sleep(.25)
        return {'phase':'check_official','verification_required':True,'message':'未取得官方短信发送确认，请打开官方窗口查看提示；不会自动重发'}

    def submit(self, code):
        self.fill('input[placeholder="验证码"]', code)
        # 官方异步登录可能稍后才读取输入，结果确认或关闭窗口时再清除。
        self.click('login')

    def probe(self):
        with self.page() as c:
            value = c.evaluate("""()=>{const text=document.body?.innerText||'';return {
             creator:text.includes('发布笔记')&&text.includes('笔记管理'),
             challenge:/请通过验证|请完成验证|安全验证|扫码验证身份|拖动滑块|拖动下方滑块|完成拼图/.test(text)||[...document.querySelectorAll('iframe,[class*=captcha],[class*=geetest]')].some(e=>e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0&&(e.tagName!=='IFRAME'||/captcha|verify|geetest|secsdk/i.test(e.src))),
             error:/验证码错误|验证码不正确/.test(text)?'验证码不正确，请重新输入':/验证码.*(失效|过期)/.test(text)?'验证码已过期，请重新获取':/(发送|操作|请求).{0,5}频繁/.test(text)?'操作较频繁，请稍后重试':/手机号.*(错误|不正确|有误)/.test(text)?'请检查绑定手机号':/网络.{0,5}(错误|异常|失败)/.test(text)?'官方页面网络异常，请稍后重试':''}}""")
        if value.get('challenge'):
            self.show_target=self.creator_target
            return {'phase': 'verification', 'verification_required': True, 'message': '请在官方窗口完成人工或身份验证，完成后会自动继续检查'}
        if value.get('error'):
            return {'phase': 'error', 'message': value['error']}
        self.creator_ready = bool(value.get('creator'))
        if not self.creator_ready:
            return {'phase':'waiting' if self.send_confirmed else 'check_official','verification_required':not self.send_confirmed,'message':'等待验证码或官方登录结果' if self.send_confirmed else '官方短信发送尚未确认，请打开官方窗口检查；不会自动重发'}
        if not self.identity_target:
            with CDP(self.browser_url) as c:
                self.identity_target = c.call('Target.createTarget', {'url': 'https://www.rednote.com/', 'background': True})['targetId']
            return {'phase': 'checking', 'message': '创作者已登录，正在核对网页身份与发布会话'}
        self.show_target=self.identity_target
        self.identity_checks+=1
        with self.page(self.identity_target) as c:
            identity = c.evaluate("""()=>{const u=window.__INITIAL_STATE__?.user;const i=u?.userInfo?.value??u?.userInfo;return {identity:i?.nickname||'',user_id:i?.userId||i?.user_id||'',logged_in:!!i&&i.guest!==true&&!!i.nickname&&!!(i.userId||i.user_id)}}""")
        if identity.get('logged_in'):
            return {**identity, 'phase': 'ready'}
        if self.identity_checks==3:
            with self.page(self.identity_target) as c:c.call('Page.navigate',{'url':'https://www.xiaohongshu.com/explore'})
            return {'phase':'checking','message':'正在检查另一官方网页域名的会话'}
        return {'phase': 'identity_pending', 'verification_required': True, 'message': '创作者已登录，网页发布会话尚未确认；请打开官方窗口完成网页登录，或改用扫码'}

    def cookies(self):
        self.verify_owner()
        with CDP(self.browser_url) as c:
            cookies = c.call('Storage.getCookies').get('cookies', [])
        def allowed(cookie):
            domain = cookie.get('domain', '').lstrip('.')
            return any(domain == base or domain.endswith('.'+base) for base in ('xiaohongshu.com', 'rednote.com'))
        return [cookie for cookie in cookies if allowed(cookie)]

    def show(self):
        target = self.show_target
        with self.page(target) as c:
            window = c.call('Browser.getWindowForTarget', {'targetId': target})
            c.call('Browser.setWindowBounds', {'windowId': window['windowId'], 'bounds': {'windowState': 'normal'}})
            c.call('Page.bringToFront')

    def close(self):
        try:
            self.fill('input[placeholder="验证码"]', '')
        except Exception:
            pass
        try:
            with CDP(self.browser_url) as c:
                c.call('Browser.close')
        except Exception:
            pass


class LoginManager:
    def __init__(self, factory=OfficialBrowser, clock=time.monotonic):
        self.factory = factory
        self.clock = clock
        self.sessions = {}
        self.cooldowns = {}
        self.lock = threading.RLock()

    def get(self, name, sid):
        session = self.sessions.get(name)
        if not session or not secrets.compare_digest(str(sid or ''), session['id']):
            raise ValueError('登录会话已失效，请重新获取验证码')
        if self.clock() - session['created'] > 1800:
            self.cancel(name, sid)
            raise ValueError('登录窗口已超时，请重新打开')
        return session

    def retry_after(self, name):
        with self.lock:return max(0,math.ceil(self.cooldowns.get(name,0)-self.clock()))

    def send(self, name, phone, consent, request_id):
        if consent is not True:
            raise ValueError('请先阅读并同意小红书用户协议与隐私政策')
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
            raise ValueError('发送请求标识无效，请刷新登录窗口')
        with self.lock:
            session = self.sessions.get(name)
            if session and self.clock()-session['created'] > 1800:
                self.cancel(name, session['id']);session = None
            if not session and self.retry_after(name):
                raise ValueError('请等待'+str(self.retry_after(name))+'秒后再获取验证码')
            if not session:
                session = {'id': secrets.token_urlsafe(24), 'browser': self.factory(name), 'created': self.clock(),
                           'cooldown': 0, 'phone': phone, 'request': '', 'phase': 'waiting'}
                self.sessions[name] = session
                timer = threading.Timer(1800, lambda: self.cancel(name, session['id']))
                timer.daemon = True
                timer.start()
            if session['phone'] != phone:
                raise ValueError('当前登录窗口的手机号与绑定记录不同，请关闭后重新打开')
            remaining = max(0, math.ceil(session['cooldown']-self.clock()))
            if remaining or session['request'] == request_id:
                return {'session_id': session['id'], 'phase': session['phase'], 'retry_after': remaining,
                        'message': '请查看手机短信或官方验证提示；不会重复发送'}
            # 在点击之前设置冷却，网络错误或重复请求均不自动再次点击发送。
            session.update(cooldown=self.clock()+60, request=request_id, phase='code_requested')
            self.cooldowns[name]=session['cooldown']
            try:
                result = session['browser'].send(phone)
            except Exception:
                result = {'phase': 'check_official', 'verification_required': True,
                          'message': '本次发送结果未确认，请查看短信或打开官方窗口；不会自动重新发送'}
            session['phase'] = result['phase']
            return {**result, 'session_id': session['id'], 'retry_after': 60}

    def submit(self, name, sid, code):
        if not isinstance(code, str) or not re.fullmatch(r'\d{4,8}', code):
            raise ValueError('请输入4至8位短信验证码')
        with self.lock:
            session = self.get(name, sid)
            if session['phase']=='checking':return {'phase':'checking','message':'正在核对登录结果，请勿重复提交'}
            session['browser'].submit(code)
            session['phase'] = 'checking'
        return {'phase': 'checking', 'message': '已提交验证码，正在核对登录账号'}

    def status(self, name, sid):
        with self.lock:
            session = self.get(name, sid)
            value = session['browser'].probe()
            session['phase']=value.get('phase','waiting')
            return {**value, 'retry_after': max(0, math.ceil(session['cooldown']-self.clock()))}

    def get_phone(self, name, sid):
        with self.lock:return self.get(name,sid)['phone']

    def commit(self, name, sid, expected_uid):
        with self.lock:
            session = self.get(name, sid)
            actual = session['browser'].probe()
            if not actual.get('logged_in') or actual.get('user_id') != expected_uid:
                raise ValueError('登录账号已变化，原账号会话未覆盖，请重新核对')
            cookies = session['browser'].cookies()
            if not cookies:
                raise ValueError('未取得该账号的有效会话，请在官方窗口完成验证')
            directory = bridge.account_dir(name)
            directory.mkdir(parents=True, exist_ok=True)
            target = directory/'cookies.json'
            temp = directory/'cookies.sms-new'
            temp.write_text(json.dumps({'version': 2, 'cookies': cookies, 'saved_at': time.strftime('%Y-%m-%dT%H:%M:%S')}), encoding='utf-8')
            temp.replace(target)
            bridge.remember_identity(name, actual)
            return actual

    def show(self, name, sid):
        with self.lock:
            self.get(name, sid)['browser'].show()
        return {'opened': True}

    def cancel(self, name, sid):
        with self.lock:
            session = self.sessions.get(name)
            if session and secrets.compare_digest(str(sid or ''), session['id']):
                self.sessions.pop(name, None)
                session['browser'].close()
        return {'closed': True}


manager = LoginManager()
