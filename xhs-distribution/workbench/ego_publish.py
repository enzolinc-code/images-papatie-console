"""Ego-only publishing adapter. Never launches Chrome or silently switches identities."""
import sys,json,pathlib,subprocess,shutil,os
run=pathlib.Path(sys.argv[1]);body=json.loads((run/'ego-input.json').read_text(encoding='utf-8'))
source='const job='+json.dumps(body,ensure_ascii=False)+';\n'+r'''
const t=await taskSpace('xhs-job-'+job.id,{profileId:job.profile_id}),p=t.page('p1');
await p.goto('https://creator.xiaohongshu.com');
await p.waitForFunction(()=>document.body.innerText.includes('创作服务平台'));
const header=await p.evaluate(()=>document.body.innerText.split('发布笔记')[0]);
if(!header.split(/\n/).map(s=>s.trim()).includes(job.identity)){await t.handOff();throw Error('EGO_ACCOUNT_REQUIRED: 请在Ego登录目标账号 '+job.identity+'，当前身份不符，未发布')}
await p.goto('https://creator.xiaohongshu.com/publish/publish?source=official');
await p.waitForFunction(()=>document.body.innerText.includes('上传图文'));
await p.evaluate(()=>{let es=[...document.querySelectorAll('span')].filter(e=>e.textContent.trim()==='上传图文');let e=es.find(e=>e.getBoundingClientRect().width);if(!e)throw Error('上传图文入口缺失');e.click()});
await p.waitForSelector('input[type=file][accept=".jpg,.jpeg,.png,.webp"]');
await p.setInputFiles('input[type=file][accept=".jpg,.jpeg,.png,.webp"] >> nth=0',job.files);
await p.waitForFunction(n=>document.querySelectorAll('.img-list img').length===n,job.files.length);
await p.fill('input[placeholder="填写标题会有更多赞哦"]',job.title);
await p.fill('div.tiptap.ProseMirror',job.content);
const scheduled=await p.evaluate(()=>{let e=[...document.querySelectorAll('*')].find(e=>e.children.length===0&&e.textContent.trim()==='定时发布');let a=e;while(a&&!a.querySelector('input[type=checkbox]'))a=a.parentElement;return a?.querySelector('input[type=checkbox]')?.checked});
if(scheduled!==false){await t.handOff();throw Error('Ego页面定时状态未确认关闭，未提交')}
if(job.preview){console.log('FILL_STATUS: READY_TO_PUBLISH');await t.finish({keep:['p1']})}
else{
 await p.click('loc=role:button[name="发布"]');
 await p.waitForFunction(()=>location.pathname.includes('/success')&&document.body.innerText.includes('发布成功'));
 console.log('PUBLISH_STATUS: PUBLISHED');await t.finish({keep:['p1']});
}
'''
script=run/'ego-publish.mjs';script.write_text(source,encoding='utf-8')
cli=shutil.which('ego-browser')
if not cli:raise SystemExit('找不到Ego浏览器命令，未调用Chrome')
env=os.environ.copy();env['LOCALAPPDATA']=str(pathlib.Path.home()/'AppData'/'Local')
result=subprocess.run([cli,'nodejs','-e',f"await import('{script.as_uri()}')"],stdout=sys.stdout,stderr=sys.stderr,timeout=900,env=env)
sys.exit(result.returncode)