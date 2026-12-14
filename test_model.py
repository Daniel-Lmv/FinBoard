from langchain_core.tools import tool

from src.config import MODEL, model


@tool
def somar(a: int, b: int) -> int:
    """Soma dois números inteiros."""
    return a + b


print(f"Modelo: {MODEL}")

print("\n=== TESTE DE INFERÊNCIA ===")

response = model.invoke("Responda apenas: Modelo funcionando.")

print(response.content)
print("Tokens:", response.usage_metadata)


print("\n=== TESTE DE FUNCTION CALLING ===")

model_with_tools = model.bind_tools([somar])

response = model_with_tools.invoke(
    "Utilize obrigatoriamente a ferramenta somar para calcular 25 + 17."
)

if response.tool_calls:
    for call in response.tool_calls:
        print("Ferramenta:", call["name"])
        print("Argumentos:", call["args"])

        if call["name"] == "somar":
            result = somar.invoke(call["args"])
            print("Resultado:", result)

else:
    print("ERRO: Nenhuma ferramenta foi chamada.")

print("Tokens:", response.usage_metadata)
