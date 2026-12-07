> Current retrieval (2026-11-12, module7): BM25 + E5 RRF with BGE-Reranker-v2-M3 is active by default. TF-IDF remains explicit; BGE-M3 Embedding is not integrated. See latest implementation records.

> Earlier reranker trial (2026-11-12): BGE replaced overlap while TF-IDF was still the retrieval default. See the module7 update above for the current retrieval selection.

> 2026-11-12: PostgreSQL migration and preprocessing v2 are active. TF-IDF/vector remains default; lexical overlap reranking is enabled per user request. BGE-M3 Embedding is pending.

> PostgreSQL migration active (2026-11-12). See docs/IMPLEMENTATION_STATUS.md. SQLite notes below describe legacy/offline usage. Default retrieval remains TF-IDF.

> U16（2026-11-09）：现行资料1.3.1；附件审核已接入业务项目。当前本机仅验证Python3.12。启动脚本不需反复输入数据库地址，所有金额仍人工审批。[本轮实现及实测限制](docs/RAG与附件.md)。

# DemoShop 智能客服与售后

2026-11-09 U15：RAG资料与验证扩容，现行政策1.2共20条；服务/目录48条，总68父条目/136片段。150道可回答题、五类共240题，四检索同题比较；客户政策页各分类已覆盖新条款。旧申请/规则、全金额人工审批与固定数据库保留。详情见[实施与异常日志](docs/RAG扩展.md)。启动仍用原脚本，重启后Ctrl+F5。

2026-11-09 U13当前流程：客户在8000顶部“申请退款”或订单卡片申请，核对金额并明确提交；所有金额均须客服人工审批。订单110可提交待核实申请，客服在8002记录实际核实结果与依据，资格符合后再单独审批，模型不能核实或批准。咨询不会创建退款申请。政策/索引/Prompt已同步v1.1，旧1.0留档。[实际修改、验证和操作](docs/申请与审批.md)。

2026-11-08 U12：修复输入“退款”却收到通用安全拒绝的问题。只给主题先追问订单/原因，补订单后接续同一任务；模型猜订单会停止并请求补充，真正越权仍拦截。新增10轮真实完整链路和3项真实模型Edge验证通过。原132题仅代表意图路由检查，不能据此证明端到端100%。[实际根因与修复](docs/退款澄清.md)。启动方式不变，刷新页面后新发消息验证。

2026-11-08 U11：不再凭单字“退”等信号确定诉求。精确完整指令直达，业务候选/否定/多意图/未知表达交DeepSeek语义复核，随后校验订单引用和安全边界。132道模拟问题已逐题真实审核：模型复核129/132，最终路由132/132；这是已用于迭代的固定回归，不能称生产准确率。题单在[data/intent_audit_132.json](data/intent_audit_132.json)，逐题结果在artifacts/intent_audit/20261108T145340Z/逐题结果.csv。[关键词日志](docs/关键词日志.md)包含原因、实际调用、Token增量、失败及限制。无参数启动方式不变。

客户/客服平台一起重启：在本项目PowerShell运行`.\scripts\restart_local.ps1`，自动核验并停止本项目旧进程，再复用原环境启动8000/8002；政策8001独立运行。无需激活虚拟环境或重复填写数据库变量。新入口的实测与原18表保留证据：artifacts/local_launcher/20261108T122223Z/result.json。`-WhatIf`仅核验，不重启。

2026-11-08 U10：修复语义分类的DeepSeek HTTP400兼容问题，改用JSON模式及分类Prompt1.0.1。明确无关问题说明服务范围；分类服务失败显示等待重试，避免要求用户补订单号。后台补齐安全错误类别与历史失败状态展示，原失败日志/未知用量保留。7例真实边界回归、原80场景受控回归与新增故障断言已通过。[根因、实测和复验](docs/INTENT_FAILURE_FIX.md)。

2026-11-08 U9：补齐13项工具Schema及选择评估、跨轮任务待办、模型全路径用量和业务结果账本。打开 http://127.0.0.1:8002 进入客服身份，点击“任务与用量”，可查看各项任务的计划、调用、错误、未知消耗与真实业务状态；客户页面不显示这些运营数据。等待补充/确认/审批不计为完成，失败缺少usage不填零。原15表保留，三张观测表采用已验证增量迁移，无参数启动方式不变。[实测与异常记录](docs/TOOL_TASK_USAGE_IMPLEMENTATION.md)、[操作和指标口径](docs/TOOL_TASK_USAGE_GUIDE.md)。

2026-11-08 U8：核心Prompt已按角色/版本/SHA256管理，运行参数统一由`config/runtime.json`与类型模型校验；原固定数据库仍在`data/local_runtime.json`。已有环境变量和无参数启动方式兼容，密钥仅来自环境。只读自检：`.\.venv\Scripts\python.exe -m scripts.inspect_runtime`；Prompt验证：`-m scripts.manage_prompts validate`。方案、优先级和回退步骤见[管理说明](docs/PROMPT_CONFIG_GUIDE.md)。

2026-11-08 U7：在原聊天框新增“识别诉求→澄清/拆解→查询本人订单与知识→受限工具→证据回答→自检/拒答”的任务链路。含糊问题先澄清；查询不能代替资金确认。每轮返回trace_id，节点及异常类型记录在artifacts/agent_logs/events.jsonl；不记录密钥、原始提示词或工具参数。

可直接试：“我要退款”→提供订单号；“算一下0.1+0.2”；“店里有哪些商品”；“这款耳机的实时库存是多少”。实时库存、支付到账或缺少正式规格的问题会说明缺口。公开网页仅允许顺丰/EMS官网的安全HTTPS只读抓取，不能查私人运单或任意网址。财务操作继续使用原明确确认、资格规则、幂等和审批。

80个代表性**模拟**场景/96轮输入已完成受控回归，另有12场景/14轮真实DeepSeek抽样。指标、分母、首次失败与限制见[评估报告](docs/AGENT_EVALUATION.md)，实际节点和异常修复见[实施日志](docs/AGENT_IMPLEMENTATION_LOG.md)。受控模型结果不是生产准确率。

2026-11-08 U6：人工结束后，智能客服会读取本次会话的人工对话资料，能够继续理解刚才讨论的商品和问题。资料按用户/会话隔离，带作者与来源编号并受长度预算约束；它不替代订单事实、审批决定或用户确认。商品咨询无需先选订单；涉及当前订单状态和办理资格仍重新查业务记录。

另增加只读 `tool_search_service_knowledge`，经HTTP查询政策项目中用户授权拟定的DemoShop服务规范与公开商品目录。可询问“这家店有哪些商品？”“电子产品维修支持多久？”“换货运费由谁承担？”。目录价不作为订单退款金额，未接入的库存、物流、换货和维修执行不作虚构承诺。原退款政策与规则保持不变。

基于 [DBOS 开源示例](https://github.com/dbos-inc/dbos-demo-apps/tree/main/python/reliable-refunds-langchain) 的本机增量改造。保留 DeepSeek、LangGraph 检查点、DBOS 持久工作流；新增确定性退款规则、身份/会话隔离、明确确认、幂等、审批与恢复。所有退款均为本地模拟，无真实支付、无真实邮件。

政策文档、版本及正式语义索引集中在另一个项目；本项目通过 HTTP 消费证据。当前部署为 Windows / Python 3.12 / SQLite。上游许可证元信息声明 MIT；原始 README 已保留在 [docs/UPSTREAM_README.md](docs/UPSTREAM_README.md)。

## 启动

先在政策项目终端运行：

~~~powershell
Set-Location 'D:\MyPython_code\policy-refund-agent-main'
.\scripts\start_local.ps1
~~~

另开终端启动业务项目：

~~~powershell
Set-Location 'D:\MyPython_code\dbos-demo-apps-main\python\reliable-refunds-langchain'
.\scripts\start_local.ps1
~~~

用户售后中心：http://127.0.0.1:8000。独立客服后台：http://127.0.0.1:8002。业务启动脚本自动启动这两个独立HTTP应用，Ctrl+C同时停止；数据库仍为同一个固定业务库。政策项目继续运行在8001，用户在售后中心内阅读政策，不必进入政策检索评测页面。

两个启动脚本复用各自的 .venv，读取现有 Windows DEEPSEEK_API_KEY，不打印或复制密钥。脚本不初始化、不重置数据库。若终端策略不允许 ps1，可在同一目录按 [完整启动说明](docs/LOCAL_RUNBOOK.md) 的等价命令启动，不需改变系统策略。

只读演示：业务启动脚本加 -ReadOnly。此时模型不登记申请工具，退款写接口也关闭。受保护写入模式为启动脚本默认模式，确认必须经过页面用户操作；模型无法自行生成同意。

## 当前数据

默认数据库已固定为 artifacts/manual_acceptance.sqlite，保存在 data/local_runtime.json。启动服务、本地审批和增量迁移入口共享此配置，新终端无需设置 DBOS_DATABASE_URL。地址按项目绝对路径解析。显式环境变量仍可用于隔离测试。

历史 app_db.sqlite 原样保留，包含此前保留的5笔历史订单及新增101—112的12笔事实。此次固定默认库没有移动、合并或重置数据。日常按实际北京时间评估，固定边界测试才使用2026-11-06；因此104在2026-11-07已超期。

页面先查订单，再核对订单/金额/政策并点击确认提交申请。任何金额均进入客服审批队列；必要事实不足时为待核实申请，核实及人工批准前不得执行。原已完成历史结果保留。

客服审批只在独立后台 http://127.0.0.1:8002 完成；用户端不提供员工登录、审批页面或审批API：

1. 打开8002客服后台，点击“进入客服工作台”。
2. 选择申请，核对订单事实、金额、受理期限与资格；可点“查看完整政策依据”展开正式条款。
3. 填写审批意见，点击“批准继续处理”或“拒绝申请”，最后确认决定。
4. 批准后后台继续模拟处理；用户在8000的“售后进度”中查看结果和意见。

当前为**仅限本机的客服角色演示**，服务端固定账号STAFF001，不能替代正式员工登录。配置在data/local_runtime.json的staff_demo中。进入后使用8小时内有效的HttpOnly/SameSite会话及CSRF校验；退出撤销会话，服务重启后重新点击进入。审批人、意见与时间保存在原业务库；重复相同决定不覆盖记录，冲突决定被拒绝。只读模式禁用审批写入，订单事实变化或超时不能批准。

原CLI保留为本机维护工具；旧HTTP审批从用户端移除，不能使用旧凭据在8000审批。/reset继续禁用。客服后台只向已进入身份的同源页面开放受保护写入。

## 验证与记录

本轮Agent回归（自动起隔离库和政策子进程，不修改日常记录）：

~~~powershell
.\.venv\Scripts\python.exe -m scripts.evaluate_agent
.\.venv\Scripts\python.exe -m scripts.evaluate_agent --baseline
~~~

必要的少量真实模型复验使用同一命令加`--generation real --limit 12`，会调用现有DeepSeek。80题题单在data/agent_eval_80.json，逐题输入/输出、耗时、工具与评分在artifacts/agent_evaluation/<时间>/raw.json。查错：`python -m scripts.show_agent_trace <trace_id>`（使用本项目.venv）。

用户导航为智能客服、我的订单、售后进度、退款政策、消息；没有运营统计看板或客服后台入口。所选订单按商品类型、期限和金额展示条件，已完成/已有申请改为查看进度，信息不足可提交核实咨询。

人工与智能客服共用同一聊天框：在8000点击“需要人工帮助”，直接转接人工客服001，无需填写咨询表单或勾选确认。继续在原输入框发送问题，用户消息在右，智能/人工回复在左并标明身份。人工模式不调用AI；无人回复时显示等待，不生成假冒人工回复。客服在8002进入客服身份，选择“人工会话”，打开用户会话并发送消息，用户端自动同步。消息入口和售后记录也返回原聊天框。点击“结束人工，切回智能客服”可继续智能咨询，原记录保留。

会话模式与统一消息记录持久化；刷新、服务重启和已有咨询接续保留记录。消息发送与重试按幂等编号去重；主动转接只建立会话，不申请退款、不更改订单核实事实。退款的订单/金额核对与明确确认仍保留。首次加载新版本需重启业务启动脚本，并在用户端、客服端按Ctrl+F5。

正式政策只覆盖整笔模拟退款；换货、维修和物流目前是咨询入口，未接通执行系统，不会编造办理规则或状态。现有本地演示身份尚未接入正式客户/员工登录；持续可用性、真实支付与物流仍需真实业务系统配置。范围说明见[产品范围](docs/PRODUCT_SCOPE.md)。

自动验收现在只需一个Python入口，不受PowerShell脚本执行策略影响：

~~~powershell
.\.venv\Scripts\python.exe -m scripts.acceptance
~~~

它顺序运行下面两项，并保存汇总结果；测试身份、数据和端口与日常服务隔离。

~~~powershell
.\.venv\Scripts\python.exe -m scripts.run_regression
.\.venv\Scripts\python.exe -m scripts.verify_integration
~~~

第二条只对 artifacts 下的独立副本制造中断，使用真实 HTTP、真实 E5/Chroma、真实 DBOS；生成模型明确使用受控模拟。少量真实 DeepSeek 验证另见 scripts.verify_real_models，不混入离线测试。

页面验收在政策项目目录使用其Playwright虚拟环境：`python -m scripts.verify_customer_portals`及同命令加`--staff-decision reject`。每次启动用户/客服/政策三个真实HTTP应用和独立测试库，用隔离Edge验证跨端审批、同框人工转接/往返、消息方向与身份、丢失回复重试、服务重启、通知回到原会话、政策、归属、退款确认和手机布局。生成回答使用受控模拟；政策检索使用真实E5/Chroma。旧verify_workspace_ui入口转入新验收。不会审批日常申请。

- [完整启动与恢复说明](docs/LOCAL_RUNBOOK.md)
- [逐阶段实施状态](docs/IMPLEMENTATION_STATUS.md)
- [实际文件变更与哈希](docs/CHANGES.json)

不运行原 migrations.reset_database 或原重置说明。新增环境需要迁移时，只运行 python -m reliable_refunds.business --import-demo；重复执行不覆盖已有状态。恢复前先停服务、备份当前数据，使用相匹配的代码和数据库快照。不要把旧数据库与新代码混搭。

- [150题意图评测](docs/意图评测.md)：五类固定单标签题单，包含当前识别good/bad明细、真实DeepSeek同题新旧比较及12项失败，不等同端到端退款成功率。

- [三类评测与88任务](docs/评测升级.md)：当前端到端、轨迹、延迟/Token及安全评测入口，包含评分修订、真实/受控区别与失败明细。
