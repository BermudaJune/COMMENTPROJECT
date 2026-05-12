# 装修线索挖掘系统（Douyin / 小红书）

基于公开评论区采集潜在装修需求，经过关键词过滤、需求抽取、意向评分与话术生成，输出销售可直接使用的 Excel/CSV 线索表。

## 1. 项目目标

- 从抖音、小红书公开评论中发现高意向装修线索
- 支持关键词模式与竞品账号模式
- 输出标准化线索字段（含结构化需求 JSON、意向评分、建议话术）
- 预留大模型 API 接口（意图识别、触达话术）

## 2. 合规边界（必须遵守）

- 仅抓取公开页面、浏览器可见数据（评论、昵称、时间、内容链接等）
- 禁止登录态破解、参数逆向、私信抓取、隐私字段提取（手机号/微信号等）
- 出现反爬时优先降频、重试，严重场景切换浏览器自动化（Playwright）

## 3. 架构设计

### 分层架构

1. 爬虫核心层  
任务调度、请求管理、反爬重试、页面解析

2. 平台适配层  
`Douyin` / `Xiaohongshu` / `MediaCrawler` 统一采集接口

3. 业务处理层  
`keyword_filter -> intent_extractor -> lead_scorer -> copywriter`

4. 导出层  
统一导出 Excel / CSV，供销售直接使用

### 关键流程

1. 输入关键词或竞品账号  
2. 平台采集评论数据  
3. 过滤与提取需求  
4. 意向评分（1-10）  
5. 生成触达话术（可接 LLM）  
6. 导出 `xlsx/csv` 并在网页端预览下载

## 4. 技术栈

- Python 3.11+
- requests
- beautifulsoup4
- pandas
- openpyxl
- pyyaml
- playwright
- flask（网页端）
- MediaCrawler（`third_party/MediaCrawler`，真实采集引擎）

## 5. 目录结构

```text
lead_mining/
├─ config/
│  ├─ pipeline.yaml
│  └─ pipeline.mediacrawler.demo.yaml
├─ data/
│  ├─ cookies/
│  └─ output/
├─ src/
│  ├─ main.py
│  ├─ web_app.py
│  └─ lead_mining/
│     ├─ adapters/
│     ├─ fetchers/
│     ├─ services/
│     └─ exporters/
├─ third_party/
│  └─ MediaCrawler/
├─ run_main_conda.bat
└─ run_web_conda.bat
```

## 6. 启动方式（推荐 Conda）

### 6.1 环境准备（一次性）

如果你本机 `conda` 不在 PATH，可直接使用：

```powershell
C:\Users\86155\miniconda3\Scripts\conda.exe --version
```

创建环境：

```powershell
C:\Users\86155\miniconda3\Scripts\conda.exe create -y -n lead_mining_py311 python=3.11
```

安装依赖：

```powershell
cd d:\A实习A\CommentProject\lead_mining
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && set NO_PROXY=* && set no_proxy=* && python -m pip install -r requirements.txt"
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && python -m playwright install chromium"
```

> 若你已完成上述步骤，可直接跳到 6.2。

### 6.2 启动 CLI 任务

```powershell
cd d:\A实习A\CommentProject\lead_mining
run_main_conda.bat
```

或手动：

```powershell
cd d:\A实习A\CommentProject\lead_mining
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && set PYTHONPATH=src && python src/main.py --config config/pipeline.mediacrawler.demo.yaml"
```

### 6.3 启动网页端

```powershell
cd d:\A实习A\CommentProject\lead_mining
run_web_conda.bat
```

打开：

```text
http://127.0.0.1:5055
```

## 7. 运行与操作说明（网页端）

1. 选择平台（抖音/小红书，可多选）
2. 填关键词（一个即可，建议先用高频词）
3. 选抓取时间段（开始/结束）
4. 可选开启 LLM（模型、Base URL、API Key）
5. 点击运行，查看：
- 线索总数
- 错误/空结果原因
- Excel/CSV 预览与下载

## 8. 输出字段

- 线索来源
- 平台
- 抓取时间
- 关联内容链接
- 用户昵称
- 评论原文
- 提取需求（结构化 JSON）
- 意向评分（1-10）
- 建议触达话术
- 关联竞品

## 9. 常见问题

1. 登录后仍显示游客态  
通常是 Cookie/Storage State 未更新，建议在网页端重新执行登录态保存。

2. 跑完 0 条数据  
优先检查：关键词是否过窄、时间段是否过短、平台风控是否触发、网络代理是否干扰请求。

3. 依赖安装失败  
请先确认 Python 版本为 3.11+，并检查系统代理是否异常（如 `127.0.0.1:7890` 未启动）。

4. 小红书抓取不稳定  
建议优先使用 Playwright 登录态 + 降频重试，避免高并发。

## 10. 开发说明

- 默认已接入 `MediaCrawlerFetcher`，并在主流程中统一映射输出结构
- 需要扩展新平台时，按 `RealCommentFetcher` 接口新增实现即可
- 如需更换 LLM，只需替换 `llm` 配置和服务实现
