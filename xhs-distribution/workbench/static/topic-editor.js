(function(){
  function normalizeText(value){
    return String(value||'')
      .replace(/<br\s*\/?>/gi,'\n')
      .replace(/<\/?(?:p|div)\b[^>]*>/gi,'\n')
      .replace(/<\/?(?:span|strong|em|u|ul|ol|li)\b[^>]*>/gi,'')
      .replace(/\r\n?/g,'\n')
      .split('\n').map(line=>line.replace(/[ \t]+/g,' ').trim()).join('\n')
      .replace(/\n{3,}/g,'\n\n').trim();
  }
  function splitTopics(value){
    const text=normalizeText(value);
    const match=text.match(/(?:\s*#([^\s#]+))+\s*$/);
    if(!match)return {body:text,tags:[]};
    const tags=[];
    for(const item of match[0].matchAll(/#([^\s#]+)/g)){
      const tag=item[1].replace(/[，。！？、,.!?;；:：|｜]+$/,'');
      if(tag&&!tags.includes(tag))tags.push(tag);
      if(tags.length===10)break;
    }
    return {body:text.slice(0,match.index).trimEnd(),tags};
  }
  function editor(i){return document.querySelector(`[data-editor="${i}"]`)}
  function textarea(i){return document.querySelector(`[data-note-content="${i}"]`)}
  function tagsFor(i){
    const block=editor(i)?.querySelector(`[data-note-topics="${i}"]`);
    return block?[...block.querySelectorAll('.note-topic-chip')].map(e=>e.textContent.replace(/^#/,'')):[];
  }
  function enhance(i,original=''){
    const area=textarea(i),host=editor(i);
    if(!area||!host)return;
    const current=splitTopics(area.value),source=splitTopics(original);
    const tags=current.tags.length?current.tags:source.tags;
    area.value=current.body;
    host.querySelector(`[data-note-topics="${i}"]`)?.remove();
    const block=document.createElement('div');
    block.className='note-topic-block';block.dataset.noteTopics=String(i);
    block.innerHTML=`<div class="note-topic-head"><b>热门话题 · 独立标签</b><small>${tags.length} 个</small></div><div class="note-topic-chips">${tags.length?tags.map(t=>`<span class="note-topic-chip">#${esc(t)}</span>`).join(''):'<span class="note-topic-empty">正文末尾未发现话题标签</span>'}</div>`;
    area.insertAdjacentElement('afterend',block);
  }
  function enhanceAll(p){
    p.notes.forEach((note,i)=>enhance(i,note.draft?.content||''));
  }
  function appendPreviewTopics(){
    const editorNode=document.querySelector(`#batchResult [data-editor="${focusNote}"]`),copy=document.querySelector('.publish-preview .preview-copy');
    if(!editorNode||!copy)return;
    copy.querySelector('.preview-topics')?.remove();
    const tags=tagsFor(focusNote);
    if(tags.length)copy.insertAdjacentHTML('beforeend',`<div class="preview-topics">${tags.map(tag=>`<span>#${esc(tag)}</span>`).join('')}</div>`);
  }
  const baseRender=renderBatch;
  renderBatch=function(p){baseRender(p);enhanceAll(p);if(typeof paintPublishPreview==='function')paintPublishPreview()};
  const basePaint=typeof paintPublishPreview==='function'?paintPublishPreview:null;
  if(basePaint)paintPublishPreview=function(){basePaint();appendPreviewTopics()};
  const baseSave=saveNote;
  saveNote=async function(i,rerender=true){
    const area=textarea(i),body=normalizeText(area?.value||''),tags=tagsFor(i);
    if(area)area.value=body+(tags.length?'\n\n'+tags.map(tag=>'#'+tag).join(' '):'');
    try{
      const p=await baseSave(i,rerender);
      batchPlan=p;enhance(i,p.notes[i]?.draft?.content||'');
      if(typeof paintPublishPreview==='function')paintPublishPreview();
      return p;
    }finally{if(area){area.value=body;enhance(i,batchPlan?.notes?.[i]?.draft?.content||area.value)}}
  };
  if(batchPlan)enhanceAll(batchPlan);
})();
