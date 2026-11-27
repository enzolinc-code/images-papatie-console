// Restore the saved server plan; never create, generate or publish on page load.
let batchRestorePending=null;
async function restoreBatchPlan(automatic=false){
 if(batchRestorePending)return batchRestorePending;
 const id=localStorage.getItem('xhs-batch-plan');
 if(!id){if(!automatic)throw Error('没有最近计划');return}
 batchRestorePending=(async()=>{
  const button=$('batchMain');button.disabled=true;
  try{
   await refresh();batchAccounts();
   const plan=await api('/api/plan/'+encodeURIComponent(id));
   // User may have deliberately started another selection while reading.
   if(automatic&&(batchPlan||localStorage.getItem('xhs-batch-plan')!==id))return;
   $('batchFolder').value=plan.folder||$('batchFolder').value;
   $('batchBrief').value=plan.brief||'';
   document.querySelector(`[name=batchMode][value="${plan.mode==='scheduled'?'scheduled':'immediate'}"]`).checked=true;
   restoredAccountNames=plan.accounts;
   document.querySelectorAll('[data-batch-account]').forEach(e=>e.checked=plan.accounts.includes(e.dataset.batchAccount));
   if(plan.allocation){$('allocationMode').value='exclusive';$('allocationCount').value=plan.allocation.per_account;exclusiveDraft=plan.allocation;exclusiveDirty=false}
   else $('allocationMode').value='legacy';
   renderBatch(plan);exclusiveLayout();remember();
   if(['生成中','已排期','已加入即时队列','部分账号待确认'].includes(plan.status))startPolling();
  }catch(error){
   // Keep the pointer for a retry; never replace a failed read with a new plan.
   if(automatic)toast('最近文案暂未读取成功，请点击“恢复最近计划”重试；无需重新生成');else throw error;
  }finally{batchRestorePending=null;updateBatchSummary()}
 })();return batchRestorePending;
}
const beforeRestoreExecute=executeMain;
executeMain=async function(){if(batchRestorePending)throw Error('正在恢复已保存文案，请稍候');return beforeRestoreExecute()};
$('batchMain').onclick=()=>guard(executeMain);
window.addEventListener('load',()=>{const q=new URLSearchParams(location.search);if(q.get('from')==='papapai'&&q.get('folder'))return;void restoreBatchPlan(true)});