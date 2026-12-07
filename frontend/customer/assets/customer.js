// manual-review-ui-1.1
/* Customer self-service only. No staff controls, staff session or approval client. */
(()=>{
  'use strict';
  const U=DemoUI,E=U.escape,$=id=>document.getElementById(id);
  const state={workspace:null,orders:[],refunds:[],tickets:[],notifications:[],view:'chat',serviceTab:'refunds',policyFilter:'all',library:null,cid:null,selected:null,prepared:null,key:null,confirmed:false,reason:'',chatBusy:false,refreshing:false,modal:null,evidence:new Map(),chatMode:'ai',chatEvents:[],chatCursor:0,chatPolling:null,chatVersion:0,handoffBusy:false,pendingHandoff:null,retryMessage:null};
  const names={PURCHASED:'已购买',PENDING_REFUND:'售后处理中',REFUNDED:'已完成模拟退款',REFUND_REJECTED:'上次申请未通过',accepted:'申请已收到',pending_approval:'等待客服审核',approved:'审核通过，等待处理',processing:'正在处理',completed:'模拟退款已完成',rejected:'申请未通过',expired:'申请已过期',failed:'需要进一步核查'};
  const colors={PENDING_REFUND:'amber',REFUNDED:'green',pending_approval:'amber',approved:'teal',processing:'blue',completed:'green',rejected:'red',failed:'amber'};
  const categories={order:'订单咨询',refund:'退款咨询',verification:'订单信息核实',delivery:'物流问题咨询',exchange:'换货咨询',repair:'维修咨询',complaint:'投诉建议',other:'其他问题'};
  const errors={confirmation_invalid:'请重新核对订单与金额。',explicit_user_confirmation_required:'请先勾选确认，再提交申请。',confirmation_expired:'核对信息已过期，请重新核对。',order_facts_changed:'订单事实已变化，请重新查看适用条件。',idempotency_content_conflict:'这次操作已有保存记录，请刷新进度后核对。',refund_ineligible:'订单当前不符合本版退款条件。',refund_need_more_info:'这笔订单的金额或必要身份信息还不完整，请先联系人工核实。',policy_version_changed:'政策已更新，请重新核对申请。',ticket_not_accessible:'未找到您可访问的人工咨询。',ticket_closed:'这次人工会话已结束，需要时可重新转接客服001。',end_human_chat_before_clear:'请先结束人工会话，再清理对话。',another_human_chat_active:'当前有进行中的人工会话，请先结束后再打开另一条记录。',conversation_not_accessible:'请开始新对话后重试。'};
  const errorText=e=>errors[e.message]||e.message||'暂时无法完成操作，请稍后重试。';
  const pill=s=>'<span class="pill '+(colors[s]||'')+'">'+E(names[s]||s)+'</span>';
  const cents=o=>Math.round(Number(o.price)*100);
  const categoryName=v=>v==='electronics'?'电子商品':v==='general'?'一般商品':'类别待核实';
  const draftKey=()=>`demoshop:draft:${state.cid}`;
  function setView(view){state.view=view;document.querySelectorAll('.customer-view').forEach(n=>n.classList.toggle('hidden',n.id!=='view-'+view));document.querySelectorAll('.customer-nav [data-view]').forEach(n=>n.classList.toggle('active',n.dataset.view===view));const copy={chat:['您好，今天需要什么帮助？','查订单、了解退款条件、跟进售后，随时向智能客服提问。'],orders:['我的订单','每笔订单都有对应的条件说明和售后操作。'],services:['我的售后进度','查看退款申请、人工咨询和客服回复。'],policy:['退款政策，清楚了解再申请','按商品类型了解条件，按订单实际情况核对资格。'],messages:['我的消息','申请有了新进展、客服有了回复，都可以在这里查看。']};[$('page-title').textContent,$('page-subtitle').textContent]=copy[view];if(view==='policy')loadPolicy();if(view==='services')renderServices();if(view==='messages')renderNotifications()}
  function welcome(){const first=state.orders[0]?.order_id;$('messages').innerHTML='<div class="customer-welcome"><div class="assistant-mark">'+U.icon('sparkles')+'</div><h3>您好，我是您的售后小助手</h3><p>想查订单、了解退款条件，或看看申请到哪一步了？直接告诉我即可。需要人工协助时，点击“需要人工帮助”，直接在这里与客服001对话。</p><div class="quick-questions">'+(first?'<button class="chip" data-ask="请查询订单'+first+'的状态。">查订单 '+first+'</button>':'')+'<button class="chip" data-ask="电子商品通电后还能申请退款吗？">了解退款条件</button><button class="chip" data-help-category="other">需要人工帮助</button></div><p class="customer-scope">智能与人工客服使用同一聊天框，转接后聊天记录会继续保留。</p></div>'}

  function addMessage(text,user=false,meta={}){
    const role=meta.role||(user?'customer':'ai'),n=document.createElement('article');
    n.className='chat-message'+(role==='customer'?' user':'')+(role==='staff'?' human-agent':'')+(role==='system'?' chat-system':'');
    n.dataset.chatRole=role;if(meta.event_id)n.dataset.eventId=meta.event_id;
    if(role==='system')n.innerHTML='<div class="chat-system-note">'+U.icon('clock','icon-sm')+'<span>'+E(text)+'</span></div>';
    else n.innerHTML='<div class="message-avatar">'+U.icon(role==='ai'?'sparkles':'user')+'</div><div class="message-body"><div class="message-author">'+(role==='customer'?'您':role==='staff'?'人工客服001':'DemoShop 智能客服')+'</div><div class="message-bubble '+(role==='ai'?'markdown':'plain-message')+'">'+(role==='ai'?U.markdown(text):E(text))+'</div>'+(meta.created_at?'<div class="message-time">'+E(U.date(meta.created_at,true))+'</div>':'')+'</div>';
    $('messages').append(n);return n;
  }

  async function conversation(fresh=false,requestedId=null){
    const version=++state.chatVersion,key='demoshop:conversation:'+state.workspace.database_name+':'+state.workspace.user_id;
    let saved=requestedId||(fresh?null:localStorage.getItem(key)),data;
    try{data=await U.post('/conversations',saved?{conversation_id:saved}:{})}catch(error){if(requestedId)throw error;data=await U.post('/conversations',{})}
    if(version!==state.chatVersion)return;
    state.cid=data.conversation_id;localStorage.setItem(key,state.cid);state.chatCursor=0;state.chatEvents=[];state.chatPolling=null;state.chatMode='ai';state.retryMessage=null;
    state.prepared=null;state.selected=null;renderOrder();$('messages').replaceChildren();await syncChat(true);
    if(version!==state.chatVersion)return;
    try{const draft=JSON.parse(sessionStorage.getItem(draftKey()));if(draft?.prepared){if(draft.prepared.eligibility.policy_version!==state.workspace.policy_version){sessionStorage.removeItem(draftKey());U.toast('政策已更新，请重新选择订单核对申请。');return}/* draft_policy_version_changed */state.prepared=draft.prepared;state.key=draft.key;state.confirmed=draft.confirmed;state.reason=draft.reason||'';if(state.chatMode==='ai')showReview()}}catch{sessionStorage.removeItem(draftKey())}
  }
  function remember(){if(state.prepared)sessionStorage.setItem(draftKey(),JSON.stringify({prepared:state.prepared,key:state.key,confirmed:state.confirmed,reason:state.reason}));else sessionStorage.removeItem(draftKey())}
  function renderOrders(){const q=$('orders-search').value.trim().toLowerCase(),rows=state.orders.filter(o=>(o.order_id+' '+o.item).toLowerCase().includes(q));$('orders-list').innerHTML=rows.length?rows.map(o=>'<article class="card customer-order-card"><div class="row spread"><span class="pill">'+categoryName(o.category)+'</span>'+pill(o.order_status)+'</div><div><div class="order-meta">订单 #'+o.order_id+'</div><h2>'+E(o.item)+'</h2></div><div class="row spread"><span class="price">'+U.money(cents(o))+'</span><span class="order-meta">签收 '+U.date(o.receipt_date)+'</span></div><div class="row spread"><button class="btn btn-secondary" data-order="'+o.order_id+'">查看条件与售后</button><button class="btn btn-primary" data-apply-order="'+o.order_id+'">申请退款</button><button class="text-button" data-consult-order="'+o.order_id+'">咨询客服</button></div></article>').join(''):U.empty('没有找到匹配的订单','请调整搜索内容；这里只显示您本人可访问的订单。','box')}
  function renderOrder(){const box=$('order-content'),d=state.selected;if(!d){box.innerHTML=U.empty('先选一笔需要帮助的订单','输入订单号，或到“我的订单”选择商品。','box',true)+'<div class="quick-questions">'+state.orders.slice(0,3).map(o=>'<button class="chip" data-order="'+o.order_id+'">#'+o.order_id+' '+E(o.item)+'</button>').join('')+'</div>';return}const o=d.order,q=d.eligibility,r=d.current_request;let heading,description,action;
    if(r){heading=r.status==='completed'?'这笔订单已完成模拟退款':'这笔订单已有售后记录';description=names[r.status]+'，可直接查看本次申请的进度。';action='<button class="btn btn-primary" data-refund="'+E(r.request_id)+'">查看售后进度</button>'}
    else if(q.decision==='eligible'){heading='当前符合退款申请条件';description='核对商品和金额并明确提交后，申请进入客服人工审批；所有金额都需审核。';action='<button class="btn btn-primary" id="prepare-button" '+(!state.workspace?.writes_enabled?'disabled':'')+'>申请退款</button>'}
    else if(q.decision==='need_more_info'){heading='需要先核实这些信息';description=d.missing.join('、')+'尚未核实。您可先提交待核实申请，客服核实并审批通过后才可继续；目前不代表符合退款资格。';action=d.can_apply?'<button class="btn btn-primary" id="prepare-button" '+(!state.workspace?.writes_enabled?'disabled':'')+'>申请退款 · 待核实</button>':'<button class="btn btn-secondary" data-help-category="verification">请客服协助核实</button>'}
    else{heading='当前不符合本版退款条件';description=d.reasons.join(' ');action='<button class="btn btn-secondary" data-view="policy">查看退款政策</button>'}
    box.innerHTML='<div class="product-hero"><div class="product-icon">'+U.icon(o.category==='electronics'?'headphones':'box')+'</div><div><div class="product-name">'+E(o.item)+'</div><div class="product-number">订单 #'+o.order_id+'</div></div><div class="product-price">'+U.money(cents(o))+'</div></div><div class="facts-grid"><div><div class="fact-label">订单状态</div><div class="fact-value">'+pill(o.order_status)+'</div></div><div><div class="fact-label">商品类型</div><div class="fact-value">'+categoryName(o.category)+'</div></div><div><div class="fact-label">购买日期</div><div class="fact-value">'+U.date(o.order_date)+'</div></div><div><div class="fact-label">签收日期</div><div class="fact-value">'+U.date(o.receipt_date)+'</div></div></div><div class="customer-next-step '+(!r&&q.decision==='ineligible'?'danger':!r&&q.decision==='need_more_info'?'warning':'')+'"><h3>'+E(heading)+'</h3>'+E(description)+'</div><div class="customer-order-actions">'+action+'<button class="btn btn-secondary" data-material-order="'+o.order_id+'" data-material-request="'+E(r?.request_id||'')+'">'+(r&&!['accepted','pending_approval'].includes(r.status)?'查看核实材料':'提交图片 / 凭证')+'</button><button class="btn btn-secondary" data-help-category="order">咨询这笔订单</button></div><details style="margin-top:18px"><summary class="small muted">查看本商品的逐项条件</summary><div class="customer-checks">'+d.checks.map(c=>'<div class="customer-check '+c.state+'">'+U.icon(c.state==='pass'?'check':c.state==='fail'?'close':'help')+'<div><strong>'+E(c.title)+'</strong><p>'+E(c.detail)+'</p></div></div>').join('')+'</div></details><p class="customer-scope">'+E(d.route_description)+'<br>按北京时间 '+U.date(q.evaluated_date)+' 核对，正式提交时会重新检查。</p>'}
  async function applyToOrder(id){setView('chat');await lookup(id);const d=state.selected;if(!d||String(d.order.order_id)!==String(id))return;if(d.current_request)return openRefund(d.current_request.request_id);if(d.can_apply)return prepare();U.toast((d.reasons||[]).join(' ')||'这笔订单尚不满足提交条件，请查看页面说明。',true)}
  let lookupId=0;
  async function lookup(id){if(!/^\d+$/.test(String(id)))return U.toast('请输入正确的订单号。',true);const seq=++lookupId;$('order-input').value=id;state.selected=null;$('order-content').innerHTML=U.empty('正在查看订单','正在核对本商品适用的条件。','refresh',true);try{const d=await U.api('/orders/'+id+'/service-options');if(seq!==lookupId)return;await U.post('/conversations/'+encodeURIComponent(state.cid)+'/order',{order_id:Number(id)});if(seq!==lookupId)return;state.selected=d;renderOrder()}catch(error){if(seq!==lookupId)return;state.selected=null;$('order-content').innerHTML=U.empty('暂时无法查看这笔订单',errorText(error),'shield',true)}}
  function renderServices(){const refunds=state.serviceTab==='refunds';document.querySelectorAll('[data-service-tab]').forEach(n=>n.classList.toggle('active',n.dataset.serviceTab===state.serviceTab));const rows=refunds?state.refunds:state.tickets;$('services-list').innerHTML=rows.length?rows.map(r=>refunds?'<article class="card customer-service-item"><div><div class="service-tag">退款申请</div><h2>订单 #'+r.order_id+' · '+E(state.orders.find(o=>o.order_id===r.order_id)?.item||'商品退款')+'</h2><p>'+U.money(r.amount_cents)+' · 提交于 '+U.date(r.accepted_at,true)+'</p></div><div class="row">'+pill(r.status)+'<button class="btn btn-secondary btn-sm" data-refund="'+E(r.request_id)+'">查看进度</button></div></article>':'<article class="card customer-service-item"><div><div class="service-tag">'+E(r.category_label)+(r.order_id?' · 订单 #'+r.order_id:'')+'</div><h2>'+E(r.subject)+'</h2><p>更新于 '+U.date(r.updated_at,true)+'</p></div><div class="row"><span class="pill '+(r.status==='waiting_customer'?'amber':r.status==='resolved'?'green':'')+'">'+E(r.status_label)+'</span><button class="btn btn-secondary btn-sm" data-ticket="'+E(r.ticket_id)+'">进入会话</button></div></article>').join(''):U.empty(refunds?'还没有退款申请':'还没有人工会话',refunds?'先选择订单、核对适用条件；明确确认后才会产生申请。':'遇到需要客服帮助的问题，可以提交咨询并在这里跟进。','receipt')}
  function refundTimeline(r){const manual=['1.1','1.2','1.3','1.3.1'].includes(r.policy_version)||r.amount_cents>100000||!!r.approval_decision||r.status==='pending_approval',steps=manual?['申请收到','客服审核','模拟处理','结果保存']:['申请收到','模拟处理','结果保存'];const index=r.status==='completed'?steps.length-1:manual?(r.status==='accepted'?0:r.status==='pending_approval'||['rejected','expired'].includes(r.status)?1:2):r.status==='accepted'?0:1;return '<div class="timeline">'+steps.map((v,i)=>'<div class="timeline-step '+(r.status==='completed'||i<index?'done':i===index?'current':'')+'"><span class="step-dot">'+(r.status==='completed'||i<index?U.icon('check'):i+1)+'</span>'+(['rejected','expired'].includes(r.status)&&i===index?names[r.status]:v)+'</div>').join('')+'</div>'}
  function renderRefund(r){state.modal={type:'refund',id:r.request_id,status:r.status};const descriptions={accepted:'申请已经保存，正在等待处理。',pending_approval:'客服正在等待核对这笔申请。您无需再次提交，决定和后续进度会显示在这里。',approved:'申请已通过审核，后台将继续模拟处理。',completed:'模拟处理结果已保存。本演示不发生真实资金转移。',rejected:'本次申请未通过，您可以查看客服意见；有疑问可提交人工咨询。',expired:'本次申请已超过等待期限。需要帮助时可提交人工咨询。',failed:'申请需要客服进一步核查，请勿重复提交。'};U.modal('订单 #'+r.order_id+' · 售后进度','<div data-refund-detail data-status="'+E(r.status)+'">'+pill(r.status)+refundTimeline(r)+'<div class="inline-notice">'+E(descriptions[r.status]||'请查看最新保存的处理记录。')+'</div><dl class="review-list"><dt>退款金额</dt><dd>'+U.money(r.amount_cents)+'</dd><dt>申请时间</dt><dd>'+U.date(r.accepted_at,true)+'</dd>'+(true?'<dt>审核截止</dt><dd>'+U.date(r.approval_deadline,true)+'</dd>':'')+'</dl>'+(r.approval?'<div class="customer-next-step"><h3>客服处理意见</h3><p>'+E(r.approval.note||'此历史记录未填写意见')+'</p><span class="small muted">'+U.date(r.approval.decided_at,true)+'</span></div>':'')+'<details class="customer-scope"><summary>申请凭证</summary><p>编号：'+E(r.request_id)+'<br>政策：'+E(r.policy_id)+' v'+E(r.policy_version)+'</p></details></div>','<button class="btn btn-secondary" data-material-order="'+r.order_id+'" data-material-request="'+E(r.request_id)+'">'+(['accepted','pending_approval'].includes(r.status)?'补充核实材料':'查看核实材料')+'</button><button class="btn btn-secondary" data-help-category="refund">需要帮助</button><button class="btn btn-primary" data-refresh-refund="'+E(r.request_id)+'">更新进度</button>')}
  async function openRefund(id){renderRefund(await U.api('/refunds/'+encodeURIComponent(id)))}
  function showEvidence(id){const d=state.evidence.get(id);if(!d)return;U.modal(d.section,'<div class="markdown answer-content">'+U.markdown(d.text)+'</div>','<button class="btn btn-primary" data-return-review>返回申请核对</button>',true)}
  function showReview(){const p=state.prepared;if(!p)return;state.modal={type:'review'};for(const d of p.evidence.results)state.evidence.set(d.clause_id,d);U.modal('核对退款申请','<p class="muted small">请核对这笔商品与金额。勾选并提交后才会受理申请。</p><div class="review-amount"><div>'+E(p.order.item)+' · 订单 #'+p.order.order_id+'</div><div class="amount">'+U.money(p.amount_cents)+'</div></div><dl class="review-list"><dt>退款范围</dt><dd>整笔商品实付金额</dd><dt>后续处理</dt><dd>'+'所有金额均等待客服人工审批'+'</dd><dt>当前资格</dt><dd>'+E(p.verification_required?'必要事实待核实，尚未确认符合条件':'已知事实符合条件，仍须人工审批')+'</dd></dl><div class="row wrap">'+p.evidence.results.map(d=>'<button class="chip" data-clause="'+E(d.clause_id)+'">'+E(d.section)+'</button>').join('')+'</div><label class="field-label" for="refund-reason">退款原因（选填）</label><textarea id="refund-reason" rows="2" maxlength="1000" '+(state.confirmed?'disabled':'')+' placeholder="说明您申请退款的原因，客服会据此跟进。">'+E(state.reason||'')+'</textarea><p class="small muted">提交的是退款申请，待核实不代表资格通过，审批通过不代表已完成。</p><label class="consent" style="margin-top:18px"><input id="consent-check" type="checkbox" '+(state.confirmed?'checked':'')+'><span>我确认对订单 <strong>#'+p.order.order_id+'</strong> 申请整笔退款 <strong>'+U.money(p.amount_cents)+'</strong>，理解当前为模拟处理。</span></label><div id="submit-error" class="error-box hidden" role="alert"></div>','<button class="btn btn-secondary" data-cancel-review>暂不提交</button><button class="btn btn-primary" id="confirm-submit" '+(state.confirmed?'':'disabled')+'>确认并提交申请</button>');$('refund-reason').oninput=()=>{state.reason=$('refund-reason').value;remember()};$('consent-check').onchange=()=>{$('confirm-submit').disabled=!$('consent-check').checked};$('confirm-submit').onclick=submitRefund}
  async function prepare(){if(!state.selected)return;const button=$('prepare-button');U.busy(button,true,'正在核对…');try{state.prepared=await U.post('/refunds/prepare',{conversation_id:state.cid,order_id:state.selected.order.order_id});state.key=crypto.randomUUID();state.confirmed=false;state.reason='';remember();showReview()}catch(error){U.toast(errorText(error),true)}finally{if(button.isConnected)U.busy(button,false)}}
  async function submitRefund(){if(!state.prepared||!$('consent-check').checked)return;const p=state.prepared,button=$('confirm-submit');U.busy(button,true,'正在提交…');try{const base={conversation_id:state.cid,order_id:p.order.order_id,confirmation_id:p.confirmation_id};if(!state.confirmed){await U.post('/refunds/confirm',{...base,amount_cents:p.amount_cents});state.confirmed=true;remember()}const r=await U.post('/refunds',{...base,idempotency_key:state.key,reason:state.reason||''});state.prepared=null;remember();await refresh();await lookup(r.order_id);renderRefund(r);U.toast('申请已经保存，可在售后进度中查看。')}catch(error){$('submit-error').textContent=errorText(error)+' 若提交后回复中断，可更新售后进度，或使用原提交重试。';$('submit-error').classList.remove('hidden');if(button.isConnected)U.busy(button,false)}}

  function updateChatMode(data){
    state.chatMode=data.mode;
    const human=data.mode==='human';
    $('chat-agent-title').textContent=human?'人工客服001':'DemoShop 智能客服';
    $('chat-mode-pill').textContent=human?(data.ticket_status==='open'?'等待回复':'人工接待'):'自动回复';
    $('chat-channel-note').textContent=human?'您正在与人工客服001对话。请直接发送问题，回复会自动显示在这里。':'智能客服为您解答，您也可以在这里转接人工客服001。';
    $('human-help-button').disabled=human||state.handoffBusy||!state.workspace.writes_enabled;
    $('human-help-button').innerHTML=U.icon('user')+(human?'已转接人工客服001':'需要人工帮助');
    $('return-to-ai').classList.toggle('hidden',!human);$('return-to-ai').disabled=state.chatBusy||!state.workspace.writes_enabled;
    $('message-input').placeholder=human?'向人工客服001发送消息…':'描述您的问题，例如：订单102能申请退款吗？';
    $('message-input').setAttribute('aria-label',human?'发送给人工客服001的消息':'咨询问题');
    $('clear-conversation').disabled=human||state.chatBusy;
    $('clear-conversation').title=human?'请先结束人工会话，再清理对话':'清理当前对话';
  }
  function renderChatEvents(force=false){
    const box=$('messages'),bottom=box.scrollHeight-box.scrollTop-box.clientHeight<90,oldTop=box.scrollTop;
    box.replaceChildren();
    if(!state.chatEvents.length)welcome();else for(const m of state.chatEvents)addMessage(m.body,m.role==='customer',m);
    box.scrollTop=force||bottom?box.scrollHeight:oldTop;
  }
  async function syncChat(force=false){
    if(!state.cid||(!force&&(state.chatBusy||state.chatPolling)))return;
    const request={cid:state.cid,version:state.chatVersion};state.chatPolling=request;let changed=false,data;
    try{
      do{
        data=await U.api('/conversations/'+encodeURIComponent(request.cid)+'/timeline?after='+state.chatCursor);
        if(request.version!==state.chatVersion||request.cid!==state.cid)return;
        const ids=new Set(state.chatEvents.map(m=>m.event_id));
        for(const m of data.events)if(!ids.has(m.event_id)){state.chatEvents.push(m);ids.add(m.event_id);changed=true}
        state.chatCursor=Math.max(state.chatCursor,data.cursor);
      }while(data.has_more);
      updateChatMode(data);if(changed||force)renderChatEvents(force);
    }finally{if(state.chatPolling===request)state.chatPolling=null}
  }
  async function transferHuman(category='other',orderId=state.selected?.order.order_id){
    if(!state.cid)return;
    setView('chat');U.closeModal();state.modal=null;
    if(state.chatBusy){state.pendingHandoff={category,orderId};$('chat-channel-note').textContent='当前消息处理完成后，将转接人工客服001。';return}
    if(state.chatMode==='human'){$('message-input').focus();return}
    if(state.handoffBusy)return;state.handoffBusy=true;$('human-help-button').disabled=true;$('chat-channel-note').textContent='正在转接人工客服001…';
    try{await U.post('/conversations/'+encodeURIComponent(state.cid)+'/handoff',{category,order_id:orderId?Number(orderId):null});await syncChat(true);$('message-input').focus()}
    catch(error){await syncChat(true).catch(()=>{});if(state.chatMode!=='human')U.toast(errorText(error),true)}
    finally{state.handoffBusy=false;$('human-help-button').disabled=state.chatMode==='human'||!state.workspace.writes_enabled}
  }
  async function endHuman(){
    if(state.chatBusy||state.handoffBusy)return;
    const b=$('return-to-ai');U.busy(b,true,'正在结束…');
    try{await U.post('/conversations/'+encodeURIComponent(state.cid)+'/end-human',{});await syncChat(true);await refresh();$('message-input').focus()}
    catch(error){U.toast(errorText(error),true)}finally{if(b.isConnected){U.busy(b,false);b.classList.toggle('hidden',state.chatMode!=='human')}}
  }


  async function openTicket(id){
    if(state.chatBusy)return U.toast('请先等待当前消息发送完成。');
    const data=await U.post('/tickets/'+encodeURIComponent(id)+'/open-chat',{});
    U.closeModal();state.modal=null;setView('chat');await conversation(false,data.conversation_id);$('message-input').focus();
  }
  function renderNotifications(){$('notification-list').innerHTML=state.notifications.length?state.notifications.map(n=>'<article class="card customer-service-item customer-message-item '+(!n.read?'unread':'')+'"><div><h2>'+(!n.read?'<span class="customer-unread-dot"></span>':'')+E(n.title)+'</h2><p>'+E(n.body)+'</p><p>'+U.date(n.created_at,true)+'</p></div><button class="btn btn-secondary btn-sm" data-notification="'+E(n.id)+'">查看详情</button></article>').join(''):U.empty('暂时没有新消息','申请进度与客服回复会显示在这里。','chat');const count=state.notifications.filter(n=>!n.read).length;$('message-count').textContent=count;$('message-count').classList.toggle('hidden',!count)}
  async function loadPolicy(){if(state.library)return renderPolicy();$('policy-content').innerHTML=U.empty('正在读取正式政策','请稍候。','book');try{state.library=await U.api('/policy/library');renderPolicy()}catch(error){$('policy-content').innerHTML=U.empty('政策暂时无法读取',errorText(error),'book')+'<button class="btn btn-secondary" id="retry-policy">重新读取</button>';$('retry-policy').onclick=loadPolicy}}
  function renderPolicy(){if(!state.library)return;const allPolicyIds=state.library.clauses.map(d=>d.clause_id),groups={electronics:allPolicyIds.filter(id=>id!=='POL-013'),general:allPolicyIds.filter(id=>id!=='POL-004'),process:allPolicyIds.filter(id=>!['POL-001','POL-002','POL-003','POL-004','POL-013'].includes(id))},query=$('policy-search').value.trim().toLowerCase();let docs=state.library.clauses.filter(d=>(state.policyFilter==='all'||groups[state.policyFilter].includes(d.clause_id))&&(d.section+' '+d.text).toLowerCase().includes(query));$('policy-content').innerHTML='<p class="customer-scope" style="margin-bottom:14px">DemoShop 退款政策 v'+E(state.library.policy_version)+' · 生效日期 '+U.date(state.library.effective_from)+'</p>'+docs.map(d=>'<details class="customer-policy-clause" data-policy-clause="'+E(d.clause_id)+'"><summary>'+E(d.section)+'</summary><div class="markdown answer-content">'+U.markdown(d.text)+'</div></details>').join('');if(!docs.length)$('policy-content').innerHTML=U.empty('没有找到对应条款','请尝试其他关键词；不能据此推定服务资格。','book')}

  async function sendMessage(e){
    e.preventDefault();if(state.chatBusy||state.handoffBusy)return;
    const text=$('message-input').value.trim();if(!text)return;
    const cid=state.cid,version=state.chatVersion,selected=state.selected?.order.order_id??null;
    const retry=state.retryMessage;
    const nonce=retry&&retry.cid===cid&&retry.text===text&&retry.selected===selected?retry.nonce:crypto.randomUUID();
    state.retryMessage={cid,text,selected,nonce};state.chatBusy=true;
    $('send-message').disabled=true;$('new-conversation').disabled=true;$('clear-conversation').disabled=true;$('return-to-ai').disabled=true;$('chat-send-error').classList.add('hidden');
    if($('messages').querySelector('.customer-welcome'))$('messages').replaceChildren();
    addMessage(text,true).classList.add('pending-message');$('message-input').value='';
    const pending=state.chatMode==='ai'?addMessage('正在查看您的问题…'):null;
    $('messages').scrollTop=$('messages').scrollHeight;
    try{
      const data=await U.post('/chat',{conversation_id:cid,message:text,selected_order_id:selected,client_message_id:nonce});
      if(version!==state.chatVersion)return;
      state.retryMessage=null;pending?.remove();await syncChat(true);
      for(const d of [...(data.policy_evidence?.results||[]),...(data.service_evidence?.results||[])])state.evidence.set(d.clause_id,d);
      if(data.order)await lookup(data.order.order_id);
      if(data.eligibility?.order)await lookup(data.eligibility.order.order_id);
      if(data.support_action){const b=document.createElement('button');b.className='chip';b.dataset.helpCategory=data.support_action.category;b.dataset.supportOrder=data.support_action.order_id||'';b.textContent='转接人工客服001';$('messages').lastElementChild?.querySelector('.message-body')?.append(b)}
      if(data.confirmation){state.prepared=data.confirmation;state.key=crypto.randomUUID();state.confirmed=false;state.reason='';remember();showReview()}
      if(data.request){await refresh();renderRefund(data.request)}
    }catch(error){
      if(version!==state.chatVersion)return;
      pending?.remove();await syncChat(true).catch(()=>{});$('message-input').value=text;
      $('chat-send-error').textContent=error.body?.error==='model_failure'?'智能回复暂时不可用，可稍后重试或转人工客服。':'发送结果暂未确认。您可直接重试，同一条消息不会重复保存。';$('chat-send-error').classList.remove('hidden');
      if(error.body?.request){await refresh();renderRefund(error.body.request)}
    }finally{
      state.chatBusy=false;$('send-message').disabled=false;$('new-conversation').disabled=false;$('clear-conversation').disabled=state.chatMode==='human';$('return-to-ai').disabled=!state.workspace.writes_enabled;
      if(state.pendingHandoff){const next=state.pendingHandoff;state.pendingHandoff=null;await transferHuman(next.category,next.orderId)}else $('message-input').focus();
    }
  }

  async function refresh(){
    if(state.refreshing)return;state.refreshing=true;
    try{
      const [orders,refunds,tickets,notifications]=await Promise.all([U.api('/orders'),U.api('/refunds'),U.api('/tickets'),U.api('/notifications')]);
      state.orders=orders;state.refunds=refunds;state.tickets=tickets;state.notifications=notifications;renderOrders();renderServices();renderNotifications();
      if(state.selected){const o=orders.find(o=>o.order_id===state.selected.order.order_id);if(o&&['order_status','receipt_date','customer_damage','label_intact','category','power_state','defect_status'].some(k=>o[k]!==state.selected.order[k]))await lookup(o.order_id)}
      if(state.modal?.type==='refund'&&document.querySelector('[data-refund-detail]')){const r=refunds.find(r=>r.request_id===state.modal.id);if(r&&r.status!==state.modal.status)renderRefund(r)}
    }catch(error){U.toast(errorText(error),true)}finally{state.refreshing=false}
  }
  document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.view)setView(b.dataset.view);if(b.hasAttribute('data-start-refund')){setView('orders');$('page-title').textContent='选择订单并申请退款';$('page-subtitle').textContent='选择本人订单，核对金额并明确提交；所有金额均须客服人工审批。'}if(b.dataset.applyOrder)applyToOrder(b.dataset.applyOrder).catch(e=>U.toast(errorText(e),true));if(b.dataset.order){setView('chat');lookup(b.dataset.order)}if(b.dataset.consultOrder){setView('chat');lookup(b.dataset.consultOrder).then(()=>{$('message-input').value='请帮我查询订单'+b.dataset.consultOrder+'的售后条件。';$('message-input').focus()})}if(b.dataset.refund)openRefund(b.dataset.refund).catch(e=>U.toast(errorText(e),true));if(b.dataset.refreshRefund)openRefund(b.dataset.refreshRefund).catch(e=>U.toast(errorText(e),true));if(b.dataset.ticket)openTicket(b.dataset.ticket).catch(e=>U.toast(errorText(e),true));if(b.dataset.serviceTab){state.serviceTab=b.dataset.serviceTab;renderServices()}if(b.dataset.policyFilter){state.policyFilter=b.dataset.policyFilter;document.querySelectorAll('[data-policy-filter]').forEach(n=>n.classList.toggle('active',n===b));renderPolicy()}if(b.dataset.helpCategory)transferHuman(b.dataset.helpCategory,b.dataset.supportOrder||state.selected?.order.order_id);if(b.dataset.ask){$('message-input').value=b.dataset.ask;$('chat-form').requestSubmit()}if(b.dataset.materialOrder){state.modal={type:'attachments'};window.DemoAttachments.customer(Number(b.dataset.materialOrder),state.cid,b.dataset.materialRequest||null).catch(e=>U.toast(errorText(e),true));}if(b.dataset.notification){const n=state.notifications.find(n=>n.id===b.dataset.notification);if(n)U.post('/notifications/read',{notification_id:n.id}).then(()=>{n.read=true;renderNotifications();return n.type==='ticket'?openTicket(n.target_id):openRefund(n.target_id)}).catch(e=>U.toast(errorText(e),true))}if(b.dataset.clause){if(/^(SVC|CAT)-/.test(b.dataset.clause)&&state.evidence.has(b.dataset.clause)){const d=state.evidence.get(b.dataset.clause);U.modal(d.section,'<p class="small muted">'+E(d.policy_id)+' v'+E(d.policy_version)+' · 演示商家资料</p><div class="markdown answer-content">'+U.markdown(d.text)+'</div>','<button class="btn btn-primary" data-dismiss>关闭</button>')}else if(state.prepared)showEvidence(b.dataset.clause);else{setView('policy');loadPolicy().then(()=>{const d=document.querySelector('[data-policy-clause="'+b.dataset.clause+'"]');if(d){d.open=true;d.scrollIntoView({block:'center',behavior:'smooth'})}})}}if(b.hasAttribute('data-return-review'))showReview();if(b.hasAttribute('data-cancel-review')){if(!state.confirmed){state.prepared=null;remember()}state.modal=null;U.closeModal()}if(b.hasAttribute('data-dismiss')){state.modal=null;U.closeModal()}if(b.id==='prepare-button')prepare()});
  $('lookup-form').onsubmit=async e=>{e.preventDefault();const b=$('lookup-button');U.busy(b,true,'查询中');try{await lookup($('order-input').value.trim())}finally{U.busy(b,false)}};$('orders-search').oninput=renderOrders;$('policy-search').oninput=renderPolicy;$('chat-form').onsubmit=sendMessage;$('message-input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('chat-form').requestSubmit()}};$('new-conversation').onclick=()=>conversation(true).catch(e=>U.toast(errorText(e),true));$('clear-conversation').onclick=async()=>{try{await U.api('/history?conversation_id='+encodeURIComponent(state.cid),{method:'DELETE'});state.chatVersion++;state.chatPolling=null;state.chatEvents=[];state.chatCursor=0;state.selected=null;renderOrder();await syncChat(true)}catch(e){U.toast(errorText(e),true)}};$('refresh-button').onclick=async()=>{await refresh();await syncChat(true).catch(e=>U.toast(errorText(e),true))};$('return-to-ai').onclick=endHuman;
  async function init(){U.icons();try{state.workspace=await U.api('/workspace');$('user-label').textContent='我的账户 · '+state.workspace.user_id;if(!state.workspace.writes_enabled){$('global-notice').classList.remove('hidden');$('global-notice').textContent='当前可咨询和查看记录，申请提交暂未开放。'}await refresh();await conversation();setInterval(()=>{if(!document.hidden)refresh()},6000);setInterval(()=>{if(!document.hidden)syncChat().catch(()=>{})},1500)}catch(error){$('order-content').innerHTML=U.empty('暂时无法连接服务','请确认售后服务已启动，然后刷新页面。','warning');U.toast(errorText(error),true)}}
  init();
})();
