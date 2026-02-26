# ArticleWriter Monorepo

该仓库采用多子项目结构，便于在同一仓库下并行迭代多个能力模块。

## 目录结构

- `projects/cryptoflow-ai`: 已完成的子项目（X 热点发现与选题）
- `projects/<new-subproject>`: 后续新增子项目
- `shared/`: 可复用脚本/组件（预留）
- `docs/`: 架构与路线文档（预留）

## 当前子项目

### CryptoFlow AI

路径：`projects/cryptoflow-ai`

启动：

```bash
cd projects/cryptoflow-ai
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```
