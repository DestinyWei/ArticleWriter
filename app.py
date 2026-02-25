"""Streamlit UI for CryptoFlow AI."""

from __future__ import annotations

import json

import streamlit as st

from cryptoflow_ai.agent import CryptoFlowAgent


st.set_page_config(page_title="CryptoFlow AI", page_icon="🧠", layout="wide")
st.title("CryptoFlow AI")
st.caption("输入主题关键词，抓取 X (Twitter) 过去 7 天讨论热度最高内容")

with st.sidebar:
    st.subheader("配置")
    st.write("请在环境变量中设置 `TAVILY_API_KEY`，可选 `SERPER_API_KEY` 作为降级通道。")


topic = st.text_input("主题关键词", placeholder="例如：Bitcoin ETF、AI Agent、Solana")
search_btn = st.button("开始搜索", type="primary")

if search_btn:
    if not topic.strip():
        st.warning("请输入主题关键词")
    else:
        try:
            agent = CryptoFlowAgent()
            with st.spinner("正在检索并分析过去 7 天 X 讨论热点..."):
                report = agent.run(topic.strip())
                out_path = agent.save_report(report)

            st.success(f"完成，结果已保存到: {out_path}")
            st.caption(
                f"搜索通道: {report.search_provider}"
                + (" (已触发 Tavily -> Serper 降级)" if report.fallback_used else "")
            )
            st.subheader("Top 结果")
            if not report.top_posts:
                st.info("未检索到符合条件的 X 内容，请尝试更具体的主题。")
            else:
                for post in report.top_posts:
                    with st.container(border=True):
                        st.markdown(f"**#{post.rank} {post.title or 'Untitled'}**")
                        st.write(post.content or "(无摘要)")
                        st.markdown(f"链接: {post.url}")
                        st.caption(
                            f"作者: {post.author_handle or '未知'} | "
                            f"互动: ❤️ {post.likes} 🔁 {post.reposts} 💬 {post.replies} | "
                            f"热度分: {post.engagement_score:.2f}"
                        )

            st.subheader("JSON 预览")
            st.code(json.dumps(report.model_dump(), ensure_ascii=False, indent=2), language="json")
        except Exception as exc:
            st.error(f"执行失败: {exc}")
