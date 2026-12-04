/**
 * Dynamic Island approval client for the OpenCode V2 permission hook.
 *
 * Node built-ins only and side-effect free: every function is safe to call
 * from a plugin or a test. Nothing here logs, retries or throws.
 */
import fs from "node:fs"
import os from "node:os"
import path from "node:path"

export const DEFAULT_TIMEOUT_MS = 45_000

const MAX_TOOL = 80
const MAX_SUMMARY = 200
const MAX_DETAILS = 1000
const MAX_CWD = 500

function clip(value, limit) {
  const flat = String(value ?? "").split(/\s+/).filter(Boolean).join(" ")
  if (flat.length <= limit) return flat
  return flat.slice(0, Math.max(0, limit - 1)).trimEnd() + "\u2026"
}

/** Keep line breaks: the island shows commands and diffs as they are. */
function clipDetails(value, limit = MAX_DETAILS) {
  const text = String(value ?? "").trim()
  if (text.length <= limit) return text
  return text.slice(0, Math.max(0, limit - 1)).trimEnd() + "\u2026"
}

function text(value) {
  return typeof value === "string" ? value.trim() : ""
}

function summaryOf(event) {
  const meta = event.metadata && typeof event.metadata === "object" ? event.metadata : {}
  for (const key of ["title", "summary", "description"]) {
    const value = meta[key]
    if (typeof value === "string" && value.trim()) return clip(value, MAX_SUMMARY)
  }
  const resources = Array.isArray(event.resources) ? event.resources : []
  if (resources.length > 0) return clip(resources.join(" "), MAX_SUMMARY)
  for (const value of Object.values(meta)) {
    if (typeof value === "string" && value.trim()) return clip(value, MAX_SUMMARY)
  }
  return clip(event.action, MAX_SUMMARY)
}

function detailsOf(event) {
  const payload = {
    action: event.action,
    resources: event.resources,
    agent: event.agent,
    sessionID: event.sessionID,
    metadata: event.metadata,
    source: event.source,
  }
  let json
  try {
    json = JSON.stringify(payload, null, 2)
  } catch {
    json = String(payload)
  }
  return clipDetails(json)
}

/**
 * Build the POST body for one permission evaluation.
 * @param {object} event OpenCode PermissionEvaluation
 * @param {string} directory Working directory shown in the island
 */
export function permissionRequest(event, directory) {
  const value = event && typeof event === "object" ? event : {}
  return {
    source: "opencode",
    tool: clip(value.action, MAX_TOOL),
    summary: summaryOf(value),
    details: detailsOf(value),
    cwd: clip(text(directory), MAX_CWD),
  }
}

function normalizeEndpoint(value) {
  const raw = text(value)
  if (!raw) return ""
  let url
  try {
    url = new URL(raw.includes("://") ? raw : `http://${raw}`)
  } catch {
    return ""
  }
  if (url.protocol !== "http:") return ""
  if (url.hostname !== "127.0.0.1") return ""
  if (!url.port) return ""
  if (url.username || url.password) return ""
  if (url.search || url.hash) return ""
  if (url.pathname !== "/" && url.pathname !== "") return ""
  return url.origin
}

/**
 * POST one request and map the island's answer.
 * Any failure, timeout or unexpected answer returns null; the caller keeps
 * OpenCode's normal prompt. Never throws.
 */
export async function requestApproval({
  endpoint,
  token,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  body,
  fetchImpl = fetch,
} = {}) {
  const base = normalizeEndpoint(endpoint)
  if (!base) return null
  const secret = text(token)
  if (!secret) return null

  const budget = Number.isFinite(timeoutMs) && timeoutMs > 0 ? timeoutMs : DEFAULT_TIMEOUT_MS
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), budget)
  try {
    const doFetch = fetchImpl ?? fetch
    const response = await doFetch(`${base}/request`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Approval-Token": secret,
        "X-Approval-Timeout": String(Math.max(1, Math.floor(budget / 1000) - 1)),
      },
      body: JSON.stringify(body),
      signal: controller.signal,
      redirect: "error",
    })
    if (!response || response.ok !== true) return null
    const data = await response.json()
    if (!data || (data.decision !== "allow" && data.decision !== "deny")) return null
    return {
      decision: data.decision,
      reason: typeof data.reason === "string" ? data.reason : "",
    }
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}

function defaultDataDir(env) {
  if (process.platform === "win32") {
    return path.join(text(env.APPDATA) || os.homedir(), "DynamicIsland")
  }
  const base = text(env.XDG_CONFIG_HOME) || path.join(os.homedir(), ".config")
  return path.join(base, "dynamic-island")
}

function readTextFile(file) {
  const name = text(file)
  if (!name) return ""
  try {
    return fs.readFileSync(name, "utf8").trim()
  } catch {
    return ""
  }
}

function discoveryUrl(dir) {
  const fromFile = readTextFile(path.join(dir, "approvals.url"))
  if (fromFile) return fromFile
  const json = readTextFile(path.join(dir, "approvals.json"))
  if (!json) return ""
  try {
    const data = JSON.parse(json)
    return data && typeof data.url === "string" ? data.url.trim() : ""
  } catch {
    return ""
  }
}

/**
 * Resolve the running island's endpoint and token.
 * Order: explicit arguments, DYNAMIC_ISLAND_* env vars, discovery files.
 * There is intentionally no fallback endpoint: without a discovery URL the
 * caller must keep OpenCode's own prompt (a fake server could bind a fixed port).
 * @param {{dataDir?: string, env?: NodeJS.ProcessEnv}} [options]
 */
export function readDiscovery({ dataDir, env = process.env } = {}) {
  const vars = env && typeof env === "object" ? env : {}
  const dir = text(dataDir) || text(vars.DYNAMIC_ISLAND_DATA_DIR) || defaultDataDir(vars)
  const token =
    text(vars.DYNAMIC_ISLAND_APPROVAL_TOKEN) ||
    readTextFile(vars.DYNAMIC_ISLAND_APPROVAL_TOKEN_FILE) ||
    readTextFile(path.join(dir, "approvals.token"))
  const endpoint = normalizeEndpoint(
    text(vars.DYNAMIC_ISLAND_APPROVAL_URL) || discoveryUrl(dir),
  )
  return { endpoint, token }
}
