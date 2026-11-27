"""Daily publication ledger and explicit, non-publishing quota handoff."""
from datetime import datetime,timedelta,timezone
from collections import Counter
import json,re
import allocation
TZ=timezone(timedelta(hours=8))

def moment(value):
    d=datetime.fromisoformat(value)
    return (d if d.tzinfo else d.replace(tzinfo=TZ)).astimezone(TZ)

def init(db,runs):
    db.execute('CREATE TABLE IF NOT EXISTS publication_events(job_id TEXT PRIMARY KEY,account TEXT NOT NULL,published_at TEXT NOT NULL,note_key TEXT NOT NULL,source TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS daily_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    # Only reconstruct from explicit success evidence and a matching success-save time.
    for row in db.execute("SELECT j.* FROM jobs j LEFT JOIN publication_events e ON e.job_id=j.id WHERE e.job_id IS NULL AND j.kind='publish' AND j.status='已提交'").fetchall():
        log=runs/row['id']/'output.log'
        try:
            text=log.read_text('utf-8',errors='replace');stamp=moment(row['updated']);ended=datetime.fromtimestamp(log.stat().st_mtime,TZ)
            if 'PUBLISH_STATUS: PUBLISHED' in text and -1 <= (stamp-ended).total_seconds() <= 120 and stamp.date()==ended.date():
                record(db,row['id'],stamp.isoformat(),row['message'],'legacy_receipt_saved')
        except (OSError,ValueError):pass

def record(db,jid,stamp,message,source='success_receipt'):
    row=db.execute('SELECT kind,account FROM jobs WHERE id=?',(jid,)).fetchone()
    if not row or row['kind']!='publish':return
    note=re.search(r'/(?:explore|item)/([0-9a-fA-F]{24})(?:\b|[/?])',message)
    key='note:'+note.group(1).lower() if note else 'job:'+jid
    db.execute('INSERT OR IGNORE INTO publication_events VALUES(?,?,?,?,?)',(jid,row['account'],stamp,key,source))

def target(db):
    row=db.execute("SELECT value FROM daily_settings WHERE key='goal'").fetchone()
    return int(row[0]) if row and row[0] in ('3','4') else 3

def set_target(db,value):
    if type(value) is not int or value not in (3,4):raise ValueError('每日目标只支持3篇或4篇')
    db.execute("INSERT INTO daily_settings VALUES('goal',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(value),))

def summary(db,accounts,clock=None):
    now=(clock or datetime.now(TZ)).astimezone(TZ);day=now.date().isoformat();g=target(db)
    successful={};unknown_history=Counter();first={}
    for row in db.execute('SELECT * FROM publication_events'):
        try:
            stamp=moment(row['published_at']);key=(row['account'],row['note_key'])
            if key not in first or stamp<first[key]:first[key]=stamp
        except ValueError:pass
    for (account,note),stamp in first.items():
        if stamp.date().isoformat()==day:successful.setdefault(account,set()).add(note)
    pending=Counter();uncertain=Counter();failed=Counter()
    for row in db.execute("SELECT j.* FROM jobs j WHERE j.kind='publish'"):
        a=row['account'];status=row['status']
        try:
            payload=json.loads(row['payload']);due=moment(payload['_due']) if payload.get('_due') else None
            if status in ('已排期','排队中','执行中'):
                if due and due.date()==now.date() and (status!='已排期' or due>=now-timedelta(minutes=15)):pending[a]+=1
                elif not due and status in ('排队中','执行中'):pending[a]+=1
            today=(due or moment(row['updated'])).date()==now.date()
            if status=='待核实' and today:uncertain[a]+=1
            if status=='失败' and today:failed[a]+=1
            if status=='已提交' and today and not db.execute('SELECT 1 FROM publication_events WHERE job_id=?',(row['id'],)).fetchone():unknown_history[a]+=1
        except (ValueError,TypeError,KeyError):pass
    rows=[]
    for a in accounts:
        name=a['name'];count=len(successful.get(name,set()));gap=max(0,g-count)
        ready=a.get('browser_ready',False) and a.get('status')=='已登录'
        rows.append({'account':name,'alias':a.get('alias') or name,'count':count,'pending':pending[name],'uncertain':uncertain[name],'failed':failed[name],'unverified_history':unknown_history[name],'gap':gap,'prepare':max(0,g-count-pending[name]),'ready':bool(ready)})
    rows.sort(key=lambda a:(a['gap']==0,-a['gap'],a['alias']))
    return {'date':day,'goal':g,'rows':rows,'published':sum(a['count'] for a in rows),'achieved':sum(a['gap']==0 for a in rows),'gap':sum(a['gap'] for a in rows),'pending':sum(a['pending'] for a in rows),'prepare':sum(a['prepare'] for a in rows if a['ready'] and not a['uncertain'] and not a['unverified_history']),'unverified_history':sum(a['unverified_history'] for a in rows)}

def quotas(request,app,db=None):
    if not isinstance(request,dict) or not isinstance(request.get('accounts'),list):raise ValueError('今日补齐参数无效')
    if db is None:
        with app.connect() as db:return quotas(request,app,db)
    s=summary(db,app.all_accounts())
    if request.get('date')!=s['date']:raise ValueError('已跨日，请返回今日任务重新选择')
    if request.get('goal')!=s['goal']:raise ValueError('每日目标已变化，请重新选择缺口')
    names=request['accounts'];known={a['account']:a for a in s['rows']}
    if not names or len(names)!=len(set(names)) or any(a not in known for a in names):raise ValueError('请选择有效且不重复的账号')
    extra=request.get('extra') is True
    if extra and (len(names)!=1 or s['goal']!=3):raise ValueError('加餐仅支持3篇目标下的单个账号')
    q={}
    for name in names:
        a=known[name]
        if not a['ready']:raise ValueError(a['alias']+'需先连接账号')
        if a['uncertain'] or a['unverified_history']:raise ValueError(a['alias']+'有待核实记录，请先核实，避免重复发')
        n=max(0,(4 if extra else s['goal'])-a['count']-a['pending'])
        if extra and a['count']<3:raise ValueError('先完成每日3篇目标后再加餐')
        if n<=0:raise ValueError(a['alias']+'今日已有足够成功或待发笔记，请刷新进度')
        q[name]=n
    return q

def allocate(body,app):
    # Compatibility endpoint: progress metadata never gates distribution.
    return allocation.allocate(body,app)


def validate_confirm(plan,targets,app,db):
    # Daily goals are statistics only. Normal draft/idempotency checks live in batch.
    return
