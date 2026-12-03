/**
 * OpenCode approval bridge (V1 plugin API: `permission.ask`).
 *
 * V1-only: OpenCode 2.x uses the V2 `Plugin.define/setup` API, which this
 * file does not implement. The Dynamic Island UI says so and does not
 * advertise the plugin to 2.x users.
 *
 * Sends the same summarized request as the Claude hook to the Dynamic Island
 * approval server and turns its answer into the permission decision. Any
 * failure leaves OpenCode's normal prompt untouched, so this never allows a
 * tool on its own.
 *
 * Install: copy this file to `<opencode config>/plugins/dynamic-island-approvals.js`
 * (usually `~/.config/opencode/plugins/`) and restart OpenCode.
 *
 * API: V1 `permission.ask` (installed `@opencode-ai/plugin` types).
 */
import fs from "node:fs"
import os from "node:os"
import path from "node:path"

const DEFAULT_PORT = 8766
const DEFAULT_BUDGET_MS = 50_000
const DATA_DIR_ENV = "DYNAMIC_ISLAND_DATA_DIR"
const TOKEN_ENV = "DYNAMIC_ISLAND_APPROVAL_TOKEN"
const TOKEN_FILE_ENV = "DYNAMIC_ISLAND_APPROVAL_TOKEN_FILE"
const ENDPOINT_ENV = "DYNAMIC_ISLAND_APPROVAL_URL"
const BUDGET_ENV = "DYNAMIC_ISLAND_APPROVAL_TIMEOUT"
const MAX_SUMMARY = 200

export const id = "dynamic-island-approvals"

function dataDir() {
  if (process.env[DATA_DIR_ENV]) return process.env[DATA_DIR_ENV]
  if (process.platform === "win32") {
    return path.join(process.env.APPDATA || os.homedir(), "DynamicIsland")
  }
  const base = process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config")
  return path.join(base, "dynamic-island")
}

function tokenPath() {
  return process.env[TOKEN_FILE_ENV] || path.join(dataDir(), "approvals.token")
}

function readToken() {
  if (process.env[TOKEN_ENV]) return process.env[TOKEN_ENV].trim()
  try {
    return fs.readFileSync(tokenPath(), "utf8").trim()
  } catch {
    return ""
  }
}

function discoveryUrl() {
  const dir = dataDir()
  for (const name of ["approvals.url", "approvals.json"]) {
    try {
      const raw = fs.readFileSync(path.join(dir, name), "utf8").trim()
      if (name.endsWith(".json")) {
        const data = JSON.parse(raw)
        const url = String(data?.url || data?.endpoint || "").trim()
        if (url) return url
      } else if (raw) {
        return raw
      }
    } catch {
      // missing or unreadable discovery file: try the next source
    }
  }
  return ""
}

function endpoint() {
  const raw = (process.env[ENDPOINT_ENV] || discoveryUrl() || "").trim()
  if (!raw) return `http://127.0.0.1:${DEFAULT_PORT}`
  return (raw.includes("://") ? raw : `http://${raw}`).replace(/\/+$/, "")
}

function budgetMs() {
  const seconds = Number(process.env[BUDGET_ENV] || DEFAULT_BUDGET_MS / 1000)
  return Math.max(1, Math.min(55, Number.isFinite(seconds) ? seconds : 50)) * 1000
}

function clip(value, limit = MAX_SUMMARY) {
  const flat = String(value ?? "").split(/\s+/).filter(Boolean).join(" ")
  return flat.length <= limit ? flat : flat.slice(0, limit - 1).trimEnd() + "\u2026"
}

function summaryOf(permission) {
  if (typeof permission.title === "string" && permission.title.trim()) {
    return clip(permission.title)
  }
  const patterns = Array.isArray(permission.pattern)
    ? permission.pattern
    : [permission.pattern]
  return clip([permission.type, ...patterns].filter(Boolean).join(" "))
}

function detailsOf(permission) {
  let text = ""
  try {
    text = JSON.stringify(permission, null, 2)
  } catch {
    text = String(permission ?? "")
  }
  const value = text.trim()
  return value.length <= 1000 ? value : value.slice(0, 999).trimEnd() + "\u2026"
}

async function requestApproval(permission, cwd) {
  const token = readToken()
  if (!token) return null
  const budget = budgetMs()
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), budget)
  try {
    const response = await fetch(`${endpoint()}/request`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Approval-Token": token,
        "X-Approval-Timeout": String(Math.max(1, Math.floor(budget / 1000) - 1)),
      },
      body: JSON.stringify({
        source: "opencode",
        tool: clip(permission.type || "tool", 80),
        summary: summaryOf(permission),
        details: detailsOf(permission),
        cwd: clip(cwd, 500),
      }),
      signal: controller.signal,
    })
    if (!response.ok) return null
    const data = await response.json()
    if (!data || (data.decision !== "allow" && data.decision !== "deny")) return null
    return { decision: data.decision, reason: String(data.reason || "") }
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}

export const server = async (input = {}) => {
  const cwd = typeof input.directory === "string" ? input.directory : ""
  return {
    "permission.ask": async (permission = {}, output = {}) => {
      const result = await requestApproval(permission, cwd)
      if (result?.decision === "allow") {
        output.status = "allow"
      } else if (result?.decision === "deny") {
        output.status = "deny"
      } else {
        // timeout / no server: fall back to OpenCode's own prompt
        output.status = "ask"
      }
    },
  }
}

export default { id, server }
