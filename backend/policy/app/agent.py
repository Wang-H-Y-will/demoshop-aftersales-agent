"""Policy-only compatibility entrypoint; no duplicate order authority."""
from app.llm import answer_question
def answer_with_agent(question: str, *, num_results: int = 3, model=None):
    return answer_question(question, num_results=num_results, model=model)
