/* Exclusive allocation is batch-local; historic reuse remains a user decision. */
let exclusiveDraft=null,exclusiveDirty=true,exclusiveTags={},exclusiveRestoring=false;
const exclusivePanel=document.createElement('div');
exclusivePanel.className='panel';exclusivePanel.id='exclusiveSettings';
exclusivePanel.innerHTML='<div class="panel-title"><h2>分配方式 · 同批素材不串号</h2></div><div class="panel-body"><div class="allocation-settings"><label>组帖方式<select id="allocationMode" class="field"><option value="exclusive">按账号独占分图（推荐）</option><option value="legacy">自由组帖（原模式）</option></select></label><label class="exclusive-option">每账号图片数<input id="allocationCount" class="field" type="number" min="1" max="18" value="1"></label><label class="exclusive-option">分配方法<select id="allocationStrategy" class="field"><option value="average">平均分配</option><option value="match">按账号定位关键词匹配</option><option value="manual">手动调整</option></select></label></div><p id="allocationHelp" class="small">4张图片配4个账号，即每账号1张；素材不足不复制补齐，剩余素材不自动发布。定位匹配使用文件名和你填写的说明，不识别图片内容。</p></div>';
document.querySelector('#batch .publish-modes').after(exclusivePanel);
const exclusivePreview=document.createElement('div');exclusivePreview.id='exclusivePreview';exclusivePreview.className='panel';
$('batchResult').before(exclusivePreview);
function isExclusive(){return $('allocationMode').value==='exclusive'}
function exclusiveAccounts(){return $$('[data-batch-account]:checked').map(e=>e.dataset.batchAccount)}
function exclusiveImages(){return [...new Set([...chosenGroups.flat(),...selectedImages()])]}
function exclusiveTopics(){const t={};$$('[data-batch-topic]').forEach(e=>t[e.dataset.batchTopic]=e.value);return t}
function exclusiveMutable(){return !batchPlan?.notes?.length}
function exclusiveRemember(){
 if(exclusiveRestoring)return;
 localStorage.setItem('xhs-exclusive-v1',JSON.stringify({mode:$('allocationMode').value,count:$('allocationCount').value,strategy:$('allocationStrategy').value,tags:exclusiveTags,draft:exclusiveDraft,dirty:exclusiveDirty}));
}
function exclusiveInvalidate(){
 localStorage.removeItem('xhs-batch-plan');
 exclusiveDirty=true;exclusiveDraft=null;
 if(batchPlan){if(batchPlan.notes?.length)toast('分配设置已改变，旧计划仍保留；请重新整理新计划');batchPlan=null;$('batchResult').innerHTML=''}
 exclusiveRender();updateBatchSummary();exclusiveRemember();
}
function exclusiveLayout(){
 const active=isExclusive();
 document.querySelectorAll('.exclusive-option').forEach(e=>e.classList.toggle('hide',!active));
 $('addImageGroup').classList.toggle('hide',active);$('imageGroupList').classList.toggle('hide',active);
 exclusivePreview.classList.toggle('hide',!active);exclusiveRender();updateBatchSummary();
}
function exclusiveCaption(mid){return exclusiveDraft?.files.find(f=>f.id===mid)?.name||catalogFiles.find(f=>f.id===mid)?.name||file(mid)?.name||'图片'}
function exclusiveCard(mid,account,editable){
 const history=imageUsage[mid]||[];
 return '<div class="allocation-image" '+(editable?'draggable="true"':'')+' data-allocation-image="'+esc(mid)+'" data-from-account="'+esc(account)+'"><img src="/media/'+esc(mid)+'" alt="'+esc(exclusiveCaption(mid))+'"><small>'+esc(exclusiveCaption(mid))+'</small>'+(history.length?'<span class="allocation-history">有'+history.length+'条使用记录，仅提醒</span>':'')+(editable?'<select class="field" data-allocation-move="'+esc(mid)+'" data-allocation-from="'+esc(account)+'" aria-label="移动图片"><option value="">移动 / 交换到…</option>'+exclusiveDraft.rows.filter(r=>r.account!==account).map(r=>'<option value="'+esc(r.account)+'">'+esc(alias(r.account))+'</option>').join('')+(account!=='__unassigned'?'<option value="__unassigned">移回未分配</option>':'')+'</select>':'')+'</div>';
}
function exclusiveRender(){
 if(!isExclusive()){exclusivePreview.innerHTML='';return}
 if(!exclusiveDraft){exclusivePreview.innerHTML='<div class="panel-body allocation-empty"><b>先预览每个账号分到的图片</b><p class="small">选择素材与账号，点击“分配并预览”。本步不调用模型、不创建发布任务。</p><button id="previewAllocation" class="btn primary">分配并预览（免费）</button></div>';return}
 const editable=exclusiveMutable(),a=exclusiveDraft;
 const missing=a.rows.filter(r=>!r.media.length).length;
 exclusivePreview.innerHTML='<div class="panel-title"><h2>③ 独占分配预览</h2><span class="small">'+a.assigned+'张已分配 · '+a.notes+'篇 · '+missing+'账号未分到 · '+a.leftovers.length+'张剩余</span></div><div class="panel-body"><p class="small">每张图在本批只使用一次。'+(editable?'可拖到账号框，或用下拉菜单移动；目标满额时交换一张。':'分配已存入计划，生成后可在下方逐篇编辑标题正文；如需换图，请重新整理计划。')+'</p>'+a.warnings.map(w=>'<div class="note">'+esc(w)+'</div>').join('')+'<div class="allocation-grid">'+a.rows.map(r=>'<article class="allocation-row" data-allocation-target="'+esc(r.account)+'"><div class="row spread"><h3>'+esc(alias(r.account))+'</h3><span class="tag">'+r.media.length+'/'+(a.daily_request?r.quota:a.per_account)+'张</span></div><div class="allocation-images">'+(r.media.length?r.media.map(m=>exclusiveCard(m,r.account,editable)).join(''):'<p class="allocation-no-media">未分到素材，本批不发布</p>')+'</div><label class="label">本篇角度 / 图片真实说明</label><textarea class="field" rows="3" maxlength="1500" data-allocation-angle="'+esc(r.account)+'" '+(!editable?'readonly':'')+'>'+esc(r.angle)+'</textarea><p class="small">会与账号定位一起交给文字模型，逐篇独立生成。</p></article>').join('')+'</div><section class="allocation-unused" data-allocation-target="__unassigned"><h3>未分配素材 · 不随本批发布</h3><div class="allocation-images">'+(a.leftovers.length?a.leftovers.map(m=>exclusiveCard(m,'__unassigned',editable)).join(''):'<p class="small">所有独立素材均已分配。</p>')+'</div></section>'+(editable?'<button id="reallocate" class="btn">按当前设置重新分配</button>':'')+'</div>';
}
function exclusiveSyncCounts(){
 if(!exclusiveDraft)return;
 const a=exclusiveDraft,used=new Set(a.rows.flatMap(r=>r.media));
 a.leftovers=a.files.filter(f=>!used.has(f.id)).map(f=>f.id);a.assigned=used.size;a.notes=a.daily_request?a.assigned:a.rows.filter(r=>r.media.length).length;
 a.warnings=a.warnings.filter(w=>!w.includes('账号未分到')&&!w.includes('张素材尚未分配')&&!w.includes('账号未达到'));
 if(a.rows.some(r=>!r.media.length))a.warnings.push(a.rows.filter(r=>!r.media.length).length+'个账号未分到图片，本批不发布。');
 if(a.leftovers.length)a.warnings.push(a.leftovers.length+'张素材尚未分配，不会随本批发布。');
}
function exclusiveMove(mid,target){
 if(!exclusiveMutable())throw Error('已有生成文案，请重新整理计划后再换图');
 if(!exclusiveDraft?.files.some(f=>f.id===mid))throw Error('只能移动本批选中的素材');
 const a=exclusiveDraft,origin=a.rows.find(r=>r.media.includes(mid)),dest=a.rows.find(r=>r.account===target);
 if(target!=='__unassigned'&&!dest)throw Error('目标账号不在本批');
 if(origin?.account===target)return;
 if(dest&&dest.media.length>=(a.daily_request?dest.quota:a.per_account)){
  const swap=dest.media.shift();if(origin)origin.media.splice(origin.media.indexOf(mid),1,swap);
 }else if(origin)origin.media.splice(origin.media.indexOf(mid),1);
 if(dest)dest.media.push(mid);
 exclusiveSyncCounts();exclusiveDirty=false;exclusiveRender();updateBatchSummary();exclusiveRemember();
}
async function exclusiveAllocate(force=false){
 batchAccounts();
 if(!exclusiveImages().length)throw Error('请先勾选素材');
 if(!exclusiveAccounts().length)throw Error('请选择参与分发的账号');
 if(!force&&exclusiveDraft&&!exclusiveDirty)return exclusiveDraft;
 const strategy=$('allocationStrategy').value;
 const body={accounts:exclusiveAccounts(),media:exclusiveImages(),per_account:Number($('allocationCount').value),
             topics:exclusiveTopics(),image_tags:exclusiveTags,strategy:strategy==='manual'?'average':strategy};
 exclusiveDraft=await api('/api/plan-allocation',body);exclusiveDirty=false;exclusiveRender();updateBatchSummary();exclusiveRemember();return exclusiveDraft;
}
async function exclusiveValidate(){
 await exclusiveAllocate();
 const body={accounts:exclusiveAccounts(),media:exclusiveImages(),per_account:Number($('allocationCount').value),topics:exclusiveTopics(),image_tags:exclusiveTags,
             strategy:'manual',assignments:exclusiveDraft.rows};
 exclusiveDraft=await api('/api/plan-allocation',body);exclusiveDirty=false;exclusiveRender();exclusiveRemember();return exclusiveDraft;
}
const exclusiveOldCreate=createPlan;
createPlan=async function(){
 if(!isExclusive())return exclusiveOldCreate();
 if(batchPlan?.notes?.length&&!beforeReset())return batchPlan;
 const allocation=await exclusiveValidate();if(!allocation.notes)throw Error('请先分配至少一张图片');
 const accounts=exclusiveAccounts(),topics=exclusiveTopics();
 for(const [name,topic]of Object.entries(topics))localStorage.setItem('xhs-topic-'+name,topic);
 const times=$$('[data-time]:checked').map(e=>e.dataset.time);
 if(mode()==='scheduled'&&!times.length)throw Error('请选择发布时间');
 batchPlan=await api('/api/plan-create',{folder:$('batchFolder').value,accounts,topics,daily_limit:Number($('batchLimit').value),
 times:(times.length?times:['18:00','20:00','21:00']).join(','),brief:$('batchBrief').value,mode:mode(),
 allocation:{media:exclusiveImages(),per_account:allocation.per_account,strategy:'manual',assignments:allocation.rows,image_tags:exclusiveTags}});
 renderBatch(batchPlan);remember();exclusiveRemember();return batchPlan;
};
const exclusiveOldSummary=updateBatchSummary;
updateBatchSummary=function(){
 exclusiveOldSummary();
 if(!isExclusive())return;
 const accountCount=exclusiveAccounts().length,cap=Number($('allocationCount').value)||1,images=exclusiveImages().length;
 const notes=batchPlan?batchPlan.groups.length:exclusiveDraft&&!exclusiveDirty?exclusiveDraft.notes:Math.min(accountCount,images);
 const assigned=batchPlan?batchPlan.groups.reduce((n,g)=>n+g.files.length,0):exclusiveDraft&&!exclusiveDirty?exclusiveDraft.assigned:Math.min(images,accountCount*cap);
 $('batchSummary').textContent=notes+'篇独立笔记 · '+accountCount+'个账号 · '+assigned+'张独占图片';
 $('batchHint').textContent=batchPlan?.status==='待确认'?'逐篇核对独占素材和文案，确认前不会发布':exclusiveDirty?'选择有变化，请先预览素材分配':'图片批次内独占，历史使用只提醒';
 if(!batchPlan)$('imageGroupCount').textContent=catalogFiles.length+'张素材 · 已选'+images+'张 · 每账号最多'+cap+'张';
};
const exclusiveOldRender=renderBatch;
renderBatch=function(p){exclusiveOldRender(p);if(p.allocation){exclusiveDraft=p.allocation;exclusiveDirty=false;exclusiveRender()}};
const exclusiveOldRemember=remember;
remember=function(){exclusiveOldRemember();exclusiveRemember()};
const exclusiveOldCatalog=renderCatalog;
renderCatalog=function(selected){
 exclusiveOldCatalog(selected);
 for(const input of document.querySelectorAll('[data-note-image]')){
  const card=input.closest('.thumb-choice');if(card.querySelector('[data-image-tags]'))continue;
  const box=document.createElement('input');box.type='text';box.className='field allocation-tag';box.dataset.imageTags=input.dataset.noteImage;
  box.placeholder='图片说明 / 标签，如：车内屏幕';box.value=exclusiveTags[input.dataset.noteImage]||'';box.maxLength=1000;
  box.addEventListener('click',e=>e.stopPropagation());card.append(box);
 }
 if(isExclusive()){exclusiveDirty=true;exclusiveDraft=null;exclusiveRender()}
};
$('exclusivePreview').onclick=e=>guard(async()=>{
 if(e.target.closest('#previewAllocation'))await exclusiveAllocate();
 if(e.target.closest('#reallocate')){if(!beforeReset())return;batchPlan=null;$('batchResult').innerHTML='';await exclusiveAllocate(true)}
});
$('exclusivePreview').onchange=e=>guard(()=>{if(e.target.dataset.allocationMove)exclusiveMove(e.target.dataset.allocationMove,e.target.value)});
$('exclusivePreview').oninput=e=>{const account=e.target.dataset.allocationAngle;if(account){exclusiveDraft.rows.find(r=>r.account===account).angle=e.target.value;exclusiveRemember()}};
$('exclusivePreview').ondragstart=e=>{const card=e.target.closest('[data-allocation-image]');if(card&&exclusiveMutable()){e.dataTransfer.setData('text/plain',card.dataset.allocationImage);e.dataTransfer.effectAllowed='move'}};
$('exclusivePreview').ondragover=e=>{if(e.target.closest('[data-allocation-target]')&&exclusiveMutable())e.preventDefault()};
$('exclusivePreview').ondrop=e=>{const target=e.target.closest('[data-allocation-target]');if(!target)return;e.preventDefault();guard(()=>exclusiveMove(e.dataTransfer.getData('text/plain'),target.dataset.allocationTarget))};
$('batchThumbnails').addEventListener('input',e=>{if(e.target.dataset.imageTags){exclusiveTags[e.target.dataset.imageTags]=e.target.value;exclusiveInvalidate()}});
$('batchThumbnails').addEventListener('change',e=>{if(e.target.matches('[data-note-image]'))exclusiveInvalidate()});
$('batchThumbnails').addEventListener('click',e=>{if(e.target.matches('[data-note-image]'))exclusiveInvalidate()});
$('batchAccounts').addEventListener('change',exclusiveInvalidate);
$('batchAccounts').addEventListener('input',e=>{if(e.target.dataset.batchTopic)exclusiveInvalidate()});
['batchSelectAll','batchClear'].forEach(id=>$(id).addEventListener('click',exclusiveInvalidate));
['allocationCount','allocationStrategy'].forEach(id=>$(id).onchange=()=>{if(!beforeReset())return;batchPlan=null;$('batchResult').innerHTML='';exclusiveInvalidate()});
$('allocationMode').onchange=()=>{
 if(!beforeReset()){ $('allocationMode').value=isExclusive()?'legacy':'exclusive';return }
 const ids=exclusiveImages();chosenGroups=[];batchPlan=null;$('batchResult').innerHTML='';
 renderCatalog(ids);exclusiveInvalidate();exclusiveLayout();remember();
};
try{
 const saved=JSON.parse(localStorage.getItem('xhs-exclusive-v1')||'null');
 if(saved){exclusiveRestoring=true;$('allocationMode').value=saved.mode==='legacy'?'legacy':'exclusive';$('allocationCount').value=saved.count||1;$('allocationStrategy').value=saved.strategy||'average';exclusiveTags=saved.tags||{};exclusiveDraft=saved.draft||null;exclusiveDirty=saved.dirty!==false;exclusiveRestoring=false}
}catch{}
exclusiveLayout();
// Decorate catalog cards restored by the older batch script without losing saved exchanges.
if(catalogFiles.length){
 const keptDraft=exclusiveDraft,keptDirty=exclusiveDirty,keptSelected=selectedImages();
 renderCatalog(keptSelected);exclusiveDraft=keptDraft;exclusiveDirty=keptDirty;exclusiveRender();updateBatchSummary();
}
const beforeSubmitSummary=updateBatchSummary;
updateBatchSummary=function(){beforeSubmitSummary();if(batchPlan&&['待确认','部分账号待确认'].includes(batchPlan.status)){const count=batchPlan.notes.filter((n,i)=>!batchPlan.jobs?.[i]).length;$('batchMain').textContent=batchPlan.mode==='immediate'?`发布 ${count} 篇`:`确认排期 ${count} 篇`;$('batchMain').disabled=busyBatch;$('batchHint').textContent='确认一次后依次执行，已提交篇目不会重复提交'}};
