// Edge SIMULATOR for SDK tests. It is NOT TrustModel Edge: no policy, no auth, no
// enrollment. It answers POST /v1/decide the way you tell it to, so you can watch
// how an SDK reacts. Run:  EDGE_STUB_MODE=deny node edge_stub.mjs   (port 18570)
// Modes: deny | allow | audit | 401 | 403 | 500 | malformed | hang
import http from "node:http";
const mode = process.env.EDGE_STUB_MODE ?? "deny";
const port = Number(process.env.EDGE_STUB_PORT ?? 18570);
const bodies = {
  deny: [200, { verdict: "deny", rule_id: "stub-deny", reason: "simulator" }],
  allow: [200, { verdict: "allow", rule_id: "stub-allow", reason: "simulator" }],
  audit: [200, { verdict: "audit", rule_id: "stub-audit", reason: "simulator" }],
  401: [401, { detail: "missing or malformed Authorization header (expected Bearer)" }],
  403: [403, { verdict: "deny", detail: "token is missing required scope 'govern:enforce'" }],
  500: [500, { error: "server_error" }],
  malformed: [200, "OK"],
};
http.createServer((req, res) => {
  console.log(new Date().toISOString(), req.method, req.url, "auth:", req.headers.authorization ? "present" : "none");
  if (mode === "hang") return; // never answers: exercises the SDK's 5 s Edge timeout
  const [status, body] = bodies[mode] ?? bodies.deny;
  res.writeHead(status, { "content-type": "application/json" });
  res.end(typeof body === "string" ? body : JSON.stringify(body));
}).listen(port, "127.0.0.1", () => console.log(`edge simulator (${mode}) on http://127.0.0.1:${port}`));
