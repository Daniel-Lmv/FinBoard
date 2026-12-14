import os
from pathlib import Path

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

BASE_DIR = Path(__file__).resolve().parents[1]

load_dotenv(
    dotenv_path=BASE_DIR / ".env",
    override=True,
)

# Formato "provedor:modelo", por exemplo:
#   anthropic:claude-haiku-5-5
#   openai:gpt-5.4-mini
MODEL = os.getenv(
    "MODEL",
    "openai:gpt-5.4-mini",
)

PROVIDER = MODEL.split(":", 1)[0].lower() if ":" in MODEL else "openai"

MODEL_NAME = MODEL.split(":", 1)[-1]

# Nome exibido na interface.
MODEL_LABEL = os.getenv("MODEL_LABEL", MODEL_NAME)

PROVIDER_LABEL = {
    "anthropic": "Anthropic API",
    "openai": "OpenAI API",
}.get(PROVIDER, PROVIDER)

# Tarifas em US$ por milhão de tokens (entrada, saída), escolhidas pelo
# modelo que está rodando. Confira na tabela de preços do provedor antes
# de publicar custos.
# Claude Haiku 5.5: vale para prompts de até 100 mil tokens; acima disso a
# Anthropic cobra 0.50 / 2.50 (as chamadas do FinBoard ficam abaixo).
MODEL_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "gpt-5.4-mini": (0.75, 4.50),
}

if MODEL_NAME in MODEL_PRICES:
    INPUT_PRICE, OUTPUT_PRICE = MODEL_PRICES[MODEL_NAME]
    PRICE_SOURCE = f"tabela do config.py para {MODEL_NAME}"
else:
    # Modelo fora da tabela: usa o .env.
    INPUT_PRICE = float(os.getenv("INPUT_PRICE", "0"))
    OUTPUT_PRICE = float(os.getenv("OUTPUT_PRICE", "0"))
    PRICE_SOURCE = ".env (modelo fora da tabela do config.py)"

if PROVIDER == "anthropic":
    model = init_chat_model(
        MODEL,
        max_tokens=4096,
        # Sem temperature: a API recusa esse parâmetro no Claude Haiku 5.5.
        #
        # O Haiku 5.5 raciocina por padrão, e cada bloco de raciocínio só
        # vale enquanto o prompt de sistema anterior não muda. Os agentes
        # do FinBoard reescrevem o prompt a cada chamada (estado do
        # blackboard), então pedimos à API que descarte os blocos antigos
        # em vez de recusar a requisição. Vale igual para as cinco
        # arquiteturas.
        thinking={
            "type": "adaptive",
            "block_binding": {"prefix_mismatch_behavior": "drop_block"},
        },
        betas=["thinking-binding-controls-2026-08-01"],
    )

    # Claude gera a saída estruturada por chamada de ferramenta.
    STRUCTURED_OUTPUT_METHOD = "function_calling"

else:
    model = init_chat_model(
        MODEL,
        use_responses_api=True,
        reasoning={"effort": "low"},
        output_version="v0",
    )

    STRUCTURED_OUTPUT_METHOD = "json_schema"
