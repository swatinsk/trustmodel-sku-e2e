// Runs one agp.decide() with the Node SDK build you point it at, and prints the result.
//   NODE_SDK_DIST=~/Workspace/trustmodel-node-sdk/dist node edge_probe.mjs [edgeUrl] [failMode] [withKey]
// Example: node edge_probe.mjs http://127.0.0.1:18570 open nokey
import { homedir } from "node:os";
const dist = (process.env.NODE_SDK_DIST ?? "~/Workspace/trustmodel-node-sdk/dist").replace(/^~/, homedir());
const { TrustModelClient } = await import(`${dist}/index.js`);
const [edgeUrl = "", failMode = "open", withKey = "nokey"] = process.argv.slice(2);
const opts = { failMode, edgeUrl: edgeUrl || undefined };
if (withKey !== "key") opts.apiKey = undefined, delete process.env.TRUSTMODEL_API_KEY;
try {
  const d = await new TrustModelClient(opts).agp.decide({
    tool: "email.send", args: { recipient_domain: "example.com" }, subject: "synthetic-user-1",
    agentId: process.env.TRUSTMODEL_AGENT_SLUG || "synthetic-dogfood-agent",
  });
  console.log("DECISION", JSON.stringify({ verdict: d.verdict, policy_action: d.policy_action, rule_id: d.rule_id, source: d.source, stale: d.stale }));
} catch (e) {
  console.log("THROWS", e.code, "-", e.message);
}
