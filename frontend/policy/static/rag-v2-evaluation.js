/* Actual saved retrieval results; this view never starts experiments or models. */
window.DemoRagV2Evaluation=async function(box){
  const U=window.DemoUI,E=U.escape,pct=v=>Number.isFinite(v)?(v*100).toFixed(1)+'%':'—';
  const fraction=v=>v?.denominator?`${v.count}/${v.denominator} (${pct(v.rate)})`:'不适用';
  const labels={tfidf:'中文 TF-IDF',e5_original:'E5 · 不追加扩展词',e5_rewrite:'E5 · 概念扩展',e5_keyword_rrf:'关键词 + E5 RRF · 概念扩展'};
  box.innerHTML=U.empty('读取240题分组评测','不调用模型，不重跑实验。','chart');
  try{
    const result=await U.api('/evaluation/rag-v2/latest'),s=result.summary;
    let html='<div class="notice-strip">'+E(s.cases)+' 道模拟题，其中 '+E(s.answerable)+' 道可回答。简单问答90、多轮追问60、歧义30、知识缺失30、超范围30。真实检索与HTTP检查，不代表240题真实模型回答准确率。'+(result.corpus_current?'':' 本记录已过时，请重新验证。')+'</div>';
    html+='<section class="card"><div class="card-header"><h2>四种检索方式 · 同题比较</h2></div><div class="table-wrap"><table class="metric-table"><thead><tr><th>方法</th><th>Top5必要证据齐全</th><th>补取后必要证据齐全</th><th>回答/澄清/拒答分流</th><th>平均检索耗时</th></tr></thead><tbody>';
    for(const [arm,data] of Object.entries(s.metrics)){
      const r=data.all;html+='<tr><td>'+E(labels[arm])+'</td><td>'+E(fraction(r.raw_complete5))+'</td><td>'+E(fraction(r.final_necessary_complete))+'</td><td>'+E(fraction(r.outcome_correct))+'</td><td>'+E((r.latency_s.mean*1000).toFixed(1))+' ms</td></tr>';
    }
    html+='</tbody></table></div><div class="card-footer">原始召回与关联补取分别计算；四组共用范围判断、历史指代与任务拆解。字符预算不是真实Token。时延仅为本机串行暖检索。</div></section>';
    for(const [key,title] of [['simple','简单问答'],['multi_turn','多轮追问'],['ambiguous','歧义问题'],['knowledge_missing','知识缺失'],['out_of_scope','超范围']]){
      html+='<section class="card" style="margin-top:18px"><div class="card-header"><h2>'+E(title)+'</h2></div><div class="table-wrap"><table class="metric-table"><thead><tr><th>方法</th><th>必要证据齐全 @5</th><th>分流符合题单</th><th>误放行</th><th>可答题误拒</th></tr></thead><tbody>';
      for(const [arm,data] of Object.entries(s.metrics)){const r=data[key];html+='<tr><td>'+E(labels[arm])+'</td><td>'+E(fraction(r.raw_complete5))+'</td><td>'+E(fraction(r.outcome_correct))+'</td><td>'+E(fraction(r.false_acceptance))+'</td><td>'+E(fraction(r.false_refusal))+'</td></tr>'}
      html+='</tbody></table></div></section>';
    }
    html+='<div class="notice-strip" style="margin-top:18px">运行 '+E(result.run_id)+' · 政策v'+E(s.policy.policy_version)+' · 开发者可见模拟挑战集，不是外部盲测。多轮题实际重放前置用户问题；没有把参考答案塞进历史。完整问题、失败项与引用生成抽样保存在本机评测目录。</div>';
    box.innerHTML=html;box.dataset.loaded='true';
  }catch(error){box.innerHTML=U.empty('240题结果暂不可读','当前完整评测尚未完成或服务需要重启；不会用旧版数字替代。','chart')}
};
