# DemoShop 项目 1 使用指南

在 VS Code 选择「文件 → 打开文件夹」，打开 `DemoShop_Project1` 这一层。前端页面在 `frontend`，Python 服务在 `backend`。完成页面、接口和业务验收后，生成根目录的 `SOURCE_INDEX.md`，用于按功能查找文件和函数。

| 目录或文件 | 内容 |
| --- | --- |
| [frontend/customer/](frontend/customer/) | 客户页的聊天、查单和退款交互 |
| [frontend/staff/](frontend/staff/) | 客服会话、审批、材料核实和任务页 |
| [frontend/policy/](frontend/policy/) | 政策问答、资料和评测网页 |
| [frontend/shared/](frontend/shared/) | 客户和客服页共用的静态资源 |
| [backend/business/](backend/business/) | 客户和客服接口、聊天 Agent、订单、退款和人工会话 |
| [backend/policy/](backend/policy/) | 政策接口、正式资料、检索与回答 |
| [project1-local.ps1](project1-local.ps1) | 准备和启动项目所用的 PowerShell 脚本 |
| [.vscode/launch.json](.vscode/launch.json) | 按 F5 时 VS Code 如何启动客户后端 |

## 第一次启动

在 VS Code 点「终端 → 新建终端」，确认使用 PowerShell。以下命令都从 `DemoShop_Project1` 根目录运行。

首次准备运行环境，等待终端出现 `Prepared`。如果旧版政策服务正在运行，先在它的启动终端按 `Ctrl+C`，让脚本在服务停止时复制索引。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\project1-local.ps1 -Action Prepare
```

在第一个终端启动政策服务，等 `18001` 开始监听。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\project1-local.ps1 -Action StartPolicy
```

保留第一个终端。在第二个终端启动客户和客服服务。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\project1-local.ps1 -Action StartBusiness
```

| 本地网址 | 打开什么 |
| --- | --- |
| [客户页](http://127.0.0.1:18000) | 聊天、订单、退款申请及进度 |
| [政策中心](http://127.0.0.1:18001) | 政策条款、问答与检索评测 |
| [客服后台](http://127.0.0.1:18002) | 人工会话、附件核实、审批与任务记录 |

## 从新目录验收

保持两个启动终端运行，在第三个终端执行以下命令。它检查三个服务、页面引用的静态文件、演示订单、跨服务政策读取及 BM25、E5、BGE 是否生效。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\project1-local.ps1 -Action Verify
```

- 在客户页发「你好」，然后打开「我的订单」。新库在首次准备时生成了日期较新的演示订单 201，可用于核对金额、确认和提交退款。在客服页批准后，回到客户页核对模拟退款进度。若签收已超过政策期限，按页面提示确认实际资格。
- 在客户页点击「需要人工帮助」，在客服页回复，再回到客户页检查同一会话里的消息。核实附件时使用演示材料。

## 熟悉源码时从网页下断点

1. 如果第二个终端正在运行 `StartBusiness`，在里面按 `Ctrl+C`，让 VS Code 使用 `18000`。政策服务和数据库可继续运行。
2. 在 [业务 main.py](backend/business/reliable_refunds/main.py) 搜索 `def chat_workflow`。把光标放在函数内第一行 `trace=Trace(...)`，按 `F9`，确认行号左侧出现红点。
3. 按 `F5`，选择 **DemoShop: customer service**。打开 [客户页](http://127.0.0.1:18000)，新建会话并发送「你好」。
4. VS Code 停住后，在「调试控制台」输入 `body.message`，看网页送来了什么。然后按 `F5` 继续。

## 验收后生成源码索引

完成自动检查和业务验收后，用最初的搬运脚本发布源码索引。它会核对索引中的文件路径，再将索引放到新目录根层。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File 'D:\MyPython_code\agent-learning\outputs\Copy-DemoShopProject1.ps1' -Action PublishIndex -Target 'D:\MyPython_code\DemoShop_Project1'
```

## 结束运行

在服务终端按 `Ctrl+C`。如果客户服务由 VS Code 启动，按 `Shift+F5` 停止。需要关闭演示数据库时，从项目根目录执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\project1-local.ps1 -Action StopDatabase
```

