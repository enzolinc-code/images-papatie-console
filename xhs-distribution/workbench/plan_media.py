"""仅更新已选素材的分配顺序，不生成文案、不发布。"""
from copy import deepcopy
import allocation
import batch


def editable(plan, index, app):
    jid=(plan.get('jobs') or [None]*len(plan.get('notes',[])))[index]
    if not jid:return True
    with app.connect() as db:row=db.execute('SELECT status FROM jobs WHERE id=?',(jid,)).fetchone()
    return bool(row and row['status']=='已取消')


def update(body, app):
    with batch.LOCK:
        plan=batch.read(body.get('id',''))
        if not plan.get('allocation'):raise ValueError('此计划没有独占分配，请在笔记编辑区调整')
        if plan['status']=='生成中':raise ValueError('正在生成文案，请完成后再调整')
        if type(body.get('expected_revision')) is not int or body['expected_revision']!=plan.get('media_revision',0):
            raise ValueError('图片顺序已变化，请刷新计划后重试')
        old=plan['allocation'];rows=body.get('assignments')
        if not isinstance(rows,list) or len(rows)!=len(old['rows']) or {r.get('account') for r in rows if isinstance(r,dict)}!={r['account'] for r in old['rows']}:
            raise ValueError('分配账号不一致，请重新读取计划')
        config={'accounts':plan['accounts'],'media':[f['id'] for f in old['files']],
                'per_account':old['per_account'],'strategy':'manual','assignments':rows,
                'image_tags':{f['id']:f.get('description','') for f in old['files']}}
        new=allocation.allocate(config,app)
        old_rows={r['account']:r for r in old['rows']};new_rows={r['account']:r for r in new['rows']}
        changed={a for a in old_rows if old_rows[a]['media']!=new_rows[a]['media']}
        if not changed:return plan
        groups={g['account']:i for i,g in enumerate(plan['groups'])}
        if plan.get('notes') and any(bool(old_rows[a]['media'])!=bool(new_rows[a]['media']) for a in changed):
            raise ValueError('已有文案时每篇至少保留一张，新增或移除整篇请重新整理计划')
        for account in changed:
            i=groups.get(account)
            if i is not None and i<len(plan['notes']):
                if not editable(plan,i,app):raise ValueError('已有发布任务的图片已锁定；请先取消未执行任务或新建计划')
                if plan['notes'][i]['account']!=account:raise ValueError('目标账号已改派，请先重新整理分配计划')
        details={f['id']:f for f in new['files']}
        # 还没生成文案时允许自由分配；生成后保持篇目索引和文字不变。
        if not plan.get('notes'):
            template=plan['groups'][0] if plan['groups'] else {'name':'独立分发','context':''}
            plan['groups']=[{**deepcopy(template),'account':r['account'],'source_ids':r['media'],
                            'files':[{'path':str(app.media_path(mid)),'hash':details[mid]['hash']} for mid in r['media']],
                            'angle':r['angle'],'context':'；'.join(details[mid].get('description','') for mid in r['media'] if details[mid].get('description'))} for r in new['rows'] if r['media']]
            plan['calls']=len(plan['groups'])
        else:
            for account in changed:
                i=groups[account];row=new_rows[account];group=plan['groups'][i]
                group.update(source_ids=list(row['media']),angle=row['angle'],context='；'.join(details[mid].get('description','') for mid in row['media'] if details[mid].get('description')),files=[{'path':str(app.media_path(mid)),'hash':details[mid]['hash']} for mid in row['media']])
                if i<len(plan['notes']):
                    note=plan['notes'][i]
                    baseline=note.setdefault('media_review_baseline',sorted(old_rows[account]['media']))
                    note['draft']['media']=list(row['media'])
                    note['media_review_required']=set(row['media'])!=set(baseline)
                    if plan.get('jobs') and plan['jobs'][i]:plan['jobs'][i]=None
        plan['allocation']=new;plan['media_revision']=plan.get('media_revision',0)+1
        if plan.get('notes') and plan['status'] in ('已排期','已加入即时队列','部分账号待确认'):
            plan['status']='部分账号待确认' if any(plan.get('jobs',[])) else '待确认'
        batch.save(plan)
        return plan


def reviewed(body, app):
    with batch.LOCK:
        p=batch.read(body.get('id',''))
        if type(body.get('expected_revision')) is not int or body['expected_revision']!=p.get('media_revision',0):raise ValueError('图片已变化，请重新核对')
        if p['status']=='生成中':raise ValueError('正在生成，请完成后再核对')
        i=body.get('index')
        if type(i) is not int or not 0<=i<len(p['notes']):raise ValueError('篇目标识无效')
        if body.get('confirmed') is not True:raise ValueError('请先核对换图后的标题和正文')
        if not editable(p,i,app):raise ValueError('此篇已有发布任务，不能修改')
        n=p['notes'][i];row=next(r for r in p['allocation']['rows'] if r['account']==n['account'])
        n['media_review_required']=False;n['media_review_baseline']=sorted(row['media']);batch.save(p)
        return p
