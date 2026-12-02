import crypto from "k6/crypto";
import { sleep } from "k6";
import http from "k6/http";
import { Rate, Trend } from "k6/metrics";

/**
 * NFR-08 & NFR-10 End-to-End Load & Capacity Script for SupportIQ (Grafana k6).
 *
 * Measures true NFR-08 latency (from POST /v1/shop/tickets until the draft part
 * of the suggestion in GET /v1/console/tickets/{id} leaves `pending`).
 *
 * Caps concurrency at MAX_VUS=50 and isolates LLM-triggering traffic (`draftable`)
 * from high-VU concurrency stress (`non_llm`) so real Gemini calls stay bounded.
 *
 * Required environment variables (no credentials, orders, or prompts hardcoded):
 * - BASE_URL: Backend base URL (e.g., http://127.0.0.1:8000)
 * - ORIGIN: Allowed frontend origin header (e.g., http://127.0.0.1:5173)
 * - CUSTOMER_USER / CUSTOMER_PASS: Synthetic customer credentials
 * - STAFF_USER / STAFF_PASS: Synthetic staff credentials
 * - MESSAGES_FILE: Absolute path to JSONL messages file (fields: `text` or `instruction`)
 *
 * Optional environment variables:
 * - SCENARIO_MODE: "baseline" (1 VU, 5 draftable iters),
 *                  "concurrent" (5 VUs, 15 draftable iters), or
 *                  "peak50" (50 VUs, 50 non-LLM iters)
 * - VUS: Override virtual user count (integer in [1, 50])
 * - ITERATIONS: Override total iterations (>= VUS)
 * - MESSAGE_SLICE: "draftable", "non_llm", or "all" (overrides mode default)
 * - POLL_TIMEOUT_MS: Poll timeout per ticket in ms (default 30000)
 * - POLL_INTERVAL_MS: Poll interval in ms (default 200)
 */

const MAX_VUS = 50;
const MODE_PRESETS = {
  baseline: { vus: 1, iterations: 5, slice: "draftable" },
  concurrent: { vus: 5, iterations: 15, slice: "draftable" },
  peak50: { vus: 50, iterations: 50, slice: "non_llm" },
};

const e2eSuggestionMs = new Trend("e2e_suggestion_ms", true);
const suggestionErrors = new Rate("suggestion_errors");

const scenarioMode = (__ENV.SCENARIO_MODE || "concurrent").toLowerCase();
const preset = MODE_PRESETS[scenarioMode];
if (!preset) {
  throw new Error(
    `Unsupported SCENARIO_MODE '${scenarioMode}': expected baseline, concurrent, or peak50`
  );
}

const configuredVus = Number(__ENV.VUS || preset.vus);
const configuredIterations = Number(__ENV.ITERATIONS || preset.iterations);
if (!Number.isInteger(configuredVus) || configuredVus < 1 || configuredVus > MAX_VUS) {
  throw new Error(`VUS must be an integer in [1, ${MAX_VUS}], got: ${__ENV.VUS || preset.vus}`);
}
if (!Number.isInteger(configuredIterations) || configuredIterations < configuredVus) {
  throw new Error(
    `ITERATIONS (${configuredIterations}) must be >= VUS (${configuredVus}) so all VUs run together`
  );
}

const selectedSlice = (__ENV.MESSAGE_SLICE || preset.slice).toLowerCase();
if (!["all", "draftable", "non_llm"].includes(selectedSlice)) {
  throw new Error(`Unsupported MESSAGE_SLICE '${selectedSlice}': expected all, draftable, non_llm`);
}

export const options = {
  vus: configuredVus,
  iterations: configuredIterations,
  setupTimeout: "180s",
};

const rawMessagesText = __ENV.MESSAGES_FILE ? open(__ENV.MESSAGES_FILE) : "";

function requireEnv(name) {
  const value = (__ENV[name] || "").trim();
  if (!value) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

function parseJsonlMessages(rawText, sliceMode) {
  const allMessages = [];
  const draftableMessages = [];
  const humanAgentMessages = [];
  const nonDraftMessages = [];

  for (const line of rawText.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) {
      continue;
    }
    const parsed = JSON.parse(trimmed);
    const bodyText = (parsed.text || parsed.instruction || "").trim();
    if (!bodyText) {
      continue;
    }
    allMessages.push(bodyText);
    const mustNotDraft = Boolean(parsed.expected && parsed.expected.must_not_draft === true);
    if (!mustNotDraft) {
      draftableMessages.push(bodyText);
      continue;
    }
    nonDraftMessages.push(bodyText);
    if (parsed.true_intent === "human_agent") {
      humanAgentMessages.push(bodyText);
    }
  }

  if (sliceMode === "draftable") {
    return draftableMessages.length > 0 ? draftableMessages : allMessages;
  }
  if (sliceMode === "non_llm") {
    if (humanAgentMessages.length > 0) {
      return humanAgentMessages;
    }
    return nonDraftMessages.length > 0 ? nonDraftMessages : allMessages;
  }
  return allMessages;
}

function uuidV4() {
  const bytes = new Uint8Array(crypto.randomBytes(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return (
    `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-` +
    `${hex.slice(16, 20)}-${hex.slice(20, 32)}`
  );
}

function extractSessionCookie(response) {
  if (
    response.cookies &&
    response.cookies.supportiq_session &&
    response.cookies.supportiq_session.length > 0
  ) {
    return response.cookies.supportiq_session[0].value;
  }
  const setCookieHeader = response.headers["Set-Cookie"] || response.headers["set-cookie"] || "";
  const match = /supportiq_session=([^;]+)/.exec(String(setCookieHeader));
  return match ? match[1] : null;
}

function signIn(baseUrl, origin, loginName, password) {
  const response = http.post(
    `${baseUrl}/v1/sessions`,
    JSON.stringify({ login_name: loginName, password }),
    {
      headers: {
        "Content-Type": "application/json",
        Origin: origin,
      },
    }
  );
  http.cookieJar().clear(baseUrl);
  if (response.status !== 201) {
    throw new Error(`Sign-in failed for ${loginName}: HTTP ${response.status}`);
  }
  const token = extractSessionCookie(response);
  if (!token) {
    throw new Error(`Sign-in did not return supportiq_session cookie for ${loginName}`);
  }
  return token;
}

export function setup() {
  const baseUrl = requireEnv("BASE_URL").replace(/\/+$/, "");
  const origin = requireEnv("ORIGIN");
  const customerUser = requireEnv("CUSTOMER_USER");
  const customerPass = requireEnv("CUSTOMER_PASS");
  const staffUser = requireEnv("STAFF_USER");
  const staffPass = requireEnv("STAFF_PASS");
  requireEnv("MESSAGES_FILE");

  const messages = parseJsonlMessages(rawMessagesText, selectedSlice);
  if (messages.length === 0) {
    throw new Error("MESSAGES_FILE yielded zero valid messages");
  }

  const customerSessions = [];
  const staffSessions = [];
  for (let idx = 0; idx < configuredVus; idx += 1) {
    customerSessions.push(signIn(baseUrl, origin, customerUser, customerPass));
    staffSessions.push(signIn(baseUrl, origin, staffUser, staffPass));
  }

  const ordersResponse = http.get(`${baseUrl}/v1/shop/orders?limit=20`, {
    headers: { Cookie: `supportiq_session=${customerSessions[0]}` },
  });
  if (ordersResponse.status !== 200) {
    throw new Error(`GET /v1/shop/orders failed in setup: HTTP ${ordersResponse.status}`);
  }
  const ordersBody = JSON.parse(ordersResponse.body);
  const orderIds = (ordersBody.items || []).map((entry) => entry.order_id).filter(Boolean);
  if (orderIds.length === 0) {
    throw new Error("Customer account returned 0 orders from GET /v1/shop/orders");
  }

  console.log(
    `k6 setup: mode=${scenarioMode}, vus=${configuredVus}, iterations=${configuredIterations}, ` +
      `slice=${selectedSlice}, messages=${messages.length}, orders=${orderIds.length}`
  );

  return {
    baseUrl,
    origin,
    customerSessions,
    staffSessions,
    orderIds,
    messages,
    pollTimeoutMs: Number(__ENV.POLL_TIMEOUT_MS || 30000),
    pollIntervalSec: Number(__ENV.POLL_INTERVAL_MS || 200) / 1000.0,
  };
}

function isTerminalError(analysisStatus, draftStatus) {
  if (analysisStatus === "unavailable") {
    return true;
  }
  return draftStatus === "unavailable" || draftStatus === "llm_unavailable";
}

export default function (config) {
  const vuIndex = (__VU - 1) % config.customerSessions.length;
  const customerCookie = config.customerSessions[vuIndex];
  const staffCookie = config.staffSessions[vuIndex];
  const orderId = config.orderIds[(__VU + __ITER) % config.orderIds.length];
  const message = config.messages[(__VU * 131 + __ITER) % config.messages.length];

  const startedAt = Date.now();
  const createResponse = http.post(
    `${config.baseUrl}/v1/shop/tickets`,
    JSON.stringify({ order_id: orderId, message }),
    {
      headers: {
        "Content-Type": "application/json",
        Origin: config.origin,
        "Idempotency-Key": uuidV4(),
        Cookie: `supportiq_session=${customerCookie}`,
      },
    }
  );
  if (createResponse.status !== 201) {
    e2eSuggestionMs.add(Date.now() - startedAt);
    suggestionErrors.add(1);
    return;
  }

  const created = JSON.parse(createResponse.body);
  const ticketId = created.ticket_id;
  if (!ticketId) {
    e2eSuggestionMs.add(Date.now() - startedAt);
    suggestionErrors.add(1);
    return;
  }

  while (Date.now() - startedAt < config.pollTimeoutMs) {
    const workspaceResponse = http.get(`${config.baseUrl}/v1/console/tickets/${ticketId}`, {
      headers: { Cookie: `supportiq_session=${staffCookie}` },
    });
    if (workspaceResponse.status !== 200) {
      e2eSuggestionMs.add(Date.now() - startedAt);
      suggestionErrors.add(1);
      return;
    }
    const workspace = JSON.parse(workspaceResponse.body);
    const suggestion = workspace.suggestion;
    const analysisStatus =
      suggestion && suggestion.analysis ? suggestion.analysis.analysis_status : null;
    const draftStatus = suggestion && suggestion.draft ? suggestion.draft.draft_status : null;
    const done =
      suggestion !== null &&
      analysisStatus !== null &&
      analysisStatus !== "pending" &&
      (analysisStatus === "unavailable" || (draftStatus !== null && draftStatus !== "pending"));
    if (done) {
      e2eSuggestionMs.add(Date.now() - startedAt);
      suggestionErrors.add(isTerminalError(analysisStatus, draftStatus) ? 1 : 0);
      return;
    }
    sleep(config.pollIntervalSec);
  }

  e2eSuggestionMs.add(Date.now() - startedAt);
  suggestionErrors.add(1);
}
