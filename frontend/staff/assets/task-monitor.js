(() => {
  'use strict';
  const U = DemoUI, E = U.escape, root = document.getElementById('task-root');
  let selected = null;
  const phases = {
    running: '处理中', completed: '已完成', closed: '会话已关闭', waiting_input: '等待补充或核实',
    waiting_confirmation: '等待用户确认', waiting_submission: '等待提交', waiting_approval: '等待人工审批',
    processing: '业务处理中', waiting_retry: '异常或步骤未完成', waiting_human: '等待人工回复',
    not_eligible: '不符合办理条件', refused: '已拒绝该请求', rejected: '申请已拒绝', expired: '已过期', failed: '处理失败',
    waiting_verification:'等待客服核实', pending: '待执行', skipped: '按业务结果跳过', blocked: '受阻', interrupted: '执行中断', needs_input: '等待补充订单，工具未执行'
  };
  const actions = {
    resolve_owned_order: '查询本人订单', retrieve_refund_policy: '取得退款证据', retrieve_service_knowledge: '取得服务资料',
    evaluate_eligibility: '判断退款资格', prepare_confirmation: '准备核对内容', confirm_user: '用户明确确认',
    submit_request: '提交申请', verify_order_facts:'客服核实商品事实', await_approval: '人工审批', execute_refund: '保存模拟退款结果',
    read_saved_request: '查询申请进度', validate_and_answer: '校验并答复', read_human_context: '接续人工记录',
    calculate: '计算', read_public_web: '读取官网', clarify_goal: '澄清用户诉求',
    retry_intent_classification: '恢复意图识别后重试', respond_smalltalk: '回应会话互动',
    refuse: '说明服务范围或安全边界', offer_human_handoff: '提供人工接待'
  };
  const goals = {ambiguous:'诉求待识别',out_of_scope:'超出店铺服务范围',unsafe:'安全边界拦截',
    orders:'查询订单',refund_policy:'咨询退款政策',refund_prepare:'办理退款',refund_status:'查询退款进度',
    service:'商品与售后咨询',human_service:'人工咨询',calculator:'计算',public_web:'官网信息',chitchat:'会话互动'};
  const dialogueActs={greeting:'问候',thanks:'致谢',goodbye:'结束本轮交谈',pause:'暂停交谈',cancel_refund:'询问撤回方式，未执行取消'};
  const errors = {thinking_tool_choice_incompatible:'思考模式与强制工具选择不兼容，需要修正请求配置',
    invalid_model_request:'模型请求参数或接口不兼容，需要检查配置',model_authentication_failed:'模型认证失败，需要检查服务配置',
    model_quota_unavailable:'模型服务额度不可用',model_rate_limited:'模型服务限流，可稍后重试',
    model_timeout:'模型请求超时，结果和消耗尚未确认',model_unavailable:'模型服务调用异常',
    invalid_classification_output:'分类结果格式不合要求，需要修复或重试',intent_review_disabled:'语义复核配置已关闭，当前不能放行业务候选',
    verified_order_selection_required:'尚未选定订单，应请用户提供或选择订单；这不是用户越权'};
  function errorInfo(c) {
    if (!c.error_code) return '—';
    const message=errors[c.error_category] || errors[c.error_code] || (c.error_code==='BadRequestError'?'模型请求被拒绝；旧记录未保留具体参数详情':c.error_code);
    return E(message)+(c.http_status?' · HTTP '+c.http_status:'')+'<div class="small muted">'+E(c.error_code)
      +(c.provider_error_code?' · '+E(c.provider_error_code):'')+(c.provider_request_id?' · 请求 '+E(c.provider_request_id):'')+'</div>';
  }
  const state = v => E(phases[v] || v);
  function usage(u) {
    const tokens = u.historical_usage_unknown ? '升级前用量未记录；已知部分 ' + u.known_tokens.total_tokens + ' Token'
      : u.total_tokens === null ? (u.unknown_usage_calls && !u.known_tokens.total_tokens ? 'Token用量未知（尚无可汇总信息），未知调用 ' + u.unknown_usage_calls + ' 次' : '已知部分 ' + u.known_tokens.total_tokens + ' Token，未知用量 ' + u.unknown_usage_calls + ' 次')
        + (u.simulated_model_calls ? '，模拟调用 ' + u.simulated_model_calls + ' 次' : '') : u.total_tokens + ' Token';
    const cost = u.cost_state === 'not_applicable' ? '无模型调用' : u.cost_state === 'simulated' ? '模拟，不计真实费用'
      : u.cost_state === 'estimated' ? E(u.cost_amount) + ' ' + E(u.cost_currency) + '（估算，非账单）'
      : u.cost_state.startsWith('unpriced') ? '未计价' : '未知';
    return '模型尝试 ' + u.model_attempts + ' 次 · 工具尝试 ' + u.tool_attempts + ' 次 · ' + tokens + ' · 金额：' + cost;
  }
  function details(d) {
    return '<button class="btn btn-secondary" id="task-back">返回列表</button>'
      + '<section class="card" style="margin-top:20px"><div class="card-body"><h2>任务 ' + E(d.task_id) + '</h2><p>'
      + state(d.status) + ' · ' + E(goals[d.goal] || d.goal) + (d.order_id ? ' · 订单 #' + d.order_id : '') + '</p><p>' + usage(d.usage)
      + '</p><p class="muted">' + (d.business_status ? '业务状态：' + E(d.business_status) + '（以原申请记录为准）' : '此任务尚未关联退款申请')
      + '</p>'+((d.result||{}).dialogue_act && d.result.dialogue_act!=='none'?'<p>会话意图：'+E(dialogueActs[d.result.dialogue_act]||d.result.dialogue_act)+'</p>':'')
      +((d.result||{}).rule_id?'<p class="small muted">路由来源：'+E(d.result.route_source||'')+' · '+E(d.result.rule_id)+'</p>':'')
      +((d.result||{}).error_code==='intent_classification_failed'?'<p role="status">意图识别发生系统故障，当前等待恢复或重试。此状态不表示用户缺少订单资料。'
        +((d.result||{}).state_correction?' 已按实际失败调用修正历史展示，原始日志和未知用量保留。':'')+'</p>':'')
      + '<h3>计划与待办</h3><ol>' + d.plan.map(s => '<li>' + E(actions[s.action] || s.action) + '：' + state(s.status)
        + (s.reason_code ? ' · ' + E(s.reason_code) : '') + '</li>').join('') + '</ol></div></section>'
      + '<section class="card" style="margin-top:20px"><div class="card-body"><h2>调用明细</h2><p class="muted">'
      + '不显示提示词、密钥或用户原始问题。错误后的未知用量不能解释为未扣费。</p><div class="table-wrap"><table id="task-calls">'
      + '<thead><tr><th>路径 / 工具</th><th>结果</th><th>耗时</th><th>用量</th><th>原因</th></tr></thead><tbody>'
      + d.calls.map(c => '<tr><td>' + E(c.name) + '<div class="small muted">' + E(c.kind) + ' · ' + E(c.trace_id) + '</div></td><td>'
        + state(c.status) + (c.authorization_blocked ? ' · 越权已拦截' : '') + '</td><td>' + (c.duration_ms ?? '—') + ' ms</td><td>'
        + (c.kind !== 'model' ? '不涉及模型Token' : c.usage_state === 'reported' ? E(c.total_tokens) + ' Token'
          : c.usage_state === 'simulated' ? '模拟调用' : '未知') + '</td><td>' + errorInfo(c) + '</td></tr>').join('')
      + '</tbody></table></div></div></section>';
  }
  async function load() {
    try {
      const session = await U.api('/staff/session');
      if (!session.active) {
        root.innerHTML = U.empty('请先进入客服身份', '任务记录只向客服后台开放。', 'shield') + '<a class="btn btn-primary" href="/">进入客服身份</a>';
        return;
      }
      if (selected) {
        root.innerHTML = details(await U.api('/staff/tasks/' + encodeURIComponent(selected)));
        document.getElementById('task-back').onclick = () => { selected = null; load(); };
        return;
      }
      const data = await U.api('/staff/tasks'), stats = data.statistics;
      root.innerHTML = '<section class="card" style="margin-top:20px"><div class="card-body"><h2>任务记录</h2>'
        + '<p id="task-statistics">已观测 ' + stats.observed_tasks + ' 项任务，完成 ' + stats.completed_tasks + ' 项。'
        + '等待、拒答、拒绝申请分别统计；此数不是回答准确率。</p><p class="muted">'
        + Object.entries(stats.by_status).map(([k,v]) => state(k) + ' ' + v).join(' · ') + '</p><p>' + usage(stats.usage) + '</p>'
        + '<div class="table-wrap">' + (data.tasks.length ? '<table id="agent-tasks"><thead><tr><th>任务 / 用户</th><th>目标</th><th>状态</th><th>调用与消耗</th><th></th></tr></thead><tbody>'
          + data.tasks.map(t => '<tr><td>' + E(t.task_id.slice(0,12)) + '…<div class="small muted">' + E(t.owner)
            + (t.order_id ? ' · #' + t.order_id : '') + '</div></td><td>' + E(goals[t.goal] || t.goal) + '</td><td>' + state(t.status) + '</td><td>'
            + usage(t.usage) + '</td><td><button class="btn btn-secondary btn-sm" data-task-id="' + E(t.task_id) + '">查看链路</button></td></tr>').join('')
          + '</tbody></table>' : U.empty('暂无观测记录', '用户开始一次新咨询或办理后，会在这里看到对应任务。', 'chat')) + '</div></div></section>';
    } catch (e) { root.textContent = '读取失败：' + e.message; }
  }
  root.addEventListener('click', e => { const b = e.target.closest('[data-task-id]'); if (b) { selected = b.dataset.taskId; load(); } });
  document.getElementById('task-refresh').onclick = load;
  load();
})();
