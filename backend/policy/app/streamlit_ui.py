"""Single-turn DemoShop policy UI; business orders stay in the other service."""
import streamlit as st
from app.llm import answer_question
from app.config import get_model_name

def main():
    st.set_page_config(page_title="DemoShop 政策证据",layout="centered")
    st.title("DemoShop 政策证据")
    st.caption("demo-shop-refund v1.0 · 独立单轮问答；历史仅用于展示。订单与退款请使用可靠售后服务。")
    method=st.sidebar.selectbox("检索方法",["vector","semantic","keyword","hybrid"])
    budget=st.sidebar.slider("证据预算（保守字符估算）",500,12000,8000,500)
    st.sidebar.caption("模型："+get_model_name())
    if "messages" not in st.session_state:
        st.session_state.messages=[]
    if st.sidebar.button("清理展示历史"):
        st.session_state.messages=[]
    for row in st.session_state.messages:
        with st.chat_message(row["role"]):
            st.write(row["content"])
    question=st.chat_input("例如：电子产品已通电且确认有缺陷，还能申请退款吗？")
    if question:
        st.session_state.messages.append({"role":"user","content":question})
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            try:
                result=answer_question(question,method=method,max_context_tokens=budget,num_results=5)
                st.write(result.answer)
                st.caption("模型实际 usage："+str(result.total_tokens)+" tokens")
                for doc in result.citations:
                    with st.expander(doc["section"]+" · v"+doc["policy_version"]):
                        st.write(doc["text"])
                with st.expander("本轮检索候选（不等于实际引用）"):
                    st.json(result.retrieved_evidence)
                st.session_state.messages.append({"role":"assistant","content":result.answer})
            except Exception:
                st.error("政策索引或模型暂时不可用，请检查本地服务记录。")
