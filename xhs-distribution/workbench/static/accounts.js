function isActualAccount(r){return r.logged_in===true&&Boolean(r.identity?.trim()&&r.user_id?.trim())}
// One account card = one isolated session, identified by immutable Xiaohongshu user ID.
card=function(a){return `<div class="account"><div class="account-head"><span class="avatar">${esc((a.alias||a.name).slice(0,1))}</span><div style="min-width:0;flex:1"><h3>${esc(a.alias||a.name)}</h3><div class="small">${a.mcp_user_id?"小红书昵称："+esc(a.browser_identity||'待更新'):'请登录连接真实账号'}</div></div>${badge(a.browser_ready?a.status:'待登录')}</div>${a.mcp_user_id?`<div class="small" style="overflow-wrap:anywhere">小红书ID：${esc(a.mcp_user_id)}</div>`:''}<div class="small">上次检查：${stamp(a.checked)}</div><div class="account-footer"><button class="btn primary" data-browser-open="${esc(a.name)}">${a.browser_ready?'管理登录':'登录账号'}</button><button class="btn quiet" data-delete-account="${esc(a.name)}">删除</button></div></div>`};
let accountDialogActive=null;
async function connectAccount(name){
 if(accountDialogActive)throw Error('请先关闭当前账号的登录窗口');
 const d=document.createElement('dialog');d.id='mcpAccountDialog';
 d.innerHTML=`<h2>连接 ${esc(alias(name))}</h2><p class="small">用对应的小红书账号扫码，并在手机上确认。连接后自动关闭。</p><div id="accountConnectMessage" class="note" style="margin:18px 0" role="status">正在准备二维码…</div><img id="accountQr" alt="小红书登录二维码" hidden style="width:240px;height:240px;object-fit:contain;margin:auto"><div class="row" style="justify-content:flex-end;margin-top:20px"><button class="btn" id="accountReconnect" hidden>刷新二维码</button><button class="btn" id="accountConnectClose">关闭</button></div>`;
 d.dataset.account=name;document.body.append(d);d.showModal();accountDialogActive=d;const openedAt=Date.now();
 let stopped=false,timer=null,generation=0,probing=null,expires=0,errors=0;
 return await new Promise(resolve=>{
  const message=(text,bad=false)=>{const e=d.querySelector('#accountConnectMessage');e.textContent=text;e.style.color=bad?'#d63e55':''};
  const finish=async success=>{if(stopped)return;stopped=true;generation++;clearTimeout(timer);d.close();d.remove();accountDialogActive=null;try{await refresh()}finally{resolve(success)}};
  const probe=async version=>{if(stopped||generation!==version||probing===version)return;probing=version;try{
   const r=await api('/api/browser-status',{account:name,auto_connect:true});if(stopped||generation!==version)return;errors=0;
   if(r.verified){message('连接成功：'+r.identity);toast('已连接 '+r.identity);await finish(true);return}
   if(r.conflict_owner||r.status==='身份不符'){message(r.conflict_owner?'此账号已连接到「'+r.conflict_owner+'」，请改用另一个小红书账号扫码':'当前账号与原来连接的账号不同，请扫码登录原账号',true);d.querySelector('#accountReconnect').hidden=false;return}
   if(r.verification_required){const img=d.querySelector('#accountQr');if(r.qr){if(img.src!==r.qr)img.src=r.qr;img.hidden=false;img.style.display='block'}message('已进入身份安全验证，请用已登录目标账号的小红书App扫描当前二维码并确认');d.querySelector('#accountReconnect').hidden=false;timer=setTimeout(()=>probe(version),1800);return}
   if(r.qr_expired||expires&&Date.now()/1000>expires){d.querySelector('#accountQr').hidden=true;d.querySelector('#accountQr').style.display='none';message('当前二维码需更新，请点击刷新二维码后再扫',true);d.querySelector('#accountReconnect').hidden=false;timer=setTimeout(()=>probe(version),2500);return}
   // Keep this session QR stable; polling must not replace it with another browser page QR.
   message(isActualAccount(r)?'正在保存账号，完成后自动连接…':r.logged_in?'正在读取账号信息…':'等待扫码，请在手机上完成登录确认');
   timer=setTimeout(()=>probe(version),1800);
  }catch(e){if(!stopped&&version===generation){errors++;message(errors<3?'连接暂未完成，正在重试…':'连接暂未完成：'+e.message,errors>=3);timer=setTimeout(()=>probe(version),Math.min(10000,3500+errors*500));if(errors>=3)d.querySelector('#accountReconnect').hidden=false}}
  finally{if(probing===version)probing=null}};
  const load=async reset=>{const version=++generation;clearTimeout(timer);errors=0;d.querySelector('#accountReconnect').hidden=true;d.querySelector('#accountQr').hidden=true;message('正在准备二维码…');try{
   if(!reset&&state.accounts.some(a=>a.name===name&&a.mcp_user_id)){message('正在恢复已连接账号…');const existing=await api('/api/browser-status',{account:name,auto_connect:true});if(stopped||generation!==version)return;if(existing.verified){toast('已连接 '+existing.identity);await finish(true);return}}
   
   const r=await api('/api/browser-open',{account:name,refresh:reset===true});if(stopped||generation!==version)return;
   expires=r.expires_at||Date.now()/1000+90;if(r.qr){const img=d.querySelector('#accountQr');img.src=r.qr;img.hidden=false;img.style.display='block'}
   await probe(version);
  }catch(e){if(!stopped){message(e.message,true);d.querySelector('#accountReconnect').hidden=false}}};
  d.querySelector('#accountReconnect').onclick=()=>load(true);d.querySelector('#accountConnectClose').onclick=()=>finish(false);d.oncancel=e=>{e.preventDefault();finish(false)};d.addEventListener('account-connected',()=>finish(true));load(false);
 });
}
async function ensureAccountsReady(names,onProgress=()=>{}){const identities=[];for(const account of [...new Set(names)]){let a=state.accounts.find(a=>a.name===account);if(!a?.mcp_user_id){onProgress('首次连接 '+alias(account)+'…');if(!await connectAccount(account))throw Error('已取消账号连接，内容已保留');a=state.accounts.find(a=>a.name===account)}if(!a?.mcp_user_id)throw Error('请先连接目标账号');identities.push(a.browser_identity||alias(account))}return identities}

document.addEventListener('click',e=>{const b=e.target.closest('[data-browser-open]');if(!b)return;guard(async()=>{b.disabled=true;try{await connectAccount(b.dataset.browserOpen)}finally{b.disabled=false}})});

document.addEventListener('click',e=>{const b=e.target.closest('[data-creator-check]');if(!b)return;guard(async()=>{b.disabled=true;b.textContent='正在检查发布就绪…';try{const r=await api('/api/creator-check',{account:b.dataset.creatorCheck});b.textContent=r.ready?'发布环境已就绪':'发布环境未就绪';toast(r.ready?'创作者中心检查通过，尚未发布。可沿用内容创建新任务。':'创作者中心未就绪，请查看具体原因')}finally{b.disabled=false}})});

const renderWithLoginSync=render;render=function(){renderWithLoginSync();const d=accountDialogActive;if(!d?.open||d.dataset.mode==='sms')return;const a=state.accounts.find(a=>a.name===d.dataset.account);if(a?.status==='已登录'&&a.mcp_user_id&&Date.now()-Date.parse(a.checked)<15000)d.dispatchEvent(new Event('account-connected'))};
