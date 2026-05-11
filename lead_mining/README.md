# 装修线索采集（真实爬虫版）

## 1. 目标
- 从抖音和小红书公开页面采集评论线索。
- 统一输出 Excel/CSV，供销售直接使用。
- 保留 LLM 接口用于意图识别和触达话术。

## 2. 合规边界
- 只采集公开可见信息（评论、昵称、时间、内容链接）。
- 不做登录破解、不逆向签名参数、不抓私信、不抓手机号/微信号。
- 遇到反爬时使用浏览器自动化并允许人工验证后继续。

## 3. 依赖安装
```bash
cd lead_mining
python -m pip install -r requirements.txt
python -m playwright install chromium
```

## 4. 登录态准备（推荐）
### 方式 A：一步准备两个平台
```bash
cd lead_mining
set PYTHONPATH=src
python src/main.py --prepare-login all --login-wait-ms 180000
```

### 方式 B：分别准备
```bash
cd lead_mining
set PYTHONPATH=src
python src/login_and_save_state.py --platform xhs --wait-ms 180000
python src/login_and_save_state.py --platform douyin --wait-ms 180000
```

会保存：
- `data/cookies/xhs_storage_state.json`
- `data/cookies/douyin_storage_state.json`

## 5. 运行采集
```bash
cd lead_mining
set PYTHONPATH=src
python src/main.py --config config/pipeline.yaml
```

输出：
- `data/output/leads.xlsx`
- `data/output/leads.csv`

## 6. 网页工作台（推荐给非技术用户）
```bash
cd lead_mining
set PYTHONPATH=src
python src/web_app.py
```

打开：`http://127.0.0.1:5055`

网页支持：
- 平台选择（抖音/小红书）
- 关键词、最大条数、爬取时间段
- LLM 参数输入（model/base_url/api_key）
- 一键准备登录态（弹浏览器）
- 结果预览 + Excel/CSV 下载

## 7. 配置重点
见 `config/pipeline.yaml`：
- `mode: real`（禁止长期依赖 mock）
- `crawler.use_playwright: true`
- `crawler.xiaohongshu.storage_state_path`
- `crawler.douyin.storage_state_path`
- `crawler.xiaohongshu.auto_prepare_login`（可选，登录态失效时自动弹窗补登录）

## 8. 平台说明
- 小红书：真实自动化方案（搜索关键词 -> 进笔记 -> 抓评论 API/DOM）。
- 抖音：半自动化方案（常见验证码页，需人工验证后继续）。
