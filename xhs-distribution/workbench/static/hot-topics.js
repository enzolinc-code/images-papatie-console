(function(){
  const openButton=$('hotTopicsOpen');
  if(!openButton)return;
  document.body.insertAdjacentHTML('beforeend',`
    <div class="hot-topics-backdrop" id="hotTopicsBackdrop"></div>
    <aside class="hot-topics-drawer" id="hotTopicsDrawer" aria-label="热门话题雷达" aria-hidden="true">
      <header class="hot-topic-head"><div><p class="eyebrow">TREND RADAR · READ ONLY</p><h2>热门话题雷达</h2><p>从真实公开笔记提取话题与样本热度，不点赞、不评论、不发布。</p></div><button class="hot-topic-close" id="hotTopicsClose" aria-label="关闭">×</button></header>
      <div class="hot-topic-status" id="hotTopicsNotice">打开后读取可用账号。</div>
      <div class="hot-topic-form">
        <div class="form-row"><label class="label" for="hotTopicsAccount">只读搜索账号</label><select class="field" id="hotTopicsAccount"></select></div>
        <div class="form-row"><label class="label" for="hotTopicsSeeds">搜索关键词</label><input class="field" id="hotTopicsSeeds" value="手机壳，工位布置，明星周边"><p class="small" style="margin-top:6px">最多6个，用逗号分隔；只搜索最近一周内点赞较多的公开笔记。</p></div>
        <button class="btn primary hot-topic-scan" id="hotTopicsScan">扫描真实热门话题</button>
        <div class="hot-topic-feedback" id="hotTopicsFeedback">等待扫描</div>
      </div>
      <div class="hot-topic-list-head"><b>候选话题</b><span id="hotTopicsSelectedCount">已选 0</span></div>
      <div class="hot-topic-list" id="hotTopicsList"></div>
      <footer class="hot-topic-footer"><div class="hot-topic-selection" id="hotTopicsSelection">尚未选择话题</div><button class="btn primary" id="hotTopicsApply" disabled>加入创作要求</button></footer>
    </aside>`);
  const drawer=$('hotTopicsDrawer'),backdrop=$('hotTopicsBackdrop'),list=$('hotTopicsList');
  let topics=[],selected=new Set(),configLoaded=false;
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=value=>{
    value=Number(value||0);
    if(value>=10000)return(value/10000).toFixed(value>=100000?0:1).replace('.0','')+'万';
    if(value>=1000)return(value/1000).toFixed(1).replace('.0','')+'k';
    return String(value);
  };
  function feedback(text,warn=false){$('hotTopicsFeedback').textContent=text;$('hotTopicsFeedback').style.color=warn?'#b2751e':''}
  function notice(text,warn=false){$('hotTopicsNotice').textContent=text;$('hotTopicsNotice').classList.toggle('warn',warn)}
  function toggle(topic){
    if(selected.has(topic))selected.delete(topic);
    else if(selected.size>=5){toast('每批最多选择5个话题');return}
    else selected.add(topic);
    render();
  }
  function render(){
    $('hotTopicsSelectedCount').textContent=`已选 ${selected.size}`;
    $('hotTopicsSelection').textContent=selected.size?[...selected].map(x=>'#'+x).join('  '):'尚未选择话题';
    $('hotTopicsApply').disabled=selected.size===0;
    list.innerHTML=topics.length?topics.map((item,index)=>{
      const checked=selected.has(item.topic);
      const title=item.top_titles?.[0]?.title||'暂无公开标题';
      return `<article class="hot-topic-card ${checked?'selected':''}" data-hot-topic-index="${index}">
        <div class="hot-topic-card-top"><input type="checkbox" ${checked?'checked':''} aria-label="选择 ${esc(item.topic)}"><div><div class="hot-topic-name">#${esc(item.topic)}</div><div class="hot-topic-stats"><span>${item.evidence_count}篇证据</span><span>赞 ${fmt(item.likes)}</span><span>藏 ${fmt(item.collects)}</span></div></div><span class="hot-topic-trend ${esc(item.trend)}">${esc(item.trend)}</span></div>
        <div class="hot-topic-sample"><b>样本标题</b><div>${esc(title)}</div></div><div class="small">${esc(item.trend_note||'')}</div></article>`;
    }).join(''):'<div class="hot-topic-empty">暂无话题。请检查账号登录和平台连接后重新扫描。</div>';
    list.querySelectorAll('[data-hot-topic-index]').forEach(card=>card.onclick=()=>toggle(topics[Number(card.dataset.hotTopicIndex)].topic));
  }
  async function loadConfig(){
    if(configLoaded)return;
    $('hotTopicsAccount').innerHTML='<option>正在读取账号…</option>';
    try{
      const data=await api('/api/hot-topics/config');
      const ready=(data.accounts||[]).filter(item=>item.ready);
      $('hotTopicsAccount').innerHTML=ready.length?ready.map(item=>`<option value="${esc(item.name)}">${esc(item.identity||item.alias||item.name)}</option>`).join(''):'<option value="">没有已完成身份确认的账号</option>';
      if(data.seeds?.length)$('hotTopicsSeeds').value=data.seeds.join('，');
      configLoaded=true;
    }catch(error){
      $('hotTopicsAccount').innerHTML='<option value="">账号读取失败</option>';
      notice(error.message,true);
    }
  }
  async function open(){
    drawer.classList.add('open');backdrop.classList.add('open');drawer.setAttribute('aria-hidden','false');
    await loadConfig();
  }
  function close(){drawer.classList.remove('open');backdrop.classList.remove('open');drawer.setAttribute('aria-hidden','true')}
  openButton.onclick=()=>guard(open);
  $('hotTopicsClose').onclick=close;backdrop.onclick=close;
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&drawer.classList.contains('open'))close()});
  $('hotTopicsScan').onclick=()=>guard(async()=>{
    const account=$('hotTopicsAccount').value;
    const seeds=$('hotTopicsSeeds').value.split(/[，,]/).map(value=>value.trim()).filter(Boolean);
    if(!account)throw Error('请选择已完成身份确认的搜索账号');
    if(!seeds.length)throw Error('请填写至少一个关键词');
    $('hotTopicsScan').disabled=true;feedback('正在搜索并核验公开话题，请稍候…');
    try{
      const data=await api('/api/hot-topics/scan',{account,seeds,detail_limit:3});
      topics=data.topics||[];selected.clear();
      notice(`真实扫描 ${data.scanned_at} · 样本 ${data.notes} 篇${(data.warnings||[]).length?' · '+data.warnings.join('；'):''}`,Boolean(data.warnings?.length));
      feedback(topics.length?`已提取 ${topics.length} 个候选话题`:'本次样本未发现公开话题标签');
      render();
    }finally{$('hotTopicsScan').disabled=false}
  });
  $('hotTopicsApply').onclick=()=>guard(async()=>{
    if(!selected.size)return;
    const brief=$('batchBrief');
    brief.value=brief.value.trimEnd()+`\n参考本期公开热门话题：${[...selected].map(topic=>'#'+topic).join(' ')}。只使用与真实素材和账号定位相关的内容。`;
    brief.dispatchEvent(new Event('change',{bubbles:true}));
    toast('已加入创作要求，未生成或发布笔记');close();
  });
  render();
})();
