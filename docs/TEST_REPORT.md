# SIM-Monitor 测试与验证报告

日期：2026-12-18（Asia/Shanghai）

## 1. 自动化测试环境

- 后端 Python 3.12.7，FastAPI 0.162.0，Pydantic 2.13.0，APScheduler 3.11.2，httpx 0.28.1。
- 本地测试 venv 中 PyCryptodome 4.8.0（从已安装环境复用）；Docker 构建时安装 requirements 中解析到的 PyCryptodome 3.24.1。
- 前端 Node.js 24.16.0，Vite 6.4.6，Vue 3.5.47，Element Plus 2.x，ECharts 5.x。
- Docker 29.8.2，Docker Compose v5.5.1。

## 2. 后端自动化测试结果

命令：

```powershell
cd backend
$env:PYTHONPATH = "."
..\.venv\Scripts\python.exe -m pytest -q
```

结果：**75 passed**。

覆盖内容：

### 电信协议与解析

- `test_telecom_protocol.py`
  - 对比本项目 `TelecomClient.do_login` 与 `research/telecom-phone-device-id-tools` 的 `verify_device_id` 请求体：
    - 服务器与路径一致；
    - `deviceUid = "3" + phone`；
    - `androidId = caesar(device_id, +2)`；
    - `authentication = caesar(password, +2)`；
    - `phoneNum` / `userLoginName = caesar(phone, +2)`；
    - `loginType = "4"`、`systemVersion = "15.4.0"`、`isChinatelecom = "0"`；
    - `attach = "iPhone"`、`shopId = "20002"`、`source = "110003"`、`sourcePassword = "Sid98s"`；
    - RSA 明文为 `iPhone 14 15.4.0{device_id[:12]}{phone}{timestamp}{password}0$$$0.`。
  - 非法 DeviceId 在发起网络请求前失败。
  - `qryImportantData` / `userFluxPackage` 的官方 URL、Token、Caesar 手机号、`attach=test`、`headerInfos.code=userFluxPackage` 等关键字段正确。
  - 非官方域名被 transport 拒绝。
  - `3006` 设备未信任、登录无 Token、Token 失效 `X201` 均正确分类。
- `test_parser.py`
  - 使用与真实验证结果一致的结构（余额 24.90 元、400 MB 总流量、1 个流量包 2 条产品）验证规范化输出。
  - 流量单位 KB/MB/GB 转换、超流量和降速流量分支。
  - 缺少 `balanceInfo` / `flowInfo` 或流量包结构时抛出解析错误，不编造数据。

### 查询业务

- `test_query_service.py`
  - 查询成功时写入 `query_history`、`package_history`，更新账户最新余额/流量/套餐数量。
  - 数据库原始凭证列不包含明文服务密码、DeviceId 或 Token，且可正确解密。
  - `X201` 触发自动重新登录，使用新 Token 重试查询，并记录重登标志。
  - `3006` 标记 `auth_invalid`，保留上一次成功余额/流量数据。
  - 解析失败和流量包解析失败均不覆盖上一次成功数据。
  - 多账户批量查询时，一个账户网络失败不会阻断后续账户；执行顺序保持串行。
- `test_onboarding_service.py`
  - 授权会话 10 分钟过期。
  - 重复短信请求被拒绝，验证码尝试次数上限生效。
  - 短信发送失败后刷新滑块可重置失败状态并重新尝试。

### 认证与安全

- `test_crypto_security.py`
  - AES-256-GCM 加解密、篡改检测、错误密钥拒绝、弱密钥拒绝。
  - Argon2 设置/校验、连续失败锁定、CSRF 校验、改密后旧 Session 失效；管理员密码允许任意非空字符串（最长 128 字符），1 位密码也可正常设置和登录。
  - Session 过期失效、日志敏感信息脱敏；验证 Uvicorn access log 的 5 元组参数在脱敏后保持可格式化。
- `test_auth_api.py`
  - 首次设置、Cookie HttpOnly/SameSite=Strict、CSRF 必需、401 未认证保护、登录锁定、改密、安全响应头。

### 账户、调度、通知、备份 API

- `test_accounts_api.py` / `test_management_api.py`
  - 完整账户添加流程（mock 电信协议）：滑块 -> 短信 -> 服务密码 -> 可信登录 -> 首次查询 -> 保存账户。
  - 响应不包含 DeviceId、Token 或服务密码；数据库凭证加密。
  - 手动查询、仪表盘、历史查询、趋势数据、历史详情和流量包明细。
  - 停用/启用、备注、软删除、恢复、永久删除及历史级联清理。
  - 重新授权更新现有账户凭证而不新增重复账户。
  - 定时任务配置、下次执行、手动全部查询、执行记录。
  - 通知设置校验、测试通知失败/成功记录、事件列表。
  - 系统状态、保留期限、备份创建/列表/下载、恢复确认和恢复后会话注销。
- `test_scheduler.py`
  - 固定间隔与每日多时间配置、北京时间下次执行计算。
  - 停机后只补跑最新一个到期 slot，重复检查不会再次提交。
  - 同一 `slot_key` 数据库唯一约束拒绝重复执行。
  - 保留清理只删除过期历史，保留账户和凭证。
- `test_notifications.py`
  - 余额不足、剩余流量不足、连续失败、授权失效阈值判断。
  - 持续异常去重，恢复后重新触发；通知失败不影响业务数据。
  - 推送字段选择和定时汇总渲染。
  - 飞书群机器人 V2 Webhook 校验、文本消息载荷、可选官方 HMAC-SHA256 签名、19021 签名错误映射和 Webhook Token 日志脱敏。
  - 数据库 v1 → v2 迁移保留原有通知设置，并将渠道约束扩展为包含 `feishu`。
  - 通知设置接口接受 `channel="feishu"`，`readiness.feishu` 正确返回。
- `test_backup.py`
  - SQLite 备份创建、列表、恢复和安全备份生成。
  - 路径穿越和损坏备份文件被拒绝。

## 3. 前端检查

命令（本地因沙箱禁止 esbuild 启动子进程，使用无沙箱权限执行 Vite）：

```powershell
cd frontend
node node_modules\vue-tsc\bin\vue-tsc.js --noEmit
node node_modules\vite\bin\vite.js build
```

结果：

- `vue-tsc --noEmit`：通过。
- `vite build`：通过，生成 `frontend/dist/`。
- 构建提示 Element Plus/ECharts 主包 chunk 大于 500 KB（仅性能提示，不影响功能）。
- 页面覆盖：登录/首次设置、仪表盘、账户管理、账户详情抽屉、滑块授权向导、历史趋势与明细、定时任务、通知设置、系统设置与备份恢复。

### 3.1 无头浏览器冒烟测试

使用 Playwright + Chromium（无头模式）访问真实构建后的 SIM-Monitor 页面：

- 首次访问自动进入“首次启动设置”，两个密码输入框可见。
- 设置管理员密码后成功跳转 `/dashboard`，仪表盘正常渲染。
- 能进入账户管理并打开“添加中国电信手机号”滑块授权向导对话框。
- 历史数据、定时任务、通知设置、系统设置四个页面均成功加载并显示对应标题。
- 浏览器 `pageerror` 数量：0；控制台 `error` 数量：0。
- 截取系统设置页面进行检查，布局、表格、表单、提示和导航显示正常。
- 使用合成测试号码验证真实官方滑块获取（不发送短信）：滑块背景图与拼图图片成功加载，几何计算得到有效拖动范围，拖动后“发送短信”按钮启用，页面无“获取滑块失败”提示、无控制台错误。过程中发现并修复了“未先渲染步骤 1 导致图片 ref 为空”的前端问题。

## 4. 后端运行时冒烟验证

使用真实 Uvicorn 进程（127.0.0.1:18080）、临时 SQLite 数据目录和已构建前端：

- `GET /health` → 200 `{"status":"ok","version":"1.0.0"}`。
- `GET /` → 200，返回构建后的 `index.html`。
- 静态 JS 资源 → 200。
- 首次设置管理员密码 → 200，返回 CSRF。
- 仪表盘 → 200，返回空账户统计。
- 调度器状态 → `Asia/Shanghai`，默认关闭；启用/停用每日计划均 200，并计算下次执行时间。
- 创建 SQLite 备份 → 200。
- 退出登录 → 200。
- 启动 Uvicorn 时发现 access log 过滤器会清空 `record.args`，导致 Uvicorn 日志格式化报错；已改为原地脱敏 `uvicorn.access` 参数并新增回归测试，重启后 access log 正常且无报错。

该验证通过 `start_scheduler=True` 实际启动了 APScheduler 生命周期，并在退出时正常关闭。

## 5. Docker 与 Compose 验证

已执行：

```powershell
docker compose config
docker build -t sim-monitor:test .
docker compose up -d --build
docker compose ps
docker compose stop
docker compose start
docker compose exec -T sim-monitor python -m app.cli status
docker compose down
```

结果：

- `docker compose config`：通过。
- `docker build`：多阶段构建成功（Node 24 构建前端，Python 3.12-slim 运行后端）。
- `docker compose up`：容器状态 `Up (healthy)`，端口映射为 `127.0.0.1:8000->8000/tcp`。
- 宿主端口监听检查：仅 `127.0.0.1:8000`，未绑定 `0.0.0.0`。
- 容器内 `GET /` → 200，返回 SIM-Monitor 页面；静态 JS → 200；CSP 响应头存在。
- 容器内首次设置、仪表盘、调度状态、创建备份、退出登录均成功。
- `docker compose stop` 后 `start`：健康检查恢复 200，`setup_required=false`，原有管理员密码仍可登录，证明数据持久化。
- 容器内 CLI `python -m app.cli status` 成功输出配置与通知渠道就绪状态。
- 验证结束后已执行 `docker compose down`，未留下运行中容器。

验证期间发现并修复的问题：

- 容器路径下 `PROJECT_ROOT` 推导为 `/` 导致前端 503；已改为自动识别 `/app/frontend` 并支持 `SIM_FRONTEND_DIST`，重建后确认页面 200。
- 备份恢复后需要强制会话失效；恢复流程现在清空 `admin_sessions`。

## 6. 真实电信链路验证状态

上一阶段已使用真实账号完成以下 live 验证（来自实际执行输出）：

- 手机号：`153****9651`（脱敏）。
- 登录 `resultCode = "0000"`，`resultMsg = "操作成功"`。
- 获得非空 Token（长度 176，不打印原值）。
- `qry_important_data()` 返回 `responseData.data`，包含：
  - `balanceInfo.indexBalanceDataInfo`
  - `flowInfo.totalAmount/commonFlow/specialAmount/flowList`
  - `voiceInfo.voiceDataInfo`
- 余额：2490 分 = 24.90 元。
- 流量：总/剩余 409600 KB ≈ 0.3906 GB（400 MB），已用 0；通用流量 409600 KB；专用流量 0。
- `to_summary`：`missing_keys=[]`，`numeric_fields_valid=true`，`flow_item_count=1`。
- `user_flux_package()`：`productOFFRatable.ratableResourcePackages` 存在，识别 1 个流量包和 2 条产品明细（国内通用流量，电信无忧卡201905）。

本轮 SIM-Monitor 已复用上述请求字段和解析规则，并通过协议一致性测试与业务层模拟测试；**没有在仓库中保存该真实账号的密码、DeviceId 或 Token**。

## 7. 仍需用户完成的真实验收

以下项目需要真实凭据、人工滑块/短信或外部通知服务，不能由自动化测试替代，当前未标记为真实环境已通过：

1. 在部署后的 SIM-Monitor Web 中，用真实电信号码完成：滑块 → 短信验证码 → 服务密码 → 首次真实查询。
2. 确认真实账户在页面显示 `resultCode` 对应成功、非空 Token、余额、流量和流量包明细都与电信返回一致。
3. 配置真实 SMTP、Telegram 或飞书 Webhook 环境变量，在 Web 点击“发送测试通知”，确认收到消息且通知日志为 `sent`。
4. 在目标阿里云 2 核 2 GB 服务器执行 `docker compose up -d --build`，通过 SSH 隧道访问并观察定时查询执行记录。
5. 在真实服务器上完成一次备份下载和恢复演练（使用原 `SIM_ENCRYPTION_KEY`）。

在这些人工步骤完成前，项目会如实保留“真实环境待人工验收”的状态，不会用模拟数据宣称已完成。
