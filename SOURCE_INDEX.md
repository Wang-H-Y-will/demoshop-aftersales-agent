# DemoShop 项目 1 源码索引

先按你感兴趣的功能找一条路线。打开表中的文件，在 VS Code 按 `Ctrl+F` 搜索函数名。光标放在函数体中要观察的语句上，按 `F9` 下断点。浏览器中的 JavaScript 用开发者工具的「源代码」页下断点，Python 用 VS Code 下断点。[启动和调试操作](README.md)

## 按功能找入口

| 我想看什么 | 在网页做什么 | 从哪个文件和函数开始 |
| --- | --- | --- |
| 一句话从哪里进后端 | 客户页发送「你好」 | [customer.js](frontend/customer/assets/customer.js) 的 `sendMessage()` → [main.py](backend/business/reliable_refunds/main.py) 的 `chat_workflow()` |
| 为什么提示补订单号 | 新建客户会话，发送「我要退款」 | [main.py](backend/business/reliable_refunds/main.py) 的 `understand()` → [agent_tasks.py](backend/business/reliable_refunds/agent_tasks.py) 的 `classify()` 和 `resolve_order()` |
| 订单信息与退款资格怎么查 | 客户页「我的订单」→「查看条件与售后」 | [customer.js](frontend/customer/assets/customer.js) 的 `lookup()` → [main.py](backend/business/reliable_refunds/main.py) 的 `order_service_options()` → [eligibility.py](backend/business/reliable_refunds/eligibility.py) 的 `evaluate()` |
| 一笔退款申请在哪里保存 | 客户页核对符合条件的订单，明确确认并提交 | [customer.js](frontend/customer/assets/customer.js) 的 `prepare()` 和 `submitRefund()` → [business.py](backend/business/reliable_refunds/business.py) 的 `prepare()`、`confirm()`、`submit()` |
| 客服批准后怎么接着处理 | 客服页打开待审批申请，执行审批 | [staff_main.py](backend/business/reliable_refunds/staff_main.py) 的 `decide()` → [business.py](backend/business/reliable_refunds/business.py) 的 `Store.decide()` → [runtime.py](backend/business/reliable_refunds/runtime.py) 的 `dispatch_once()` 和 `refund_workflow()` |
| 政策条款怎么搜出来 | 在政策中心问「电子产品已经通电且确认有缺陷，可以退款吗」 | [api.py](backend/policy/app/api.py) 的 `answer_endpoint()` → [evidence.py](backend/policy/app/evidence.py) 的 `search_evidence()` → [hybrid_lanes.py](backend/policy/app/hybrid_lanes.py) 的 `fuse_lanes()` 和 [rerank.py](backend/policy/app/rerank.py) 的 `apply_rerank()` |
| 人工客服如何接管聊天 | 客户页点「需要人工帮助」，在客服页回复 | [main.py](backend/business/reliable_refunds/main.py) 的 `human_handoff()` → [service_chat.py](backend/business/reliable_refunds/service_chat.py) 的 `handoff()` → [staff_main.py](backend/business/reliable_refunds/staff_main.py) 的 `reply()` |
| 图片从上传到客服核实经过什么 | 客户上传凭证，客服在申请详情核对材料 | [attachments.js](frontend/shared/attachments.js) → [attachment_api.py](backend/business/reliable_refunds/attachment_api.py) → [attachments.py](backend/business/reliable_refunds/attachments.py) → [staff_main.py](backend/business/reliable_refunds/staff_main.py) 的 `verify()` |

客户的聊天、查询入口可用默认的 VS Code 调试配置。此配置关闭退款等写操作入口。跟提交、审批等会写库的路径时，使用已初始化的独立演示环境，并核对当前订单是否还能申请。

## 客户与客服网页

| 文件 | 打开后能看到什么 |
| --- | --- |
| [customer.html](frontend/customer/customer.html) | 客户页面的结构。聊天输入框、订单区、政策区和消息区都在这里定义。 |
| [customer.js](frontend/customer/assets/customer.js) | 连接页面操作与后端接口，处理发送、订单选择、核对退款、时间线与页面更新。 |
| [system.js](frontend/shared/system.js) | 公共 `api()` 和 `post()` 封装、格式化和交互组件。想知道 JS 怎样发送 HTTP 请求，从 `api()` 看起。 |
| [staff.html](frontend/staff/staff.html) 与 [staff.js](frontend/staff/assets/staff.js) | 客服页面结构及审批、核实、人工回复等交互。 |
| [attachments.js](frontend/shared/attachments.js) | 客户和客服两侧的附件交互。 |
| [staff_tasks.html](frontend/staff/staff_tasks.html) 与 [task-monitor.js](frontend/staff/assets/task-monitor.js) | 「任务与用量」页面及其数据加载。 |

## 聊天和 Agent

| 文件 | 主要工作 |
| --- | --- |
| [main.py](backend/business/reliable_refunds/main.py) | 客户 FastAPI 路由、聊天流程、LangGraph 节点、工具注册和最终回复。看 `chat_workflow()` 的 `body.message` 和 `owner`，再到 `understand()` 看 `decision`。 |
| [agent_tasks.py](backend/business/reliable_refunds/agent_tasks.py) 与 [intent_router.py](backend/business/reliable_refunds/intent_router.py) | 分类、生成任务步骤、确定所需订单和工具范围。意图规则见 [intent_rules.json](backend/business/config/intent_rules.json)。 |
| [tool_contracts.py](backend/business/reliable_refunds/tool_contracts.py) | 工具参数约定。要看参数检查何时发生，回到 [main.py](backend/business/reliable_refunds/main.py) 的 `execute_tools()`。 |
| [answer_guard.py](backend/business/reliable_refunds/answer_guard.py) 与 [task_progress.py](backend/business/reliable_refunds/task_progress.py) | 核对回答的依据和任务实际完成情况。 |
| [history.py](backend/business/reliable_refunds/history.py)、[context_budget.py](backend/business/reliable_refunds/context_budget.py) 与 [checkpoints.py](backend/business/reliable_refunds/checkpoints.py) | 整理发给模型的历史、分配上下文预算、保存 LangGraph 会话检查点。 |
| [service_chat.py](backend/business/reliable_refunds/service_chat.py) 与 [support.py](backend/business/reliable_refunds/support.py) | AI 与人工模式切换、客服工单和统一的聊天时间线。 |
| [agent_trace.py](backend/business/reliable_refunds/agent_trace.py) 与 [task_ledger.py](backend/business/reliable_refunds/task_ledger.py) | 按请求记录执行阶段，以及任务、模型和工具调用的状态与用量。 |
| [prompts/manifest.json](backend/business/reliable_refunds/prompts/manifest.json) 与 [prompt_registry.py](backend/business/reliable_refunds/prompt_registry.py) | 查看当前聊天及意图提示词版本，以及程序如何加载版本。 |

## 订单 退款与权限

| 文件 | 主要工作 |
| --- | --- |
| [customer_service.py](backend/business/reliable_refunds/customer_service.py) | 把订单、资格结果和已有申请整理成客户页面可以直接展示的信息。 |
| [eligibility.py](backend/business/reliable_refunds/eligibility.py) | 根据签收日期、商品和订单事实判断退款资格。首个断点放在 `evaluate()`，看 `order`、`reasons`、`missing`。 |
| [business.py](backend/business/reliable_refunds/business.py) | `Store` 操作数据库，处理归属校验、退款确认、提交与审批事务。查归属看 `_order()`，找申请首次写入看 `submit()`。 |
| [staff_main.py](backend/business/reliable_refunds/staff_main.py) 与 [staff_access.py](backend/business/reliable_refunds/staff_access.py) | 客服 FastAPI 路由、客服会话访问与权限检查。 |
| [attachment_api.py](backend/business/reliable_refunds/attachment_api.py) 与 [attachments.py](backend/business/reliable_refunds/attachments.py) | 上传、预览、下载、归属校验和客服材料引用。 |
| [runtime.py](backend/business/reliable_refunds/runtime.py) | 运行 DBOS 退款工作流。收到审批后继续，执行模拟退款。查程序中断后的补投递看 `dispatch_once()`。 |
| [schema.py](backend/business/reliable_refunds/schema.py) 与 [database_backend.py](backend/business/reliable_refunds/database_backend.py) | 业务表结构和数据库访问适配。 |
| [demo_orders_v1.json](backend/business/data/demo_orders_v1.json) 与 [rule_manifest.json](backend/business/data/rule_manifest.json) | 用来初始化演示库的订单和业务侧核对的政策版本。实时订单状态从数据库读取。 |

## 政策和 RAG 检索

| 文件 | 主要工作 |
| --- | --- |
| [policy_client.py](backend/business/reliable_refunds/policy_client.py) 与 [knowledge_client.py](backend/business/reliable_refunds/knowledge_client.py) | 业务服务通过 HTTP 读取政策和服务知识，并核对返回的版本与证据。 |
| [index.html](frontend/policy/index.html) 与 [app.js](frontend/policy/static/app.js) | 政策中心页面结构和问答请求。 |
| [api.py](backend/policy/app/api.py) | 政策中心 FastAPI 入口。看 `/search` 走 `search_endpoint()`，看网页生成回答走 `answer_endpoint()`。 |
| [rag_pipeline.py](backend/policy/app/rag_pipeline.py) 与 [retrieval_plan.py](backend/policy/app/retrieval_plan.py) | 决定搜索哪类资料，根据问题改写或拆解检索查询。 |
| [evidence.py](backend/policy/app/evidence.py) 与 [service_evidence.py](backend/policy/app/service_evidence.py) | 组装政策或服务证据，检查相关性和必需条款是否齐全。 |
| [bm25.py](backend/policy/app/bm25.py)、[embeddings.py](backend/policy/app/embeddings.py) 与 [semantic_store.py](backend/policy/app/semantic_store.py) | BM25 找词面相近的内容，E5 把文字变成向量，Chroma 按向量相似度搜索。 |
| [hybrid_lanes.py](backend/policy/app/hybrid_lanes.py) 与 [rerank.py](backend/policy/app/rerank.py) | 合并两路名次，再用 BGE 给候选重排。首个断点可放在 `fuse_lanes()` 的 `ranking = rrf_fuse(...)`，看 `lexical_ranks` 和 `dense_ranks`。 |
| [llm.py](backend/policy/app/llm.py) 与 [citation_validation.py](backend/policy/app/citation_validation.py) | 调用模型生成政策回答并核对条款引用。 |
| [ingest.py](backend/policy/app/ingest.py)、[knowledge.py](backend/policy/app/knowledge.py) 与 [chunking.py](backend/policy/app/chunking.py) | 读取已审核的资料并切分，准备供索引使用的文本。 |
| [active_index.py](backend/policy/app/active_index.py) 与 [index_manifest.json](backend/policy/data/index_manifest.json) | 确定运行时使用哪一版政策和知识索引。 |
| [退款政策](backend/policy/data/refund_policy.md)、[服务规范](backend/policy/data/demoshop_service_standard.md) 与 [商品目录](backend/policy/data/demoshop_catalog.md) | 三类可直接阅读的正式原文。查某条 `POL`、`SVC` 或 `CAT` 引用时，可在对应文件搜编号。 |

## 启动和配置

| 文件 | 从这里找什么 |
| --- | --- |
| [project1-local.ps1](project1-local.ps1) | 准备运行资源、启动政策服务或业务服务的顺序。 |
| [serve_local.py](backend/business/scripts/serve_local.py) | 如何从业务端同时启动客户和客服两个 Python 进程。 |
| [业务 runtime.json](backend/business/config/runtime.json) 与 [政策 runtime.json](backend/policy/config/runtime.json) | 服务端口、检索方法、模型和运行参数。业务侧如何读数据库地址见 [local_config.py](backend/business/reliable_refunds/local_config.py)。 |
| [launch.json](.vscode/launch.json) | VS Code 客户后端调试配置。 |

### 工作区里的运行文件

完成 `Prepare` 后，两套 `.venv` 用于保存各自的 Python 依赖。`.runtime` 保存独立 PostgreSQL 和运行资料，`backend/policy/.cache` 保存本地模型，`backend/policy/data/chroma` 保存向量索引，`backend/policy/artifacts` 保存评测页面需要的摘要。从网页功能追代码时，优先打开上表中的源码文件。
