/**
 * roblox-blender-mcp — Cloudflare Worker exposing the Blender render
 * GitHub Actions workflow as MCP tools over HTTP (JSON-RPC 2.0).
 *
 * Endpoints:
 *   GET  /health  -> { ok: true, ... }            (no auth)
 *   POST /mcp     -> MCP JSON-RPC endpoint        (Bearer auth)
 *
 * Required Worker settings (Settings -> Variables and Secrets):
 *   Secret   MCP_BEARER_TOKEN  long random secret (32+ chars); clients
 *                              must send it as "Authorization: Bearer ..."
 *   Secret   GITHUB_TOKEN      fine-grained GitHub token with
 *                              Actions: read/write on the render repo
 *   Variable GITHUB_OWNER      GitHub username, e.g. adityav2095-boop
 *   Variable GITHUB_REPO       roblox-blender-render
 *   Variable GITHUB_WORKFLOW   render.yml
 *   Variable GITHUB_REF        main
 *
 * MCP tools:
 *   render_scene      dispatch the render workflow (frames/fps/size/samples)
 *   list_render_runs  recent workflow runs with status/conclusion/URL
 *   get_render_run    one workflow run by id
 */

const SERVER_INFO = { name: "roblox-blender-mcp", version: "1.0.0" };
const DEFAULT_PROTOCOL = "2025-03-26";

const TOOLS = [
  {
    name: "render_scene",
    description:
      "Start a Blender render of the blocky magic-academy scene by " +
      "dispatching the GitHub Actions workflow. Returns once the run is " +
      "queued; poll list_render_runs for completion and download the " +
      "MP4 from the run's artifacts.",
    inputSchema: {
      type: "object",
      properties: {
        frames: {
          type: "integer",
          description: "Number of frames to render (default 150).",
          minimum: 2,
          maximum: 3600,
        },
        fps: {
          type: "integer",
          description: "Frames per second for the MP4 (default 30).",
          minimum: 1,
          maximum: 60,
        },
        width: {
          type: "integer",
          description: "Render width in px (default 720, vertical 9:16).",
          minimum: 16,
          maximum: 2160,
        },
        height: {
          type: "integer",
          description: "Render height in px (default 1280).",
          minimum: 16,
          maximum: 3840,
        },
        samples: {
          type: "integer",
          description: "Cycles samples per frame (default 16).",
          minimum: 1,
          maximum: 512,
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "list_render_runs",
    description:
      "List recent runs of the render workflow with status, conclusion " +
      "and the GitHub URL where the MP4 artifact can be downloaded.",
    inputSchema: {
      type: "object",
      properties: {
        limit: {
          type: "integer",
          description: "How many runs to return (default 5, max 20).",
          minimum: 1,
          maximum: 20,
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "get_render_run",
    description: "Get the status of one render workflow run by its id.",
    inputSchema: {
      type: "object",
      properties: {
        run_id: {
          type: "integer",
          description: "GitHub Actions workflow run id.",
        },
      },
      required: ["run_id"],
      additionalProperties: false,
    },
  },
];

function json(body, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...extraHeaders },
  });
}

function rpcResult(id, result) {
  return json({ jsonrpc: "2.0", id, result });
}

function rpcError(id, code, message, status = 200) {
  return json({ jsonrpc: "2.0", id, error: { code, message } }, status);
}

function toolText(text, isError = false) {
  return { content: [{ type: "text", text }], isError };
}

/** Length-checked constant-time string comparison. */
function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  const enc = new TextEncoder();
  const ba = enc.encode(a);
  const bb = enc.encode(b);
  let diff = ba.length ^ bb.length;
  const len = Math.max(ba.length, bb.length);
  for (let i = 0; i < len; i++) {
    diff |= (ba[i % ba.length] || 0) ^ (bb[i % bb.length] || 0);
  }
  return diff === 0;
}

function isAuthorized(request, env) {
  if (!env.MCP_BEARER_TOKEN) return false;
  const header = request.headers.get("authorization") || "";
  const match = header.match(/^Bearer\s+(.+)$/i);
  return match !== null && safeEqual(match[1].trim(), env.MCP_BEARER_TOKEN);
}

function githubConfig(env) {
  return {
    owner: env.GITHUB_OWNER,
    repo: env.GITHUB_REPO || "roblox-blender-render",
    workflow: env.GITHUB_WORKFLOW || "render.yml",
    ref: env.GITHUB_REF || "main",
    token: env.GITHUB_TOKEN,
  };
}

async function githubFetch(env, path, init = {}) {
  const { token } = githubConfig(env);
  const response = await fetch(`https://api.github.com${path}`, {
    ...init,
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${token}`,
      "x-github-api-version": "2022-11-28",
      "user-agent": "roblox-blender-mcp-worker",
      ...(init.body ? { "content-type": "application/json" } : {}),
      ...(init.headers || {}),
    },
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  return { ok: response.ok, status: response.status, data };
}

function clampInt(value, fallback, min, max) {
  const n = Number.parseInt(value, 10);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}

async function callTool(name, args, env) {
  const cfg = githubConfig(env);
  if (!cfg.owner || !cfg.token) {
    return toolText(
      "Worker is missing GITHUB_OWNER or GITHUB_TOKEN. " +
        "Set them in Worker Settings -> Variables and Secrets.",
      true,
    );
  }
  const base = `/repos/${encodeURIComponent(cfg.owner)}/${encodeURIComponent(cfg.repo)}`;

  if (name === "render_scene") {
    const inputs = {
      frames: String(clampInt(args.frames, 150, 2, 3600)),
      fps: String(clampInt(args.fps, 30, 1, 60)),
      width: String(clampInt(args.width, 720, 16, 2160)),
      height: String(clampInt(args.height, 1280, 16, 3840)),
      samples: String(clampInt(args.samples, 16, 1, 512)),
    };
    const res = await githubFetch(
      env,
      `${base}/actions/workflows/${encodeURIComponent(cfg.workflow)}/dispatches`,
      {
        method: "POST",
        body: JSON.stringify({ ref: cfg.ref, inputs }),
      },
    );
    if (res.status !== 204) {
      return toolText(
        `GitHub dispatch failed (HTTP ${res.status}): ` +
          `${res.data?.message || JSON.stringify(res.data)}`,
        true,
      );
    }
    return toolText(
      `Render queued on ${cfg.owner}/${cfg.repo} (${cfg.workflow} @ ${cfg.ref}) ` +
        `with inputs ${JSON.stringify(inputs)}. ` +
        `Use list_render_runs to watch progress; the MP4 will be attached ` +
        `to the finished run as the "roblox-blender-render" artifact.`,
    );
  }

  if (name === "list_render_runs") {
    const limit = clampInt(args.limit, 5, 1, 20);
    const res = await githubFetch(
      env,
      `${base}/actions/workflows/${encodeURIComponent(cfg.workflow)}` +
        `/runs?per_page=${limit}`,
    );
    if (!res.ok) {
      return toolText(
        `GitHub runs lookup failed (HTTP ${res.status}): ` +
          `${res.data?.message || JSON.stringify(res.data)}`,
        true,
      );
    }
    const runs = (res.data.workflow_runs || []).map((run) => ({
      id: run.id,
      status: run.status,
      conclusion: run.conclusion,
      created_at: run.created_at,
      url: run.html_url,
    }));
    return toolText(JSON.stringify({ runs }, null, 2));
  }

  if (name === "get_render_run") {
    const runId = Number.parseInt(args.run_id, 10);
    if (!Number.isFinite(runId)) {
      return toolText("run_id must be an integer.", true);
    }
    const res = await githubFetch(env, `${base}/actions/runs/${runId}`);
    if (!res.ok) {
      return toolText(
        `GitHub run lookup failed (HTTP ${res.status}): ` +
          `${res.data?.message || JSON.stringify(res.data)}`,
        true,
      );
    }
    const run = res.data;
    return toolText(
      JSON.stringify(
        {
          id: run.id,
          status: run.status,
          conclusion: run.conclusion,
          created_at: run.created_at,
          updated_at: run.updated_at,
          url: run.html_url,
        },
        null,
        2,
      ),
    );
  }

  return toolText(`Unknown tool: ${name}`, true);
}

async function handleMcp(request, env) {
  if (!isAuthorized(request, env)) {
    return rpcError(null, -32001, "Unauthorized: missing or invalid bearer token.", 401);
  }

  let message;
  try {
    message = await request.json();
  } catch {
    return rpcError(null, -32700, "Parse error: body must be JSON-RPC.", 400);
  }

  const { id, method, params } = message || {};
  const isNotification = id === undefined || id === null;

  switch (method) {
    case "initialize":
      return rpcResult(id, {
        protocolVersion: params?.protocolVersion || DEFAULT_PROTOCOL,
        capabilities: { tools: {} },
        serverInfo: SERVER_INFO,
      });
    case "notifications/initialized":
    case "notifications/cancelled":
      return new Response(null, { status: 202 });
    case "ping":
      return rpcResult(id, {});
    case "tools/list":
      return rpcResult(id, { tools: TOOLS });
    case "tools/call": {
      const name = params?.name;
      const args = params?.arguments || {};
      if (!TOOLS.some((tool) => tool.name === name)) {
        return rpcError(id, -32602, `Unknown tool: ${name}`);
      }
      try {
        return rpcResult(id, await callTool(name, args, env));
      } catch (error) {
        return rpcResult(
          id,
          toolText(`Tool ${name} failed: ${error?.message || error}`, true),
        );
      }
    }
    default:
      if (isNotification) return new Response(null, { status: 202 });
      return rpcError(id, -32601, `Method not found: ${method}`);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "access-control-allow-origin": "*",
          "access-control-allow-methods": "GET, POST, OPTIONS",
          "access-control-allow-headers": "authorization, content-type",
        },
      });
    }

    if (url.pathname === "/health" && request.method === "GET") {
      const cfg = githubConfig(env);
      return json({
        ok: true,
        service: SERVER_INFO.name,
        version: SERVER_INFO.version,
        repo: cfg.owner ? `${cfg.owner}/${cfg.repo}` : null,
        workflow: cfg.workflow,
        ref: cfg.ref,
        configured: Boolean(
          env.MCP_BEARER_TOKEN && env.GITHUB_TOKEN && cfg.owner,
        ),
      });
    }

    if (url.pathname === "/mcp") {
      if (request.method !== "POST") {
        return rpcError(
          null,
          -32000,
          "MCP endpoint accepts POST JSON-RPC requests.",
          405,
        );
      }
      return handleMcp(request, env);
    }

    return json(
      { ok: false, error: "Not found. Use GET /health or POST /mcp." },
      404,
    );
  },
};
