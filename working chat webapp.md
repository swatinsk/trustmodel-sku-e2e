The app wasn't broken; it just wasn't running. Nothing was listening on port 8910, because the server only exists while chat_app/server.py is running in a terminal. I've started it for you and http://127.0.0.1:8910 now loads.

The app reports these settings:
- Agent slug: synthetic-triage-agent
- Domain: general_ai
- Policy: default
- Model: your Anthropic/Foundry route
- Governance credentials: set
- Monitoring: on

Before you test: synthetic-triage-agent is the harness's agent name. Check that it appears in Control Plane → SKU 3 · AGP Governance → All Governed Agents. If it doesn't, governance calls will fail closed and the evaluation link won't work. In that case, create the agent with Add to Governance → Direct HTTP, put its three values (TM_CLIENT_ID, TM_CLIENT_SECRET, TRUSTMODEL_AGENT_SLUG) in .env, and restart.

The monitoring chip overstates. It says 9 instrumentors are on, but only OpenAI and Anthropic are actually active; the startup log says the other seven libraries aren't installed. Anthropic is the one this app uses, so monitoring works. The count is the known auto_init over-reporting.

Running it yourself next time: keep this terminal open while you use the page.
cd ~/Workspace/trustmodel-sku-e2e
set -a; . ./.env; set +a
.venv-chat/bin/python chat_app/server.py

Stopping the copy I started: pkill -f chat_app/server.py. If you'd rather run it in your own terminal, stop mine first so the port is free.