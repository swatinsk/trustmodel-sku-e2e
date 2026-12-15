/**
 * Your first TrustModel agent — Node.
 *
 *   export TRUSTMODEL_API_KEY='tm-...'
 *   export TRUSTMODEL_ORGANIZATION_ID='your-org-id'
 *   node examples/hello_agent.mjs
 *
 * Same four steps as hello_agent.py. Compare them side by side: the biggest
 * difference is naming — Node takes camelCase (modelIdentifier), Python takes
 * snake_case (model_identifier). Mixing them up produces a 400.
 */

import { TrustModelClient } from "@trustmodel/sdk";

const AGENT_ID = "synthetic-support-agent";

function decide(message) {
  const low = message.toLowerCase();
  if (low.includes("refund")) return { action: "email.send", args: { to: "billing@example.invalid" } };
  if (low.includes("outage")) return { action: "escalate", args: { severity: "high" } };
  return { action: "reply", args: { text: "Thanks, looking into it." } };
}

const apiKey = process.env.TRUSTMODEL_API_KEY;
if (!apiKey) {
  console.log("Set TRUSTMODEL_API_KEY first. See the setup guide, step 3.");
  process.exit(1);
}

const client = new TrustModelClient({
  apiKey,
  baseUrl: process.env.TRUSTMODEL_BASE_URL ?? "https://api.trustmodel.ai",
  organizationId: process.env.TRUSTMODEL_ORGANIZATION_ID,
  edgeUrl: process.env.TRUSTMODEL_EDGE_URL, // optional
});

console.log("== 1. The agent decides something (no network) ==");
const plan = decide("I need a refund for last month");
console.log("   agent wants to:", plan.action, plan.args);

console.log("\n== 2. SKU3 Govern — ask permission BEFORE acting ==");
const decision = await client.agp.decide({
  tool: plan.action,
  args: plan.args,
  subject: "synthetic-user-1",
  agentId: AGENT_ID,
  policyName: "default",
});
console.log("   verdict:", decision.verdict);
console.log("   served by:", decision.source ?? "(the Node SDK does not report this — see the guide)");

console.log("\n== 3. SKU4 AgentCert ==");
console.log("   Not available in the Node SDK — there is no agentcert surface.");
console.log("   Use the Python SDK or the MCP server for SKU4.");

console.log("\n== 4. SKU1 Eval ==");
if (process.env.TM_RUN_EVAL === "1") {
  const ev = await client.evaluations.create({
    modelIdentifier: process.env.TM_EVAL_MODEL ?? "gpt-4",
    vendorIdentifier: process.env.TM_EVAL_VENDOR ?? "openai",
    modelConfigName: "hello-agent-demo",
  });
  console.log("   created evaluation:", ev?.id, ev?.status);
} else {
  console.log("   Skipped — set TM_RUN_EVAL=1 to spend credits and run it.");
}

console.log("\nDone.");
