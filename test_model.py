from langchain.agents import create_agent

from src.config import model
from src.tools import TOOLS

agent = create_agent(
    model=model,
    tools=TOOLS,
    system_prompt=(
        "Você é um assistente de investigação financeira. "
        "Utilize as ferramentas disponíveis para consultar "
        "dados reais. Nunca invente informações financeiras. "
        "Diferencie fatos, hipóteses e conclusões."
    ),
)


result = agent.invoke(
    {
        "messages": [
            {
                "role": "user",
                "content": (
                    "Qual foi o desempenho das ações PETR4 "
                    "entre 3 e 30 de novembro de 2026?"
                ),
            }
        ]
    },
    config={"recursion_limit": 12},
)


for message in result["messages"]:
    message.pretty_print()
