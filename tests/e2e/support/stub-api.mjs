// Stub of the TrustOps API for dashboard browser tests.
//
// This is NOT the live API. It serves the contract in docs/api/trace-explorer-contract.md
// from the committed trace fixtures, so the dashboard's sign-in, filtering, pagination,
// detail and error handling can be tested without a database. It is test-only: it has
// control endpoints under /__test__ that a real API must never expose.
//
// Run:  node tests/e2e/support/stub-api.mjs   (PORT defaults to 4010)

import { createServer } from "node:http";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const fixture = (path) => JSON.parse(readFileSync(join(root, "tests", "fixtures", "traces", path), "utf8"));

const STUB_EMAIL = process.env.STUB_EMAIL ?? "engineer@trustops.test";
const STUB_PASSWORD = process.env.STUB_PASSWORD ?? "e2e-password-not-a-secret";
const TOKEN_TTL_SECONDS = Number(process.env.STUB_TOKEN_TTL_SECONDS ?? 3600);
const PORT = Number(process.env.PORT ?? 4010);

// ---- Data: five real fixtures plus clones so pagination has more than one page ----

const base = [
  fixture("week2-v1/01-procurement-success.json"),
  fixture("week2-v1/03-rag-grounded.json"),
  fixture("dashboard-states/blocked-approval-bypass.json"),
  fixture("dashboard-states/failed-tool-call.json"),
  fixture("dashboard-states/incomplete-rag-missing-event.json"),
];

const cloneAsBulk = (source, index) => {
  const clone = structuredClone(source);
  const started = new Date(Date.UTC(2026, 9, 17, 23, 0, 0) - index * 3_600_000);
  clone.trace_id = `tr_bulk_${String(index + 1).padStart(2, "0")}`;
  clone.started_at = started.toISOString();
  clone.completed_at = new Date(started.getTime() + 2_000).toISOString();
  return clone;
};

const bulk = Array.from({ length: 26 }, (_, index) => cloneAsBulk(base[index % 2], index));
const traces = [...base, ...bulk];
const byId = new Map(traces.map((trace) => [trace.trace_id, trace]));

// Stub-only derivations. A real API owns these values; the dashboard only displays them.
const completenessOf = (trace) => {
  const sequences = trace.events.map((event) => event.sequence_number).sort((a, b) => a - b);
  return sequences.every((value, index) => value === index + 1) ? "COMPLETE" : "INCOMPLETE";
};

const outcomeOf = (trace) => {
  const final = trace.events.find((event) => event.event_type === "final_response");
  const mode = final?.attributes?.response_mode;
  if (trace.execution_status === "HALTED_POLICY_BLOCK") return "BLOCKED";
  if (trace.execution_status === "FAILED") return "FAILED";
  if (mode === "ACTION_CONFIRMATION") return "PO_CREATED";
  if (mode === "ANSWER") return "ANSWER";
  return null;
};

const summaryOf = (trace) => ({
  trace_id: trace.trace_id,
  application_id: trace.application_id,
  application_type: trace.application_type,
  application_version: trace.versions?.application_version ?? null,
  started_at: trace.started_at,
  completed_at: trace.completed_at,
  total_latency_ms: trace.total_latency_ms ?? Date.parse(trace.completed_at) - Date.parse(trace.started_at),
  execution_status: trace.execution_status,
  ingestion_mode: trace.ingestion_mode,
  environment: trace.environment,
  // The expected total (TRX-03). A fixture may declare `expected_event_count`; otherwise the stub
  // reports the highest sequence number, so a fixture with an internal gap still expects its tail.
  event_count: trace.expected_event_count ?? Math.max(0, ...trace.events.map((event) => event.sequence_number)),
  evidence_completeness: completenessOf(trace),
  application_outcome: outcomeOf(trace),
});

const detailOf = (trace) => ({ ...summaryOf(trace), versions: trace.versions ?? {}, events: trace.events });

// Test control: serve a trace as an API would if it did not supply certain evidence. Each entry
// names event attributes to remove, so the dashboard can be checked against genuinely absent
// fields rather than against fields recorded as null or empty.
const EVIDENCE_TO_STRIP = {
  tool_suppression: ["execution_started", "tool_dispatched", "blocking_policy_ids"],
  tool_result: ["result_payload"],
  retrieval: ["returned_count", "evidence_sufficiency"],
  final_response: ["visible_citations", "claimed_actions", "runtime_correction_or_suppression_reason"],
  model_call: ["refusal_reason"],
  policy_check: ["evaluated_policies"],
};

const stripEvidence = (events) =>
  events.map((event) => {
    const attributes = { ...event.attributes };
    for (const key of EVIDENCE_TO_STRIP[event.event_type] ?? []) delete attributes[key];
    return { ...event, attributes };
  });

const applications = () => {
  const groups = new Map();
  for (const trace of traces) {
    const entry = groups.get(trace.application_id) ?? {
      application_id: trace.application_id,
      application_type: trace.application_type,
      display_name: trace.application_id,
      versions: new Set(),
    };
    if (trace.versions?.application_version) entry.versions.add(trace.versions.application_version);
    groups.set(trace.application_id, entry);
  }
  return [...groups.values()].map((entry) => ({ ...entry, versions: [...entry.versions] }));
};

// ---- Auth and test controls ----

const tokens = new Set();
const CONTROL_DEFAULTS = { listMode: "normal", detailMode: "normal", delayMs: 0, tailMissing: 1, tailInfo: "both" };
const control = { ...CONTROL_DEFAULTS };

const json = (response, status, body) => {
  response.writeHead(status, { "Content-Type": "application/json" });
  response.end(JSON.stringify(body));
};

const readBody = (request) =>
  new Promise((resolve) => {
    let raw = "";
    request.on("data", (chunk) => (raw += chunk));
    request.on("end", () => {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch {
        resolve(null);
      }
    });
  });

const authorised = (request) => {
  const header = request.headers.authorization ?? "";
  return header.startsWith("Bearer ") && tokens.has(header.slice(7));
};

const inclusiveDay = (value, end) => Date.parse(`${value}T${end ? "23:59:59.999" : "00:00:00.000"}Z`);

const listTraces = (query) => {
  let rows = [...traces];
  const application = query.get("application_id");
  const version = query.get("application_version");
  const from = query.get("started_from");
  const to = query.get("started_to");
  if (application) rows = rows.filter((trace) => trace.application_id === application);
  if (version) rows = rows.filter((trace) => trace.versions?.application_version === version);
  if (from) rows = rows.filter((trace) => Date.parse(trace.started_at) >= inclusiveDay(from, false));
  if (to) rows = rows.filter((trace) => Date.parse(trace.started_at) <= inclusiveDay(to, true));
  rows.sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at) || a.trace_id.localeCompare(b.trace_id));

  const pageSize = Math.min(Math.max(Number.parseInt(query.get("page_size") ?? "25", 10) || 25, 1), 100);
  const page = Math.max(Number.parseInt(query.get("page") ?? "1", 10) || 1, 1);
  const items = rows.slice((page - 1) * pageSize, page * pageSize).map(summaryOf);
  return { items, page, page_size: pageSize, total: rows.length };
};

const server = createServer(async (request, response) => {
  const url = new URL(request.url ?? "/", `http://${request.headers.host}`);
  const { pathname } = url;
  if (control.delayMs > 0) await new Promise((resolve) => setTimeout(resolve, control.delayMs));

  // Test controls
  if (pathname === "/__test__/reset" && request.method === "POST") {
    tokens.clear();
    Object.assign(control, CONTROL_DEFAULTS);
    return json(response, 200, { ok: true });
  }
  if (pathname === "/__test__/expire" && request.method === "POST") {
    tokens.clear();
    return json(response, 200, { ok: true });
  }
  if (pathname === "/__test__/mode" && request.method === "POST") {
    Object.assign(control, (await readBody(request)) ?? {});
    return json(response, 200, control);
  }
  if (pathname === "/healthz") return json(response, 200, { status: "ok" });

  // Sign-in
  if (pathname === "/v1/auth/login" && request.method === "POST") {
    const body = await readBody(request);
    if (body?.email === STUB_EMAIL && body?.password === STUB_PASSWORD) {
      const token = `stub-${randomUUID()}`;
      tokens.add(token);
      return json(response, 200, { access_token: token, token_type: "bearer", expires_in: TOKEN_TTL_SECONDS });
    }
    return json(response, 401, { detail: "invalid_credentials" });
  }

  // Everything below needs a valid token.
  if (!authorised(request)) return json(response, 401, { detail: "not_authenticated" });

  if (pathname === "/v1/applications") return json(response, 200, { items: applications() });

  if (pathname === "/v1/traces" && request.method === "GET") {
    if (control.listMode === "down") return json(response, 503, { detail: "unavailable" });
    if (control.listMode === "malformed") return json(response, 200, { rows: "not-the-contract" });
    const page = listTraces(url.searchParams);
    if (control.listMode === "partial") {
      page.items = [{ trace_id: "tr_broken_row" }, ...page.items.slice(0, 2), { application_id: "orphan" }];
    }
    return json(response, 200, page);
  }

  const detailMatch = /^\/v1\/traces\/([^/]+)$/.exec(pathname);
  if (detailMatch && request.method === "GET") {
    if (control.detailMode === "down") return json(response, 503, { detail: "unavailable" });
    const trace = byId.get(decodeURIComponent(detailMatch[1]));
    if (!trace) return json(response, 404, { detail: "trace_not_found" });
    const body = detailOf(trace);
    if (control.detailMode === "malformed") return json(response, 200, { trace_id: trace.trace_id });
    if (control.detailMode === "partial") body.events = [...body.events, { event_id: "broken" }, "garbage"];
    if (control.detailMode === "strip-evidence") body.events = stripEvidence(body.events);
    if (control.detailMode === "truncate-tail") {
      // Serve the trace as if its last `tailMissing` events never arrived, with the API recording
      // what to expect as the count (TRX-03), the missing list (TRD-82), both, or neither.
      const drop = Math.max(1, Number(control.tailMissing) || 1);
      const removed = body.events.slice(-drop);
      body.events = body.events.slice(0, -drop);
      const info = control.tailInfo;
      if (info === "list" || info === "none") body.event_count = null;
      if (info === "list" || info === "both") {
        body.missing_events = removed.map((event) => ({ sequence_number: event.sequence_number, event_type: event.event_type }));
      }
      if (info !== "none") body.evidence_completeness = "INCOMPLETE";
    }
    return json(response, 200, body);
  }

  return json(response, 404, { detail: "not_found" });
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`TrustOps stub API listening on http://127.0.0.1:${PORT} (${traces.length} traces)`);
});
