"""Read Ego identity without publishing or launching Chrome."""
import pathlib,time,json,subprocess,shutil,os
ROOT=pathlib.Path(__file__).resolve().parent

def status(profile_id=None):
 cli=shutil.which('ego-browser')
 if not cli:raise ValueError('找不到Ego命令，请启动Ego后重试')
 script=ROOT/'data'/('ego-status-'+str(time.time_ns())+'.mjs')
 options=json.dumps({'profileId':profile_id}) if profile_id else '{}'
 script.write_text("const opts="+options+";const t=await taskSpace('xhs-check-'+Date.now(),opts),p=t.page('p1');await p.goto('https://creator.xiaohongshu.com');await p.waitForFunction(()=>document.body.innerText.includes('发布笔记')&&document.body.innerText.split('发布笔记')[0].replace(/创作服务平台|打开创作助手/g,'').trim().length>0);const header=await p.evaluate(()=>document.body.innerText.split('发布笔记')[0].slice(0,400));console.log('EGO_STATUS:'+JSON.stringify({header}));await t.finish({keep:[]});",encoding='utf-8')
 env=os.environ.copy();env['LOCALAPPDATA']=str(pathlib.Path.home()/'AppData'/'Local')
 try:r=subprocess.run([cli,'nodejs','-e',f"await import('{script.as_uri()}?v={time.time_ns()}')"],capture_output=True,text=True,encoding='utf-8',timeout=65,env=env)
 except (OSError,subprocess.TimeoutExpired):raise ValueError('Ego登录检查超时或无法连接，未发布') from None
 for line in (r.stdout+'\n'+r.stderr).splitlines():
  if r.returncode==0 and line.startswith('EGO_STATUS:'):return json.loads(line.split(':',1)[1])
 (ROOT/'data'/'ego-status-error.log').write_text('exit='+str(r.returncode)+'\n'+r.stderr[-6000:],encoding='utf-8')
 raise ValueError('Ego检查未完成，可能需要你处理登录或浏览器权限提示；未发布')

def profile_action(open_profile=None):
 cli=shutil.which('ego-browser')
 if not cli:raise ValueError('找不到Ego')
 script=ROOT/'data'/('ego-profiles-'+str(time.time_ns())+'.mjs')
 if open_profile:
  js="const profile="+json.dumps(open_profile)+";const t=await taskSpace('xhs-login-'+Date.now(),{profileId:profile});await t.page('p1').goto('https://creator.xiaohongshu.com');console.log('PROFILES_RESULT:'+JSON.stringify({opened:true}));await t.finish({keep:['p1']});"
 else:js="console.log('PROFILES_RESULT:'+JSON.stringify(await profiles()));"
 script.write_text(js,encoding='utf-8');env=os.environ.copy();env['LOCALAPPDATA']=str(pathlib.Path.home()/'AppData'/'Local')
 r=subprocess.run([cli,'nodejs','-e',f"await import('{script.as_uri()}?v={time.time_ns()}')"],capture_output=True,text=True,encoding='utf-8',timeout=45,env=env)
 for line in (r.stdout+'\n'+r.stderr).splitlines():
  if r.returncode==0 and line.startswith('PROFILES_RESULT:'):return json.loads(line.split(':',1)[1])
 raise ValueError('未能连接Ego，请先打开Ego后重试')
