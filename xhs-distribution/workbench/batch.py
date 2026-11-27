import daily_tasks
"""Directory-based note planning; heuristic scheduling, never claims platform weights."""
import json,uuid,threading,hashlib,shutil,re,time
from pathlib import Path
from datetime import datetime,timedelta,timezone
import writer
import allocation
import content_text
TZ=timezone(timedelta(hours=8))
BASE=Path(__file__).resolve().parent/'data'/'plans';BASE.mkdir(exist_ok=True)
LOCK=threading.RLock()
IMAGES={'.png','.jpg','.jpeg','.webp'}
def path(pid):
 if not re.fullmatch('[a-f0-9]{32}',pid):raise ValueError('计划标识无效')
 return BASE/(pid+'.json')
def read(pid):
 p=json.loads(path(pid).read_text(encoding='utf-8'))
 for note in p.get('notes',[]):
  if isinstance(note.get('draft'),dict):
   note['draft']['content']=content_text.normalize(note['draft'].get('content',''))
 return p
def save(p):
 with LOCK:
  tmp=path(p['id']).with_suffix('.tmp');tmp.write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(path(p['id']))
def natural(p):return [int(s) if s.isdigit() else s.lower() for s in re.split(r'(\d+)',p.name)]
def scan(folder):
 root=Path(folder).resolve();allowed=Path('D:/AutoTaobao').resolve()
 if not root.is_relative_to(allowed) or not root.is_dir():raise ValueError('请选择D:\\AutoTaobao内的素材目录')
 groups=[];warnings=[];seen=set()
 def add(name,files,context):
  images=[]
  for f in sorted(files,key=natural):
   if not f.resolve().is_relative_to(root):raise ValueError('素材链接指向目录之外，请移除后再试')
   if f.stat().st_size>100*1024*1024:raise ValueError(f'{f.name} 超过100MB')
   digest=hashlib.sha256(f.read_bytes()).hexdigest()
   if digest in seen:warnings.append(f'重复图片已跳过：{name}/{f.name}');continue
   seen.add(digest);images.append({'path':str(f),'hash':digest})
  if len(images)>18:raise ValueError(f'{name} 有{len(images)}张图片，超过单篇18张，请先拆分子目录')
  if images:groups.append({'name':name,'files':images,'context':context})
 children=sorted(root.iterdir(),key=natural)
 for sub in children:
  if sub.is_dir() and not sub.name.startswith('.'):
   if sub.is_symlink() or not sub.resolve().is_relative_to(root):raise ValueError('不支持外部链接目录')
   context=(sub/'说明.txt').read_text(encoding='utf-8-sig')[:6000] if (sub/'说明.txt').exists() else ''
   add(sub.name,[f for f in sub.iterdir() if f.is_file() and f.suffix.lower() in IMAGES],context)
   if any(f.is_dir() for f in sub.iterdir()):warnings.append(sub.name+'：仅处理这一层图片，未读取更深子目录')
 direct=[f for f in children if f.is_file() and f.suffix.lower() in IMAGES]
 for i in range(0,len(direct),6):add(root.name+f' 第{i//6+1}组',direct[i:i+6],'')
 if not groups:raise ValueError('目录中没有可分发的PNG/JPG/WebP图片')
 if len(groups)>100:raise ValueError('单次最多100篇，请拆分目录')
 return root,groups,warnings

def create(body,app):
 allocation_result=None
 if body.get('allocation'):
  config=body['allocation']
  if not isinstance(config,dict):raise ValueError('素材分配参数无效')
  allocation_body={**config,'accounts':body.get('accounts',[]),'topics':body.get('topics',{})}
  allocation_result=allocation.allocate(allocation_body,app)
  root=Path(str(body.get('folder','D:/AutoTaobao'))).resolve()
  if not root.is_relative_to(Path('D:/AutoTaobao').resolve()):raise ValueError('目录需在工作区内')
  warnings=list(allocation_result['warnings']);groups=[]
  details={f['id']:f for f in allocation_result['files']}
  for row in allocation_result['rows']:
   if not row['media']:continue
   files=[{'path':str(app.media_path(mid)),'hash':details[mid]['hash']} for mid in row['media']]
   descriptions='；'.join(details[mid]['description'] for mid in row['media'] if details[mid]['description'])
   groups.append({'name':root.name+' 独立分发'+str(len(groups)+1),'files':files,'context':descriptions,
                  'account':row['account'],'source_ids':row['media'],'angle':row['angle']})
  if body.get('daily_request'):
   separate=[]
   for group in groups:
    for file,mid in zip(group['files'],group['source_ids']):separate.append({**group,'name':group['name']+' 第'+str(len(separate)+1)+'篇','files':[file],'source_ids':[mid]})
   groups=separate
  if not groups:raise ValueError('没有已分配的图片，请先将素材分给账号')
 elif body.get('selections'):
  root=Path(str(body.get('folder',''))).resolve();warnings=[];groups=[]
  if not root.is_relative_to(Path('D:/AutoTaobao').resolve()):raise ValueError('目录需在工作区内')
  for i,selection in enumerate(body['selections']):
   if not 1<=len(selection)<=18:raise ValueError('每篇请选择1至18张图片')
   files=[]
   for mid in selection:
    source=app.media_path(mid);record=app.media_record(mid)
    if record['ext'] not in IMAGES:raise ValueError('仅支持图片')
    files.append({'path':str(source),'hash':hashlib.sha256(source.read_bytes()).hexdigest()})
   groups.append({'name':root.name+f' 选图{i+1}','files':files,'context':''})
  if len(groups)>100:raise ValueError('最多100篇')
 else:root,groups,warnings=scan(str(body.get('folder','')))
 selected=body.get('accounts',[]);known={a['name'] for a in app.all_accounts()}
 if not selected or any(a not in known for a in selected):raise ValueError('请选择有效账号')
 selected=list(dict.fromkeys(selected));limit=int(body.get('daily_limit',2))
 if not 1<=limit<=10:raise ValueError('每日每账号篇数需为1–10')
 times=[v.strip() for v in str(body.get('times','12:00,19:00')).split(',')]
 if not times or len(times)>10 or any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',t) for t in times):raise ValueError('时段使用24小时制，例如12:00,19:00')
 times=sorted(set(times));limit=min(limit,len(times))
 p={'id':uuid.uuid4().hex,'status':'待生成','folder':str(root),'groups':groups,'warnings':warnings,'notes':[],'accounts':selected,'topics':body.get('topics',{}),'daily_limit':limit,'times':times,'brief':str(body.get('brief',''))[:6000],'created':app.now(),'error':''}
 # Only count real calls for notes; no automatic retries.
 if allocation_result:p['allocation']=allocation_result
 if body.get('daily_request'):p['daily_request']=body['daily_request']
 p['mode']=body.get('mode','scheduled')
 p['calls']=len(groups)
 with app.connect() as db:
  existing=db.execute("SELECT payload FROM jobs WHERE kind='publish' AND status!='已取消'").fetchall()
  fingerprints=set()
  for row in existing:
   for mid in json.loads(row['payload']).get('media',[]):
    try:fingerprints.add(hashlib.sha256(app.media_path(mid).read_bytes()).hexdigest())
    except (ValueError,OSError):pass
  reused=sum(f['hash'] in fingerprints for group in groups for f in group['files'])
  if reused:p['warnings'].append(f'本批有{reused}张图片曾出现在历史或排期任务中；允许复用素材，请核对文案与账号，避免重复发布同一笔记。')
 save(p);return p

def generate(pid,app):
 with LOCK:
  p=read(pid)
  if p['status'] not in ('待生成','生成失败','生成中断') or len(p['notes'])>=len(p['groups']):raise ValueError('计划已生成或正在处理，请勿重复调用')
  p['status']='生成中';p['error']='';save(p)
 threading.Thread(target=build,args=(pid,app),daemon=True).start()
 return p

def build(pid,app):
 p=read(pid)
 try:
  loads={a:0 for a in p['accounts']};occupied=set();now=datetime.now(TZ)
  with app.connect() as db:
   for row in db.execute("SELECT account,created,payload,status FROM jobs WHERE kind='publish' AND status!='已取消'"):
    if row['account'] not in loads:continue
    payload=json.loads(row['payload']);date=datetime.fromisoformat(payload.get('_due',row['created'])).astimezone(TZ)
    occupied.add((row['account'],date.date().isoformat(),date.strftime('%H:%M')))
  for existing_note in p['notes']:
   loads[existing_note['account']]+=1
   date=datetime.fromisoformat(existing_note['due'])
   occupied.add((existing_note['account'],date.date().isoformat(),date.strftime('%H:%M')))
  for group in p['groups'][len(p['notes']):]:
   topic=group['name']+' '+group['context']+' '+p['brief']
   def score(a):
    words=[w for w in re.split(r'[,，、\s]+',str(p['topics'].get(a,''))) if w]
    match=sum(w.lower() in topic.lower() for w in words)
    return (match,-loads[a],-p['accounts'].index(a))
   account=group.get('account') or max(p['accounts'],key=score)
   if account not in p['accounts']:raise ValueError('分配账号已变化，请重新整理计划')
   chosen=None
   for day in range(366):
    date=(now+timedelta(days=day)).date();daykey=date.isoformat()
    if sum(1 for a,d,t in occupied if a==account and d==daykey)>=p['daily_limit']:continue
    for slot in p['times']:
     hh,mm=map(int,slot.split(':'));candidate=datetime(date.year,date.month,date.day,hh,mm,tzinfo=TZ)+timedelta(minutes=p['accounts'].index(account)*10)
     if candidate<=now+timedelta(minutes=30):continue
     if (account,daykey,candidate.strftime('%H:%M')) not in occupied:chosen=candidate;break
    if chosen:break
   if chosen is None:raise ValueError('未来一年没有可用排期，请调整设置')
   context='目录主题：'+group['name']+'\n用户补充：'+p['brief']+'\n目录说明：'+group['context']+'\n账号定位：'+str(p['topics'].get(account,''))+'\n结合本篇附图的可见细节写作，不从文件名推断材质、价格、人物身份或效果。'
   context+='\n本篇独立创作角度：'+group.get('angle','按本篇真实信息写作')
   if p.get('allocation'):
    context+='\n只围绕本篇分配的图片说明写作，不把其他账号素材描述挪到本篇；不编造购买或使用经历。'
    context+='\n本批已写标题（本篇换观察角度与叙述结构，不能仅替换同义词）：'+'；'.join(n['draft']['title'] for n in p['notes'])[:1800]
   result=writer.generate({'brief':context,'note_type':'种草','audience':p['topics'].get(account,'')}, image_paths=[f['path'] for f in group['files']])
   if p.get('allocation') and any(n['draft']['title']==result['titles'][0] for n in p['notes']):
    p['warnings'].append('第'+str(len(p['notes'])+1)+'篇标题与本批其他笔记相同，请在预览中手动修改。')
   media=[]
   for f in group['files']:
    source=Path(f['path'])
    if hashlib.sha256(source.read_bytes()).hexdigest()!=f['hash']:raise ValueError('素材已变化，请重新生成计划')
    mid=uuid.uuid4().hex;ext=source.suffix.lower();shutil.copyfile(source,app.DATA/'media'/(mid+ext))
    with app.connect() as db:db.execute('INSERT INTO media VALUES(?,?,?,?)',(mid,source.name,ext,source.stat().st_size))
    media.append(mid)
   body=content_text.normalize(result['content'])
   draft={'title':result['titles'][0],'content':body+'\n\n'+' '.join('#'+t for t in result['tags']),'type':'image','media':media,'accounts':[account]}
   app.validate_draft(draft,True)
   p['notes'].append({'group':group['name'],'account':account,'due':chosen.isoformat(),'draft':draft,'angle':group.get('angle',''),'reason':('按独占预览固定账号，每账号只用分配到的素材' if group.get('account') else '定位关键词匹配优先，再按本批任务量平衡；使用自选时段，不是平台权重公式')})
   loads[account]+=1;occupied.add((account,chosen.date().isoformat(),chosen.strftime('%H:%M')));save(p)
  p['status']='待确认';p['error']='';save(p)
 except Exception as exc:p['status']='生成失败';p['error']=str(exc);save(p)

def confirm(pid,app,options=None):
 with LOCK:
  p=read(pid);options=options or {}
  if p['status'] not in ('待确认','部分账号待确认'):raise ValueError('只能确认尚未全部执行的计划')
  only=options.get('account_only')
  if only and (not p.get('allocation') or only not in p['accounts']):raise ValueError('逐账号提交仅支持本独占计划中的账号')
  allocation.validate_notes(p,app)
  job_ids=list(p.get('jobs') or [None]*len(p['notes']))
  targets=[(i,n) for i,n in enumerate(p['notes']) if not job_ids[i] and (not only or n['account']==only)]
  if not targets:raise ValueError('此账号已确认或没有分到素材，请勿重复提交')
  now=datetime.now(TZ)
  for i,n in targets:
   if n.get('media_review_required'):raise ValueError('换图后请核对标题正文，并点击已核对图文后再发布')
   if p.get('mode')!='immediate' and datetime.fromisoformat(n['due'])<=now:raise ValueError('计划时间已过，请新建排期')
   app.validate_draft(n['draft'],True)
  ids=[]
  with app.connect() as db:
   db.execute('BEGIN IMMEDIATE')
   existing=db.execute("SELECT payload,status FROM jobs WHERE json_extract(payload,'$._plan')=?",(pid,)).fetchall()
   indices={json.loads(row['payload']).get('_plan_index') for row in existing if row['status']!='已取消' or p.get('media_revision',0)<=json.loads(row['payload']).get('_media_revision',0)}
   if None in indices or any(i in indices for i,n in targets):raise ValueError('此账号或计划已创建发布任务，不可重复确认')
   requested=set(options.get('cancel_ids',[]))
   if requested:
    review=review_plan(pid,app);selected_indices={i for i,n in targets}
    allowed={job['id'] for item in review['notes'] if item['index'] in selected_indices for job in item['tasks']}
    if not requested<=allowed:raise ValueError('只能取消本次所提交账号相关的旧任务')
    for jid in requested:
     changed=db.execute("UPDATE jobs SET status='已取消',updated=?,message='用户选择取消原任务后重新发布' WHERE id=? AND status IN ('排队中','已排期')",(app.now(),jid))
     if changed.rowcount!=1:raise ValueError('原任务状态已变化，未取消也未新建，请刷新记录')
   for i,n in targets:
    jid=uuid.uuid4().hex;payload={**n['draft'],'_plan':pid,'_plan_index':i,'_media_revision':p.get('media_revision',0)}
    if p.get('mode')!='immediate':payload['_due']=n['due']
    db.execute('INSERT INTO jobs(id,kind,account,status,payload,created,updated,message) VALUES(?,?,?,?,?,?,?,?)',(jid,'publish',n['account'],'排队中' if p.get('mode')=='immediate' else '已排期',json.dumps(payload,ensure_ascii=False),app.now(),app.now(),'计划发布时间：'+n['due']))
    job_ids[i]=jid;ids.append(jid)
  p['status']=('已加入即时队列' if p.get('mode')=='immediate' else '已排期') if all(job_ids) else '部分账号待确认'
  p['jobs']=job_ids;save(p)
  if p.get('mode')=='immediate':
   for jid in ids:app.JOBS.put(jid)
  return p

def scheduler(app):
 while True:
  time.sleep(10)
  try:
   now=datetime.now(TZ)
   with app.LOCK,app.connect() as db:
    rows=db.execute("SELECT id,payload FROM jobs WHERE status='已排期'").fetchall()
    for row in rows:
     due=datetime.fromisoformat(json.loads(row['payload'])['_due'])
     if due>now:continue
     if now-due>timedelta(minutes=15):db.execute("UPDATE jobs SET status='待核实',message='错过排期超过15分钟，未补发',updated=? WHERE id=?",(app.now(),row['id']));continue
     claimed=db.execute("UPDATE jobs SET status='排队中',updated=? WHERE id=? AND status='已排期'",(app.now(),row['id']));
     if claimed.rowcount:app.JOBS.put(row['id'])
  except Exception:pass
def recover():
 for file in BASE.glob('*.json'):
  try:
   p=read(file.stem)
   if p['status']=='生成中':
    p['status']='生成中断';p['error']='生成中断，已保留结果，未自动重试或发布';save(p)
  except (ValueError,OSError):pass
def catalog(folder,app):
 root=Path(folder).resolve()
 if not root.is_relative_to(Path('D:/AutoTaobao').resolve()) or not root.is_dir():raise ValueError('请选择工作区内目录')
 files=sorted([f for f in root.rglob('*') if f.is_file() and f.suffix.lower() in IMAGES],key=lambda f:str(f))
 if len(files)>500:raise ValueError('单次选图最多500张，请选择更小的目录')
 result=[]
 for f in files:
  if not f.resolve().is_relative_to(root) or f.stat().st_size>32*1024*1024:continue
  mid=uuid.uuid4().hex;ext=f.suffix.lower();shutil.copyfile(f,app.DATA/'media'/(mid+ext))
  with app.connect() as db:db.execute('INSERT INTO media VALUES(?,?,?,?)',(mid,f.name,ext,f.stat().st_size))
  result.append({'id':mid,'name':str(f.relative_to(root))})
 return {'files':result}

def usage_info(media_ids,app):
 if not isinstance(media_ids,list) or len(media_ids)>500:raise ValueError('最多查询500张素材')
 cache={}
 def digest(mid):
  if mid not in cache:
   try:cache[mid]=hashlib.sha256(app.media_path(mid).read_bytes()).hexdigest()
   except (ValueError,OSError):cache[mid]=None
  return cache[mid]
 targets={m:digest(m) for m in media_ids};wanted={h for h in targets.values() if h}
 found={m:[] for m in media_ids};names={a['name']:a.get('alias',a['name']) for a in app.accounts.list_accounts()}
 with app.connect() as db:rows=db.execute("SELECT * FROM jobs WHERE kind='publish' AND status!='已补发' ORDER BY created DESC,rowid DESC").fetchall()
 for row in rows:
  payload=json.loads(row['payload']);hashes=[digest(m) for m in payload.get('media',[])];overlap=set(hashes)&wanted
  if not overlap:continue
  link=re.search(r'https://www\.xiaohongshu\.com/explore/[a-zA-Z0-9]+',row['message'])
  task={'id':row['id'],'account':row['account'],'alias':names.get(row['account'],row['account']),'title':payload.get('title','未命名'),'status':row['status'],'created':row['created'],'due':payload.get('_due'),'message':row['message'],'media':payload.get('media',[]),'link':link.group(0) if link else None,'_hashes':hashes,'_content':payload.get('content','')}
  for mid,h in targets.items():
   if h in overlap:found[mid].append(task)
 return found

def review_plan(pid,app):
 plan=read(pid);ids=list(dict.fromkeys(m for n in plan['notes'] for m in n['draft']['media']));usage=usage_info(ids,app);result=[]
 for index,n in enumerate(plan['notes']):
  reused=[mid for mid in n['draft']['media'] if usage.get(mid)];tasks={job['id']:job for mid in reused for job in usage[mid]};exact=[]
  hashes=[hashlib.sha256(app.media_path(m).read_bytes()).hexdigest() for m in n['draft']['media']]
  for job in tasks.values():
   if job['account']==n['account'] and job['title'].strip()==n['draft']['title'].strip() and job['_content'].strip()==n['draft']['content'].strip() and hashes==job['_hashes']:exact.append(job['id'])
  clean=[{k:v for k,v in job.items() if not k.startswith('_')} for job in tasks.values()]
  result.append({'index':index,'reused':len(reused),'same_account':sum(any(j['account']==n['account'] for j in usage[m]) for m in reused),'total':len(n['draft']['media']),'tasks':clean,'exact':exact})
 return {'notes':result,'notice':'只追踪工作台保存的任务与完全相同的图片；已提交不等于审核通过，失败或待核实不算已发布。'}
