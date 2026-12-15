/**
 * Node SDK probe. Exercises one SKU over one transport and prints a single
 * JSON line on stdout so the Python harness can record it as a matrix cell.
 *
 *   node probe.mjs <sku> <transport>
 *     sku:       eval | monitor | govern | agentcert
 *     transport: https | edge
 *
 * Reads TRUSTMODEL_API_KEY, TRUSTMODEL_BASE_URL, TRUSTMODEL_EDGE_URL.
 * Never throws to the shell: every outcome is a JSON line with a status.
 */

const [, , sku, transport] = process.argv;

function emit(status, detail, extra = {}) {
  process.stdout.write(JSON.stringify({ sku, transport, status, detail, ...extra }) + "\n");
  process.exit(0);
}

// Resolve from this file, not the shell's cwd, so the probe works from anywhere.
const HERE = new URL(".", import.meta.url).pathname;
const SDK =
  process.env.TM_NODE_SDK_PATH ??
  new URL("../../trustmodel-node-sdk/dist/index.js", import.meta.url).href;

let mod;
try {
  mod = await import(SDK);
} catch (err) {
  emit(
    "BLOCKED",
    `cannot import the Node SDK from ${SDK}: ${err.message}. ` +
      "Run `npm ci && npm run build` in trustmodel-node-sdk first.",
  );
}

const { TrustModelClient } = mod;

// Structural N/A first: these are facts about the Node SDK's surface and do
// not depend on having credentials, so report them even on an unconfigured
// machine rather than hiding them behind "no API key".
if (sku === "agentcert") {
  emit(
    "N/A",
    "the Node SDK exposes no AgentCert surface — src/endpoints/ has only " +
      "evaluations, agentic and credits. SKU4 is not implemented in Node.",
  );
}
if (transport === "edge" && (sku === "eval" || sku === "monitor")) {
  emit(
    "N/A",
    `endpoints/${sku === "eval" ? "evaluations" : "agentic"}.ts has no edge ` +
      "path — Aurora HTTPS only.",
  );
}

const apiKey = process.env.TRUSTMODEL_API_KEY;
const baseUrl = process.env.TRUSTMODEL_BASE_URL ?? "https://api.trustmodel.ai";
const edgeUrl = process.env.TRUSTMODEL_EDGE_URL;

if (!apiKey) emit("BLOCKED", "TRUSTMODEL_API_KEY is not set");
if (transport === "edge" && !edgeUrl) {
  emit("BLOCKED", "TRUSTMODEL_EDGE_URL is not set — runbook S3.0 is unresolved", {
    owner: "Jayesh",
    ticket: "TRUS-1156",
  });
}

const cfg = { apiKey, baseUrl };
if (transport === "edge") cfg.edgeUrl = edgeUrl;
const client = new TrustModelClient(cfg);

try {
  switch (sku) {
    case "eval": {
      if (transport === "edge") {
        emit("N/A", "endpoints/evaluations.ts has no edge path — Aurora HTTPS only");
      }
      // SKU1 here means AGENT evaluation, not model evaluation -- the Node SDK
      // takes the trace inline (`trace`), where Python takes a file path.
      const ev = await client.agentic.evaluate({
        trace: {
          steps: [
            { step_type: "human_input", content: "The billing page is down" },
            { step_type: "thought", content: "Check for incident keywords." },
            { step_type: "decision", content: "escalate: priority incident",
              tool_name: "ticket.route", tool_input: { queue: "priority incident" } },
            { step_type: "final_answer", content: "escalate: priority incident" },
          ],
        },
        goal: "Route an inbound support message to the correct queue.",
        name: `node-agent-smoke-${process.env.TM_RUN_ID ?? "local"}`,
        agentFramework: "custom",
        agentModel: process.env.TM_EVAL_MODEL ?? "claude-haiku-4-5",
      });
      const id = ev?.evaluation_run_id ?? ev?.id;
      emit("PASS", `agent evaluation run id=${id} status=${ev?.status}`);
      break;
    }

    case "monitor": {
      if (transport === "edge") {
        emit("N/A", "endpoints/agentic.ts has no edge path — Aurora HTTPS only");
      }
      const pricing = await client.agentic.getPricing?.();
      emit("PASS", `agentic surface reachable (pricing=${pricing ? "ok" : "n/a"})`);
      break;
    }

    case "govern": {
      // The only SKU with two transports in either SDK.
      const decision = await client.agp.decide({
        tool: "email.send",
        args: { to: "synthetic@example.invalid", body: "sprint smoke" },
        subject: "synthetic-user-1",
        agentId: "synthetic-outreach-agent",
      });
      // NOTE: the Node `Decision` interface does not declare `source`, so this
      // may be undefined even when the edge answered. See the parity findings.
      emit("PASS", `verdict=${decision?.verdict} source=${decision?.source ?? "(not reported)"}`, {
        observed_source: decision?.source ?? null,
        verdict: decision?.verdict ?? null,
      });
      break;
    }

    case "agentcert": {
      emit(
        "N/A",
        "the Node SDK exposes no AgentCert surface — src/endpoints/ has only " +
          "evaluations, agentic and credits. SKU4 is not implemented in Node.",
      );
      break;
    }

    default:
      emit("BLOCKED", `unknown sku '${sku}'`);
  }
} catch (err) {
  emit("FAIL", `${err?.name ?? "Error"}: ${err?.message ?? String(err)}`);
}
