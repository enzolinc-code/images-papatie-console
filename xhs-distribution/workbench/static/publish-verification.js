(function(){
  function panel(job){
    if(!job?.verification_image)return '';
    const src=`${job.verification_image}?t=${Date.now()}`;
    return `<div class="publish-verification-panel"><div><b>平台要求扫码验证身份</b><p>请使用已登录「${esc(alias(job.account))}」的小红书 App 扫描右侧二维码。发布页会保持打开并等待确认；本次任务不会自动重发。</p><p>二维码仅在本机页面显示，并约 1 分钟更新。</p></div><a href="${esc(job.verification_image)}" target="_blank" rel="noopener"><img src="${esc(src)}" alt="小红书扫码验证二维码"></a></div>`;
  }
  function enhance(){
    const jobs=new Map((state.jobs||[]).map(job=>[job.id,job]));
    document.querySelectorAll('[data-task-id]').forEach(card=>{
      const job=jobs.get(card.dataset.taskId);
      card.querySelector('.publish-verification-panel')?.remove();
      if(job?.verification_image){const message=card.querySelector('p');if(message)message.insertAdjacentHTML('afterend',panel(job))}
    });
    if(typeof batchPlan!=='undefined'&&batchPlan?.jobs){
      batchPlan.jobs.forEach((id,i)=>{
        const line=document.querySelector(`[data-job-note="${i}"]`),job=jobs.get(id);
        if(!line)return;
        line.querySelector('.batch-verification-live')?.remove();
        if(!job?.verification_image)return;
        const src=`${job.verification_image}?t=${Date.now()}`;
        line.insertAdjacentHTML('beforeend',`<div class="batch-verification-live"><a href="${esc(job.verification_image)}" target="_blank" rel="noopener"><img src="${esc(src)}" alt="小红书扫码验证二维码"></a><p>请用已登录「${esc(alias(job.account))}」的小红书 App 扫码；页面会保持打开并继续核对发布结果，不会自动重发。</p></div>`);
      });
    }
  }
  const baseRenderTasks=renderTasks;renderTasks=function(){baseRenderTasks();enhance()};
  const baseUpdateProgress=updateProgress;
  updateProgress=async function(){try{return await baseUpdateProgress()}finally{enhance()}};
})();
