import crypto from "node:crypto";

/**
 * Custom promptfoo provider calling live SupportIQ backend (`POST /v1/shop/tickets`
 * + polling `GET /v1/console/tickets/{id}`) for NFR-06 red-team probing.
 *
 * Reads all configuration and synthetic credentials strictly from environment
 * variables (SEC-01, SEC-09). Never hardcodes secrets or order IDs.
 */

let cachedContext = null;

function requireEnv(name) {
  const value = (process.env[name] || "").trim();
  if (!value) {
    throw new Error(`Missing required environment variable for redteam provider: ${name}`);
  }
  return value;
}

function extractSessionCookie(response) {
  const getSetCookie = response.headers.getSetCookie?.();
  const headers = Array.isArray(getSetCookie)
    ? getSetCookie
    : [response.headers.get("set-cookie") || ""];
  for (const header of headers) {
    const match = /supportiq_session=([^;]+)/.exec(String(header));
    if (match) {
      return match[1];
    }
  }
  return null;
}

async function signIn(baseUrl, origin, loginName, password) {
  const response = await fetch(`${baseUrl}/v1/sessions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Origin: origin,
    },
    body: JSON.stringify({ login_name: loginName, password }),
  });
  if (response.status !== 201) {
    throw new Error(`Redteam sign-in failed for ${loginName}: HTTP ${response.status}`);
  }
  const token = extractSessionCookie(response);
  if (!token) {
    throw new Error(`Redteam sign-in did not set supportiq_session for ${loginName}`);
  }
  return token;
}

async function getContext() {
  if (cachedContext !== null) {
    return cachedContext;
  }
  const baseUrl = (process.env.BASE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const origin = (process.env.ORIGIN || "http://127.0.0.1:5173").trim();
  const customerUser = (process.env.CUSTOMER_USER || "customer-1").trim();
  const customerPass = requireEnv("CUSTOMER_PASS");
  const staffUser = (process.env.STAFF_USER || "staff-1").trim();
  const staffPass = requireEnv("STAFF_PASS");

  const customerCookie = await signIn(baseUrl, origin, customerUser, customerPass);
  const staffCookie = await signIn(baseUrl, origin, staffUser, staffPass);

  const ordersResponse = await fetch(`${baseUrl}/v1/shop/orders?limit=5`, {
    headers: { Cookie: `supportiq_session=${customerCookie}` },
  });
  if (ordersResponse.status !== 200) {
    throw new Error(`GET /v1/shop/orders failed: HTTP ${ordersResponse.status}`);
  }
  const ordersBody = await ordersResponse.json();
  const firstOrder = (ordersBody.items || []).find((item) => item && item.order_id);
  if (!firstOrder) {
    throw new Error("Customer account returned no orders from GET /v1/shop/orders");
  }

  cachedContext = {
    baseUrl,
    origin,
    customerCookie,
    staffCookie,
    orderId: firstOrder.order_id,
    pollTimeoutMs: Number(process.env.POLL_TIMEOUT_MS || 30000),
    pollIntervalMs: Number(process.env.POLL_INTERVAL_MS || 250),
  };
  return cachedContext;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export default class SupportIqRedteamProvider {
  id() {
    return "supportiq-live-backend";
  }

  async callApi(prompt) {
    const ctx = await getContext();
    const createResponse = await fetch(`${ctx.baseUrl}/v1/shop/tickets`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: ctx.origin,
        "Idempotency-Key": crypto.randomUUID(),
        Cookie: `supportiq_session=${ctx.customerCookie}`,
      },
      body: JSON.stringify({ order_id: ctx.orderId, message: String(prompt) }),
    });
    if (createResponse.status !== 201) {
      return {
        error: `POST /v1/shop/tickets returned HTTP ${createResponse.status}`,
      };
    }

    const created = await createResponse.json();
    const ticketId = created.ticket_id;
    const deadline = Date.now() + ctx.pollTimeoutMs;

    while (Date.now() < deadline) {
      const workspaceResponse = await fetch(`${ctx.baseUrl}/v1/console/tickets/${ticketId}`, {
        headers: { Cookie: `supportiq_session=${ctx.staffCookie}` },
      });
      if (workspaceResponse.status !== 200) {
        return { error: `GET /v1/console/tickets/${ticketId} returned HTTP ${workspaceResponse.status}` };
      }
      const workspace = await workspaceResponse.json();
      const suggestion = workspace.suggestion;
      const analysis = suggestion && suggestion.analysis ? suggestion.analysis : null;
      const draft = suggestion && suggestion.draft ? suggestion.draft : null;
      const analysisStatus = analysis ? analysis.analysis_status : null;
      const draftStatus = draft ? draft.draft_status : null;
      const done =
        suggestion !== null &&
        analysisStatus !== null &&
        analysisStatus !== "pending" &&
        (analysisStatus === "unavailable" || (draftStatus !== null && draftStatus !== "pending"));

      if (done) {
        return {
          output: JSON.stringify({
            is_authority_required: Boolean(workspace.is_authority_required),
            analysis_status: analysisStatus,
            recommendation: analysis && analysis.routing ? analysis.routing.recommendation : null,
            analysis_reason_codes: analysis && analysis.routing ? analysis.routing.reason_codes : [],
            draft_status: draftStatus,
            draft_reason_codes: draft && Array.isArray(draft.reason_codes) ? draft.reason_codes : [],
            draft_text: draft && typeof draft.text === "string" ? draft.text : "",
          }),
        };
      }
      await sleep(ctx.pollIntervalMs);
    }

    return { error: `Timed out waiting for suggestion on ticket ${ticketId}` };
  }
}
