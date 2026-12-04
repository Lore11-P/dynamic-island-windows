/**
 * OpenCode V2 plugin: approve permission prompts from the Dynamic Island.
 *
 * Only "ask" evaluations are sent to the island. Any failure leaves the
 * effect untouched, so OpenCode's normal prompt still appears. Explicit deny
 * rules never reach the evaluate hook and are never changed here.
 */
import { Plugin } from "@opencode/plugin"
import { permissionRequest, readDiscovery, requestApproval } from "./island-client.js"

const DEFAULT_TIMEOUT_SECONDS = 45

function optionText(value: unknown): string {
  return typeof value === "string" ? value.trim() : ""
}

function timeoutMs(value: unknown): number {
  const seconds = Number(value)
  if (!Number.isFinite(seconds) || seconds <= 0) return DEFAULT_TIMEOUT_SECONDS * 1000
  return seconds * 1000
}

export default Plugin.define({
  id: "dynamic-island-approvals",
  async setup(ctx) {
    const options = ctx.options ?? {}
    const configuredEndpoint = optionText(options.endpoint)
    const configuredToken = optionText(options.token)
    const budget = timeoutMs(options.timeoutSeconds)
    const defaultDirectory = typeof ctx.location?.directory === "string" ? ctx.location.directory : ""
    const inflight = new Map()

    const registration = await ctx.permission.hook("evaluate", async (event) => {
      if (event.effect !== "ask") return

      // Re-read discovery for every prompt: the island rotates its token when
      // it restarts, and an explicit config option still wins.
      const discovery = readDiscovery()
      const endpoint = configuredEndpoint || discovery.endpoint
      const token = configuredToken || discovery.token
      if (!token || !endpoint) return // keep OpenCode's normal prompt

      let directory = defaultDirectory
      try {
        const session = await ctx.session.get({ sessionID: event.sessionID })
        const sessionDirectory = session?.location?.directory || session?.directory
        if (typeof sessionDirectory === "string" && sessionDirectory) directory = sessionDirectory
      } catch {
        // fall back to the plugin location
      }

      // Collapse duplicate evaluations for the same tool call onto one request.
      const key = [
        event.sessionID,
        event.source?.messageID ?? "",
        event.source?.id ?? "",
        event.action,
        JSON.stringify(event.resources ?? []),
      ].join("|")

      let request = inflight.get(key)
      if (!request) {
        request = requestApproval({
          endpoint,
          token,
          timeoutMs: budget,
          body: permissionRequest(event, directory),
        }).finally(() => inflight.delete(key))
        inflight.set(key, request)
      }

      try {
        const result = await request
        if (result?.decision === "allow") event.effect = "allow"
        if (result?.decision === "deny") {
          event.effect = "deny"
          if (result.reason) event.message = result.reason
        }
      } catch {
        // leave "ask": never allow a tool because of a plugin error
      }
    })

    return () => registration.dispose()
  },
})
