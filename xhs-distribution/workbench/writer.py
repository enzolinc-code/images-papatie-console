"""zhongcao writing rules + user-configured compatible text model."""
import json,os,re,uuid,sqlite3,hashlib
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse
import requests
from writing_style import STYLE_RULES,STYLE_NAME
from content_text import normalize as normalize_text
ROOT=Path(__file__).resolve().parent
SKILL=ROOT.parent/'resources'/'zhongcao'
CONFIG=ROOT/'data'/'writer-config.json'
def config():
    if CONFIG.exists():return json.loads(CONFIG.read_text(encoding='utf-8'))
    return {'base_url':'','model':'','key_env':'XHS_WRITER_API_KEY'}
def credential(c):
    if c.get('credential_source')=='windows-dpapi':
        import ctypes
        from ctypes import wintypes
        class Blob(ctypes.Structure):
            _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_char))]
        try:
            raw=(ROOT/'data'/'writer-key.dpapi').read_bytes();buf=ctypes.create_string_buffer(raw);src=Blob(len(raw),ctypes.cast(buf,ctypes.POINTER(ctypes.c_char)));out=Blob()
            if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src),None,None,None,None,0,ctypes.byref(out)):return None
            try:return ctypes.string_at(out.data,out.size).decode('utf-8')
            finally:ctypes.windll.kernel32.LocalFree(out.data)
        except (OSError,ValueError):return None

    if c.get('credential_source')=='cc-switch-deepseek':
        database=Path('C:/Users/Administrator/.cc-switch/cc-switch.db')
        db=None
        try:
            db=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=5)
            row=db.execute("SELECT settings_config FROM providers WHERE name=? AND app_type=?",('DeepSeek','codex')).fetchone()
            if not row:return None
            return json.loads(row[0]).get('auth',{}).get('OPENAI_API_KEY')
        except (sqlite3.Error,OSError,ValueError):return None
        finally:
            if db is not None:db.close()
    return os.environ.get(c.get('key_env','XHS_WRITER_API_KEY'))

def public_config():
    c=config();return {**c,'key_ready':bool(credential(c)),'installed':(SKILL/'SKILL.md').exists(),'rules_updated':json.loads((SKILL/'latest-rules.json').read_text(encoding='utf-8')).get('updated')}
def save_config(c):
    result={k:str(c.get(k,'')).strip() for k in ('base_url','model','key_env')}
    url=urlparse(result['base_url'])
    if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment:raise ValueError('接口地址需为HTTPS地址，不可包含密钥或查询参数')
    if not result['model'] or len(result['model'])>150:raise ValueError('请填写模型名')
    if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,80}',result['key_env']):raise ValueError('请填写有效的密钥环境变量名')
    previous=config()
    if previous.get("json_mode") and result["base_url"]==previous.get("base_url") and result["model"]==previous.get("model"):result["json_mode"]=True
    if previous.get('credential_source') in ('cc-switch-deepseek','windows-dpapi') and result['base_url']==previous.get('base_url') and result['key_env']==previous.get('key_env'):
        result['credential_source']=previous['credential_source']
    CONFIG.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return public_config()
def normalize(result):
    if not isinstance(result,dict):raise ValueError('模型未返回有效笔记')
    titles=result.get('titles');content=result.get('content');tags=result.get('tags');advice=result.get('image_advice','')
    if not isinstance(titles,list) or not titles or any(not isinstance(t,str) for t in titles):raise ValueError('模型返回的标题格式错误')
    titles=[t.strip() for t in titles if t.strip() and sum(1 if ord(c)<128 else 2 for c in t.strip())<=38][:5]
    if not titles:raise ValueError('生成标题超出发布长度限制，请调整需求后再试')
    content=normalize_text(content) if isinstance(content,str) else content
    if not isinstance(content,str) or not content.strip() or len(content)>1000:raise ValueError('模型返回的正文无效')
    if not isinstance(tags,list) or any(not isinstance(t,str) for t in tags):raise ValueError('模型返回的话题格式错误')
    tags=list(dict.fromkeys(re.sub(r'[\s#]+','',t) for t in tags if t.strip()))[:8]
    if not isinstance(advice,str):advice=''
    return dict(titles=titles,content=content,tags=tags,image_advice=advice)
def image_parts(paths):
    import base64,io
    from PIL import Image,ImageOps
    parts=[]
    for path in list(paths)[:2]:
        with Image.open(path) as source:
            image=ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((1280,1280))
            buffer=io.BytesIO();image.save(buffer,format='JPEG',quality=80)
        parts.append({'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')}})
    return parts


def parse_note_json(raw):
    if not isinstance(raw,str):raise ValueError('模型返回格式不符合要求，未自动重试')
    text=raw.strip()
    if text.startswith('```'):text=re.sub(r'^```(?:json)?\s*|\s*```$','',text)
    try:return json.loads(text)
    except json.JSONDecodeError as exc:
        if exc.msg.startswith('Invalid control character'):
            return json.loads(text,strict=False)
        raise

def generate(body, image_paths=None):
    brief=str(body.get('brief','')).strip()
    if not brief or len(brief)>12000:raise ValueError('请填写创作需求，最多12000字')
    fields={k:str(body.get(k,'')).strip()[:3000] for k in ('note_type','audience','focus','experience')}
    c=config();key=credential(c)
    if not c['base_url'] or not c['model']:raise ValueError('请先配置文字模型接口')
    if not key:raise ValueError('未读取到密钥，请检查CC Switch配置或密钥环境变量')
    system='你是小红书内容编辑。只输出JSON：{"titles":["一个标题"],"content":"正文","tags":["不带#的话题"],"image_advice":""}。\n'+STYLE_RULES
    endpoint=c['base_url'].rstrip('/')
    if not endpoint.endswith('/chat/completions'):endpoint+='/chat/completions'
    text=json.dumps({'brief':brief,**fields},ensure_ascii=False)
    pictures=image_parts(image_paths or [])
    user_content=[{'type':'text','text':text}]+pictures if pictures else text
    directory=ROOT/'data'/'writing';directory.mkdir(exist_ok=True)
    cache_dir=directory/'cache';cache_dir.mkdir(exist_ok=True)
    cache_key=hashlib.sha256(json.dumps([endpoint,c['model'],system,user_content],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    cache_file=cache_dir/(cache_key+'.json')
    if not body.get('force_regenerate') and cache_file.exists():
        try:
            cached=json.loads(cache_file.read_text(encoding='utf-8'));normalize(cached)
            return {**cached,'cache_hit':True,'usage_this_call':{}}
        except (ValueError,OSError):pass
    payload={'model':c['model'],'messages':[{'role':'system','content':system},{'role':'user','content':user_content}]}
    if c.get('json_mode'):payload['response_format']={'type':'json_object'}
    try:
        r=requests.post(endpoint,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},json=payload,timeout=(15,150),allow_redirects=False)
    except requests.RequestException:raise ValueError('文字服务连接失败或超时，请检查接口配置；未自动重试') from None
    if r.status_code!=200:raise ValueError(f'文字服务返回HTTP {r.status_code}，请检查接口、模型和额度；未自动重试')
    try:
        raw=r.json()['choices'][0]['message']['content'].strip()
        if raw.startswith('```'):raw=re.sub(r'^```(?:json)?\s*|\s*```$','',raw)
        result=normalize(parse_note_json(raw))
    except (KeyError,IndexError,TypeError,AttributeError,json.JSONDecodeError):raise ValueError('模型返回格式不符合要求，未自动重试') from None
    directory=ROOT/'data'/'writing';directory.mkdir(exist_ok=True)
    result['style']=STYLE_NAME
    result['titles']=result['titles'][:1]
    result['image_advice']=''
    result['cache_hit']=False
    usage=r.json().get('usage',{})
    result['usage_this_call']=usage if isinstance(usage,dict) else {}
    result['reference_images']=len(pictures)
    result['id']=uuid.uuid4().hex
    result['created']=datetime.now().astimezone().isoformat(timespec='seconds')
    (directory/(result['id']+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    cache_file.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result
