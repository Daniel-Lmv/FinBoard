Prepare o ambiente do FinBoard no WSL e confira se tudo funciona.

1. Se não existir `.venv`, crie com `python3 -m venv .venv` e instale `requirements.txt`.
2. Confira se existe `.env` com `MODEL`, a chave do provedor e `ENABLE_LIVE_INFERENCE=true`. Se faltar, mostre ao usuário o que preencher a partir de `.env.example` (nunca invente a chave).
3. Rode `python test_guardrails.py` e `python test_blackboard.py` (sem API).
4. Pergunte antes de rodar `python test_emergent.py`, que usa a API.
5. Resuma o que passou e o que falhou.
