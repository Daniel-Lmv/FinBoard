import os

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

load_dotenv()

MODEL = os.getenv("MODEL", "ollama:qwen3:8b")

OLLAMA_BASE_URL = os.getenv(
    "OLLAMA_BASE_URL",
    "http://localhost:11434",
)

model = init_chat_model(
    MODEL,
    base_url=OLLAMA_BASE_URL,
    temperature=0,
    num_ctx=8192,
)
