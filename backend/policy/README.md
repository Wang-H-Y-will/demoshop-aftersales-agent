> Current retrieval (2026-11-12, module7): BM25 + E5 RRF with BGE-Reranker-v2-M3 is active by default. TF-IDF remains explicit; BGE-M3 Embedding is not integrated. See latest implementation records.

> Earlier reranker trial (2026-11-12): BGE replaced overlap while TF-IDF was still the retrieval default. See the module7 update above for the current retrieval selection.

> 2026-11-12: PostgreSQL migration and preprocessing v2 are active. TF-IDF/vector remains default; lexical overlap reranking is enabled per user request. BGE-M3 Embedding is pending.

> PostgreSQL migration active (2026-11-12). See docs/IMPLEMENTATION_STATUS.md. SQLite notes below describe legacy/offline usage. Default retrieval remains TF-IDF.

> U16（2026-11-09）：现行资料1.3.1；附件审核已接入业务项目。当前本机仅验证Python3.12。启动脚本不需反复输入数据库地址，所有金额仍人工审批。[本轮实现及实测限制](docs/RAG与附件.md)。

# DemoShop 政策 RAG 与证据服务

2026-11-09 U15当前：资料扩为政策20、服务32、商品16，共68父条目/136向量片段，版本1.2。冻结240题，其中150可回答（简单90、多轮60）及歧义/缺失/超范围各30；四种检索同题比较，正常范围/路由、引用诊断和选择性分解已更新。详见[RAG扩展与异常日志](docs/RAG扩展.md)、[逐题模拟问题](data/RAG模拟题240.md)。下方U14等为历史阶段。

当前入口：`python -m scripts.evaluate_rag_v2 --split all`（本项目.venv，无模型调用）；`python -m scripts.verify_rag_v2_real --limit 8`是单独真实生成抽样。正式默认仍为E5/Chroma，query_rewrite_enabled=true；TF-IDF本题集原始覆盖与效率最好，不把检索结果写成最终回答准确率。

2026-11-09 U14：当前政策为 **v1.1**。新增112题、56组场景的版本绑定RAG验证，分开原始排名、证据补齐、HTTP路由与真实生成；旧26/200题和历史结果保留，不再套用到现行版本。政策中心“检索评测”读取新结果。详见 [RAG验证与异常记录](docs/RAG验证.md)。

当前离线评测入口（无模型费用）：

~~~powershell
.\.venv\Scripts\python.exe -m scripts.evaluate_rag_v2 --split all
.\.venv\Scripts\python.exe -m scripts.verify_rag_isolation
~~~

真实模型抽样入口为 `python -m scripts.verify_rag_generation`，不属于日常启动或离线测试；本轮提供方裁判调用返回HTTP402后已停止调用，未知用量不填零。正式服务启动方法不变；重启政策服务并Ctrl+F5可查看新评测页。

2026-11-08 U10：业务端语义分类HTTP400、超范围误判及识别故障兜底已修复。本项目政策、索引和模型适配未改；新增只读后台页面核验脚本，阶段记录同步。[根因与本机验证](docs/INTENT_FAILURE_FIX.md)。

2026-11-08 U9：独立问答、HTTP回答、评审及显式重试的生成调用均通过统一包装采集用量；失败/缺usage保留未知，模拟调用单独标识。观测侧车为artifacts/agent_usage/policy.sqlite，不保存订单事实；`.\.venv\Scripts\python.exe -m scripts.inspect_usage`可只读查看。业务端任务入口为客服8002的“任务与用量”。价格未核验时显示未计价。[实测与异常记录](docs/TOOL_TASK_USAGE_IMPLEMENTATION.md)、[口径及边界](docs/TOOL_TASK_USAGE_GUIDE.md)。

2026-11-08 U8：政策回答、服务回答和评审Prompt集中于`app/prompts`，登记角色、版本、哈希；类型配置位于`config/runtime.json`。保留非秘密`.env`兼容，显式环境变量优先，不再把本地配置或凭据写入其他进程变量。服务Prompt当前1.0.1明确引用格式，原1.0.0保留可回退。只读自检：`.\.venv\Scripts\python.exe -m scripts.inspect_runtime`。操作与边界见[管理说明](docs/PROMPT_CONFIG_GUIDE.md)。

2026-11-08 U7：正式取证链路加入保留原问的同义词/意图焦点query rewrite、检索支持门槛和目录字段缺失检查。semantic使用实际余弦分数的启发式门槛0.62；关键词/TF-IDF使用独立词法覆盖门槛，两种分值不是正确概率。低支持、缺失规格或不完整证据时不生成确定结论。原POL退款政策、版本及正式索引不改。

业务项目的80场景Agent评测会经真实HTTP访问本项目E5/Chroma；受控生成与12场景真实DeepSeek抽样分开记录。[评估口径及原始证据](docs/AGENT_EVALUATION.md)、[实施与异常日志](docs/AGENT_IMPLEMENTATION_LOG.md)已同步；200题历史检索评测继续保留，不能代替端到端生成评估。

基于 [zakard114/policy-refund-agent](https://github.com/zakard114/policy-refund-agent) 的本机改造。正式政策为 demo-shop-refund v1.2；使用固定修订版 intfloat/multilingual-e5-small 和本地持久化 Chroma。保留 keyword、原 TF-IDF vector、原 RRF hybrid 用于比较；它们不等于新语义检索。

本项目只维护政策、版本、索引和证据。订单事实、资格执行、申请/审批/退款状态统一来自可靠售后项目。原 mock_orders 文件是历史资料，运行入口不再读取；/answer 不允许 use_tools=true。原始 README 与 MIT 声明保留在 [docs/UPSTREAM_README.md](docs/UPSTREAM_README.md)，未改署名或删除许可证文件。

## 启动

~~~powershell
Set-Location 'D:\MyPython_code\policy-refund-agent-main'
.\scripts\start_local.ps1
~~~

打开 http://127.0.0.1:8001；/health、/search、/answer、/docs 可用。独立问答为单轮，展示历史不等于跨轮记忆。

页面已升级为与售后工作台一致的政策中心：政策问答、正式条款资料库、已保存的检索评测。新增 /library 与 /evaluation/latest 提供真实资料；回答支持安全Markdown与条款跳转。升级后重启服务并强制刷新页面。

浏览器验收使用隔离的无头Edge，不连接用户已有标签：python -m scripts.verify_workspace_ui；加 --real-policy-model 时仅政策回答调用一次真实模型，其余生成明确使用受控模拟。

复用本项目 .venv。现有 .env 仅保存模型、DeepSeek 地址和非秘密开关；密钥继续读取 Windows 环境 DEEPSEEK_API_KEY。日常启动不下载模型、不重建索引、不连接未配置的 PostgreSQL 日志库。服务只绑定 loopback。

新机器复现依赖：

~~~powershell
py -3.12 -m uv sync --locked --cache-dir .cache/uv
.\.venv\Scripts\python.exe -m app.build_semantic_index --download-model
~~~

已有缓存/模型时：

~~~powershell
.\.venv\Scripts\python.exe -m app.build_semantic_index
~~~

正式持久目录为本项目 data/chroma。模型缓存为 .cache/huggingface/hub；模型修订记录在 data/embedding_model.json，索引指针在 data/semantic_index.json。文档使用 passage: 前缀、查询使用 query: 前缀；384 维、归一化。真实 tokenizer 超长输入明确拒绝；按 H3 分块，回答证据扩展为完整父条款。模型或政策哈希不匹配时拒绝旧索引，需要人工审阅后显式建库。

## 搜索示例

~~~powershell
$body = @{
  query = '电子产品通电且确认缺陷，可以申请退款吗'
  method = 'semantic'
  use_llm = $false
  policy_id = 'demo-shop-refund'
  policy_version = '1.2'
  category = 'electronics'
  max_context_tokens = 8000
} | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8001/search' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
~~~

响应包含完整原文、条款、版本、哈希、实际方法及索引/embedding 修订。evidence_origin 区分检索命中与政策关联补取。预算采用保守 Unicode 字符估算并明确标注，不把字符等同真实 token。预算不足时 evidence_complete=false，不截断例外后给确定结论。

/answer 的 retrieved_evidence 是候选，citations 只包含模型实际输出的有效引用。真实 token 数位于 tokens。政策外、版本冲突、证据不足及模型降级分别表达；HTTP 200 不能单独证明生成成功。

## 固定题单与检查

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
.\.venv\Scripts\python.exe -m scripts.evaluate_rag_v2 --split all
~~~

U14历史112题保存至 data/rag_validation_v1_1.json：74题开发、38题分组挑战，六组检索/改写对照保存至 artifacts/rag_validation。旧26/200题仅适用于v1.0，原始结果保存在artifacts/evaluation；旧命令遇到版本不一致会明确拒绝。旧 app.evaluate、m2_*、旧评测数据及云部署材料为历史路线，不能代表当前版本验证。

[逐阶段实施记录](docs/IMPLEMENTATION_STATUS.md) · [文件变更](docs/CHANGES.json) · 业务项目 docs/LOCAL_RUNBOOK.md 提供两项目完整启动与恢复说明。
# 2026-11-08 当前增量：服务知识与中文检索

正式退款政策仍为demo-shop-refund v1.0的8条/32子片段。用户另行授权为虚构DemoShop拟定了[data/demoshop_service_standard.md](data/demoshop_service_standard.md)与[data/demoshop_catalog.md](data/demoshop_catalog.md)：20条服务规范、8条公开商品资料；独立E5/Chroma集合保存48个新增片段。合计3份来源、36条资料、80片段。新资料用于咨询，不能修改退款资格、订单金额、审批或执行状态；不承诺真实库存、物流或维修已接入。

新增 `/knowledge/library`、`/knowledge/search`；无显式政策ID的服务咨询自动使用新资料。原带policy_id的 `/search` 仍严格使用原退款政策。`/answer` 的服务问题支持SVC/CAT引用；资料库展示全部36条。售后项目经HTTP只读调用新服务资料工具。

中文词法基线修复为NFKC标准化、中文单字/双字特征与英数词，零向量不返回任意排名；原keyword、TF-IDF及二者RRF保留。新增semantic_hybrid才表示关键词+E5的RRF，不能与旧hybrid混称。正式默认仍是semantic，未假定混合检索必然更好。

在本目录使用自己的虚拟环境复现：

```powershell
.\.venv\Scripts\python.exe -m scripts.build_service_knowledge
.\.venv\Scripts\python.exe -m scripts.evaluate_extended
.\.venv\Scripts\python.exe -m scripts.verify_customer_portals
```

仅在明确审阅源文件改动后，构建命令才加`--review-sources`登记新哈希。200题是合成题，按86个场景组隔离分组，原26题保留legacy；记录检索/证据指标，未批量测生成准确率，未做外部盲测。实际文件、命令、失败与剩余边界见docs/IMPLEMENTATION_STATUS.md的U6。

# U11 关键词审核补充

2026-11-08：售后项目已改为精确指令＋DeepSeek候选语义复核＋确定性引用/否定约束。132题全部真实审核，模型129/132、最终路由132/132，属于固定模拟回归，不能当作生产准确率。题单和逐题证据集中在业务项目data/intent_audit_132.json及artifacts/intent_audit/20261108T145340Z；本项目scripts/verify_keyword_ui.py执行隔离页面验证。详细原因、调用/Token、命令和限制见[关键词日志](docs/关键词日志.md)。政策仍在8001，文档/索引/模型适配和原启动方式保持兼容。

# U12 退款澄清修复

售后输入“退款”现先追问订单/原因，补订单后继续同一任务；缺订单与真实越权分别记录。10轮真实链路及3项Edge通过，政策平台8001和正式索引不变。[根因、失败记录及验证](docs/退款澄清.md)。

# U13 当前退款流程（2026-11-09）

正式退款政策、服务/目录及本地索引更新为v1.1：所有金额退款均须人工审批，客户可在8000申请待核实，客服在8002核实并单独审批。政策平台仍在8001。原v1.0文档/指针保存于data/archive，旧Chroma集合保留。启动不需新增参数；已有服务可用本项目scripts/restart_local.ps1加载更新。[实际修改和验证](docs/申请与审批.md)。


- [三类评测与88任务](docs/评测升级.md)：当前端到端、轨迹、延迟/Token及安全评测入口，包含评分修订、真实/受控区别与失败明细。
