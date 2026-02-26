# ArticleWriter
Twitter 推文半自动化选题与撰文

## CryptoFlow AI

基于 **LangChain Runnable + Tavily/Serper** 的 AI Agent 基础框架，用于抓取 X(Twitter) 近 7 天某个主题的高讨论内容，并保存为 JSON。

## 功能
- 输入主题关键词
- 搜索 X 过去 7 天相关内容（通过 Tavily 搜索替代直接 X API）
- Tavily 默认重试 2 次（网络抖动容错）
- Tavily 不可用时自动降级到 Serper
- 按互动信号与时间衰减计算热度排序，展示分数为 0-100（内部保留原始分用于爆款判定）
- 输出 Top 结果并保存到 `data/*.json`
- 提供 Streamlit 可视化界面

## 安装
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 配置
在项目根目录创建 `.env`：
```env
TAVILY_API_KEY=your_tavily_key
SERPER_API_KEY=your_serper_key
TAVILY_RETRIES=2
SERPER_RETRIES=1
RETRY_DELAY_SECONDS=1.0
VIRAL_MIN_HEAT_SCORE=150
VIRAL_MIN_FINAL_SCORE=0.3
VIRAL_MIN_DEEP_ENGAGEMENT=8
VIRAL_MAX_AGE_HOURS=168
```
至少配置一个 key。若同时配置，默认优先 Tavily，失败时自动切换到 Serper。

## 运行
```bash
streamlit run app.py
```

## 目录结构
```text
.
├── app.py
├── cryptoflow_ai
│   ├── __init__.py
│   ├── agent.py
│   ├── config.py
│   ├── models.py
│   └── search.py
├── data
├── README.md
└── requirements.txt
```

## 说明
- Tavily/Serper 都使用 `site:x.com` 策略模拟对 X 内容实时搜索。
- “讨论度最高”为启发式评分，不等价于 X 官方全量排名；可在 `cryptoflow_ai/agent.py` 调整权重。
