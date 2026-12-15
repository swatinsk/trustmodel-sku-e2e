# Chat Console: all four SKUs from a browser

Multi-turn chat as your **governed agent**. Each turn produces:
- an OTel span (SKU2)
- a `guardrails.decide()` check before any action (SKU3)

From the side panel you can also:
- evaluate the conversation (SKU1)
- verify or mint an AgentCert (SKU4)

Localhost only. Synthetic data only. Nothing is executed.

```bash
cd ~/Workspace/trustmodel-sku-e2e
python3 -m venv .venv-chat && .venv-chat/bin/pip install -r chat_app/requirements.txt
env -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL .venv-chat/bin/python -m pytest -q chat_app/tests   # 18 passed, offline
set -a; . ./.env; set +a
.venv-chat/bin/python chat_app/server.py      # http://127.0.0.1:8910
```

Required in `.env`:
- `TRUSTMODEL_API_KEY`
- `TRUSTMODEL_AGENT_SLUG`
- `TM_CLIENT_ID`
- `TM_CLIENT_SECRET`

Optional:
- `TM_APP_DOMAIN`
- `TM_APP_FRAMEWORKS`
- `TM_POLICY_NAME`
- `CHAT_PORT`

The full setup and test guide, including what to configure in the TrustModel console, is in `Docs/chat-console-4sku-guide.md`.
