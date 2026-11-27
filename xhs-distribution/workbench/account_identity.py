"""Stable identity decisions, independent of display names and browser windows."""
def check(records,name,actual,confirm=False):
    info=records[name]
    actual=dict(actual)
    if not actual.get('logged_in'):
        actual.update(identity='',user_id='')
    uid=str(actual.get('user_id','')).strip()
    logged=bool(actual.get('logged_in'))
    owner=next((a.get('alias',n) for n,a in records.items() if n!=name and uid and a.get('mcp_user_id')==uid),None)
    saved=info.get('mcp_user_id')
    if confirm:
        if not logged or not uid:raise ValueError('未读取到真实小红书用户ID，请扫码后重试')
        if owner:raise ValueError('此小红书账号已属于「'+owner+'」。请为当前卡片扫码另一个账号')
        if saved and saved!=uid:raise ValueError('用户ID不符，请登录原账号；更换账号需要单独确认')
        info.update(mcp_user_id=uid,browser_identity=actual.get('identity') or uid,account_engine='mcp')
        saved=uid
    verified=bool(logged and uid and saved==uid and not owner)
    status='已登录' if verified else '账号重复' if owner else '身份不符' if saved and uid and saved!=uid else '待确认账号' if logged and uid else '识别未完成' if logged else '待扫码'
    return {**actual,'verified':verified,'conflict_owner':owner,'needs_confirmation':bool(logged and uid and not saved and not owner),'status':status}
