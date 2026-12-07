/* Read-only benchmark presentation. No model calls and no invented statistics. */
window.DemoRagEvaluation=async function(box){
  if(window.DemoRagV2Evaluation){await window.DemoRagV2Evaluation(box);return;}
  const U=window.DemoUI,E=U.escape;
  const pct=v=>Number.isFinite(v)?(100*v).toFixed(1)+'%':'未判定';
  const ratio=v=>v?.denominator?`${v.count}/${v.denominator} (${pct(v.rate)})`:'无此类题';
  box.innerHTML=U.empty('正在读取当前政策的验证记录','只读取已保存的检索实验，不调用模型。','chart');
  try{
    const result=await U.api('/evaluation/rag/latest'),s=result.summary;
    const labels={keyword_raw:'中文关键词 · 原问',keyword_rewrite:'中文关键词 · 改写',tfidf_raw:'中文 TF-IDF · 原问',semantic_raw:'E5 语义 · 原问',semantic_rewrite:'E5 语义 · 改写',semantic_hybrid_rewrite:'关键词 + E5 RRF · 改写'};
    let html='<div class="notice-strip">模拟题单 '+E(s.case_count)+' 题 / '+E(s.family_count)+' 个场景组。挑战集为开发者可见，不能视为外部盲测。下表只报告检索与证据，不代表完整回答正确率。'+(result.corpus_current?'':' 语料已变更：此记录已过时。')+'</div>';
    for(const [key,title] of [['dev_policy','开发集 · 退款政策'],['dev_service','开发集 · 服务与商品'],['challenge_policy','挑战集 · 退款政策'],['challenge_service','挑战集 · 服务与商品']]){
      html+='<section class="card" style="margin-bottom:18px"><div class="card-header"><h2>'+E(title)+'</h2></div><div class="table-wrap"><table class="metric-table"><thead><tr><th>方法</th><th>必要条款 Recall@5</th><th>全部必要条款 @5</th><th>最终证据齐全</th><th>不可答题误放行</th><th>可答题误拒</th></tr></thead><tbody>';
      for(const [arm,data] of Object.entries(s.arms)){
        const r=data[key];if(!r?.n)continue;
        html+='<tr><td>'+E(labels[arm]||arm)+'</td><td>'+pct(r.raw['5'].required_recall)+'</td><td>'+pct(r.raw['5'].complete)+'</td><td>'+E(ratio(r.final_required_complete))+'</td><td>'+E(ratio(r.false_acceptance))+'</td><td>'+E(ratio(r.false_refusal))+'</td></tr>';
      }
      html+='</tbody></table></div><div class="card-footer">原始召回与关联补取分别计算；预算完整不等于回答正确。</div></section>';
    }
    html+='<section class="card"><div class="card-body"><h3>实验边界</h3><p>运行 '+E(result.run_id)+'；真实本地 E5 / Chroma，六组对照。生成评估另存为小样本记录；本页不把离线检索指标当作真实模型通过率。</p><p>问题 SHA256：<span class="mono">'+E(s.dataset_sha256)+'</span></p><p>HTTP 检查：'+E(s.http_contract.count)+' 题；请求错误 '+E(s.http_contract.http_errors)+'。原始题单、失败原因和耗时保存在本机 artifacts/rag_validation 对应目录。</p><p>时延为单机串行暖查询，模型冷加载单列；不是并发或生产性能。</p></div></section>';
    box.innerHTML=html;box.dataset.loaded='true';
  }catch(error){box.innerHTML=U.empty('当前RAG验证记录暂不可读','请先运行新的离线评测命令；旧版结果仍在历史目录，不能冒充现行政策结果。','chart')}
};
