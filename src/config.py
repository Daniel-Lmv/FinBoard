import os
from pathlib import Path

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

BASE_DIR = Path(__file__).resolve().parents[1]

load_dotenv(
    dotenv_path=BASE_DIR / ".env",
    override=True,
)

MODEL = os.getenv(
    "MODEL",
    "openai:gpt-5.4-mini",
)

model = init_chat_model(
    MODEL,
    use_responses_api=True,
    reasoning={"effort": "low"},
    output_version="v0",
)
