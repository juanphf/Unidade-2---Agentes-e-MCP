"""Os três sistemas (LangGraph + qwen3:8b no Ollama) com a interface comum `await sistema.answer(pergunta)`."""
from agentes.comum import MODEL, Sistema, carregar_ferramentas, mostrar  # noqa: F401
from agentes.sistemas import montar_sistemas  # noqa: F401
