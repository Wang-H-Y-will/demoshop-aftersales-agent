/* Private evidence stays in the business service and is never sent to an AI model. */
window.DemoAttachments=(()=>{
  'use strict';
  const U=window.DemoUI,E=U.escape;
  const purpose={defect:'商品问题',damage:'商品及包装状况',label:'标签照片',receipt:'购买或签收凭证',other:'其他补充材料'};
  const errors={attachment_content_invalid:'文件内容无法通过校验，请使用有效的静态图片、未加密PDF或MP4。',attachment_type_not_allowed:'仅支持 JPG、PNG、WebP、PDF、MP4。',attachment_too_large:'单个文件不能超过20MB。',attachment_quota_exceeded:'已达到本订单或当前用户的材料容量上限。',attachment_review_closed:'当前已结束材料提交，请联系人工客服。',attachment_filename_invalid:'请使用不含路径或特殊控制字符的文件名。',attachment_target_not_accessible:'无法访问这笔订单、申请或会话。'};
  function rows(items,staff=false,includeReferences=true){return items.length?items.map(a=>'<article class="attachment-row"><div><strong>'+E(a.filename)+'</strong><div class="small muted">'+E(purpose[a.purpose])+' · '+Math.ceil(a.size_bytes/1024)+' KB · '+U.date(a.created_at,true)+'</div>'+(a.note?'<p>'+E(a.note)+'</p>':'')+'<span class="small muted">'+(a.request_id?'本次申请材料':'申请前提交的订单材料')+'</span>'+(a.content_type.startsWith('image/')?'<img class="attachment-preview" loading="lazy" alt="核实图片" src="'+(staff?'/staff':'')+'/attachments/'+E(a.attachment_id)+'/preview">':'')+'</div><div class="row wrap">'+(staff&&includeReferences?'<label><input type="checkbox" class="attachment-reference" value="'+E(a.attachment_id)+'">引用此材料</label>':'')+'<a class="btn btn-secondary btn-sm" href="'+(staff?'/staff':'')+'/attachments/'+E(a.attachment_id)+'/content" download>下载查看</a></div></article>').join(''):'<p class="muted small">还没有补充材料。请根据实际问题提交，材料不是必填的退款条件。</p>'}
  async function customer(order,cid,request=null){
    const data=await U.api('/orders/'+order+'/attachments'+(request?'?request_id='+encodeURIComponent(request):''));request=request||data.active_request_id||null;
    U.modal('订单 #'+order+' · 补充核实材料','<p class="small muted">上传商品照片、短视频、购买或签收凭证，供人工客服核实。上传不会提交退款，也不会自动确认产品缺陷。</p><div class="attachment-list">'+rows(data.attachments)+'</div><div id="attachment-fields"><label class="field-label" for="attachment-purpose">材料用途</label><select id="attachment-purpose">'+Object.entries(purpose).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('')+'</select><label class="field-label" for="attachment-file">选择文件</label><input id="attachment-file" type="file" accept=".jpg,.jpeg,.png,.webp,.pdf,.mp4"><p class="small muted">单个20MB以内，每订单最多'+data.max_per_order+'份。PDF和视频需下载查看，不自动解析内容。</p><label class="field-label" for="attachment-note">补充说明（选填）</label><textarea id="attachment-note" rows="2" maxlength="1000" placeholder="描述图片或凭证与商品问题的关系"></textarea><div class="inline-notice amber">请先遮盖身份证号、完整银行卡号、密码、验证码及无关人员信息。文件保存在本机演示业务库，当前没有自动病毒扫描能力。</div><div class="error-box hidden" id="attachment-error" role="alert"></div></div>','<button class="btn btn-secondary" data-dismiss>关闭</button><button class="btn btn-primary" id="attachment-upload">提交材料</button>');
    if(!data.can_upload){document.getElementById('attachment-fields').innerHTML='<p class="inline-notice">当前审核已结束，可查看原材料；如有疑问请联系人工客服。</p>';document.getElementById('attachment-upload').remove();return}
    let nonce=crypto.randomUUID();document.getElementById('attachment-file').onchange=()=>{nonce=crypto.randomUUID()};
    document.getElementById('attachment-upload').onclick=async()=>{
      const file=document.getElementById('attachment-file').files[0],error=document.getElementById('attachment-error'),button=document.getElementById('attachment-upload');
      const fail=message=>{error.textContent=message;error.classList.remove('hidden')};
      if(!file)return fail('请先选择一份材料。');if(file.size>data.max_bytes)return fail('单个文件不能超过20MB。');
      const metadata={conversation_id:cid,filename:file.name,purpose:document.getElementById('attachment-purpose').value,note:document.getElementById('attachment-note').value,request_id:request};
      U.busy(button,true,'正在提交…');
      try{const encoded=btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(metadata))));const response=await fetch('/orders/'+order+'/attachments',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-DemoShop-Upload':'1','X-Upload-Nonce':nonce,'X-Attachment-Metadata':encoded},body:file});const result=await response.json();if(!response.ok)throw Error(errors[result.error||result.detail]||'材料提交失败，请核对文件或刷新页面。');U.toast('材料已保存，等待人工核实；退款申请需单独确认提交。');await customer(order,cid,request)}catch(e){fail(e.message)}finally{if(button.isConnected)U.busy(button,false)}
    };
  }
  function staff(items,includeReferences=true){return '<section class="card"><div class="card-header"><h2>客户核实材料</h2></div><div class="card-body"><p class="small muted">文件为客户提供，不能仅凭上传就确认缺陷。核实或审批时可勾选所依据的材料，系统保存编号及哈希。下载非图片材料前请核对来源。</p>'+rows(items||[],true,includeReferences)+'</div></section>'}
  function references(){return [...document.querySelectorAll('.attachment-reference:checked')].map(e=>e.value)}
  return {customer,staff,references};
})();
