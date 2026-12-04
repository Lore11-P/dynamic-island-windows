import test from "node:test"
import assert from "node:assert/strict"
import { loadClient } from "./helpers/load-client.mjs"

function baseEvent(overrides = {}) {
  return {
    id: "per_01",
    sessionID: "ses_01",
    action: "bash",
    resources: ["echo ciao"],
    metadata: { command: "echo ciao" },
    ...overrides,
  }
}

test("mapping base: source, tool, summary, details JSON e cwd", async () => {
  const { permissionRequest } = await loadClient()
  const event = baseEvent()
  const directory = "C:\\projects\\demo"

  const request = permissionRequest(event, directory)

  assert.equal(request.source, "opencode")
  assert.equal(request.tool, "bash")
  assert.equal(typeof request.summary, "string")
  assert.ok(request.summary.length > 0)
  assert.ok(request.summary.length <= 200)
  assert.match(request.summary, /echo ciao/)
  const details = JSON.parse(request.details)
  assert.equal(details.action, event.action)
  assert.deepEqual(details.resources, event.resources)
  assert.deepEqual(details.metadata, event.metadata)
  assert.equal(details.sessionID, event.sessionID)
  assert.equal(request.cwd, directory)
})

test("action lunga: tool tagliato a 80 caratteri", async () => {
  const { permissionRequest } = await loadClient()
  const action = "a".repeat(120)

  const request = permissionRequest(baseEvent({ action }), "/tmp")

  assert.equal(request.tool.length, 80)
  assert.ok(request.tool.startsWith("a".repeat(79)))
  assert.ok(request.tool.endsWith("\u2026"))
})

test("summary derivata dalle resources", async () => {
  const { permissionRequest } = await loadClient()
  const event = baseEvent({
    resources: ["unique-resource-token"],
    metadata: {},
  })

  const request = permissionRequest(event, "/tmp")

  assert.match(request.summary, /unique-resource-token/)
})

test("summary derivata dai metadata", async () => {
  const { permissionRequest } = await loadClient()
  const token = "unique-metadata-token"
  const event = baseEvent({
    resources: [],
    metadata: {
      title: `title ${token}`,
      summary: `summary ${token}`,
      command: `command ${token}`,
      description: `description ${token}`,
    },
  })

  const request = permissionRequest(event, "/tmp")

  assert.match(request.summary, new RegExp(token))
})

test("summary lunga da resources/metadata: clip 200 con ellissi", async () => {
  const { permissionRequest } = await loadClient()
  const event = baseEvent({
    resources: [`resource-${"R".repeat(500)}`],
    metadata: { title: `title-${"M".repeat(500)}` },
  })

  const request = permissionRequest(event, "/tmp")

  assert.equal(request.summary.length, 200)
  assert.ok(request.summary.endsWith("\u2026"))
})

test("details lunghi: clip 1000 con ellissi", async () => {
  const { permissionRequest } = await loadClient()
  const event = baseEvent({
    resources: ["x".repeat(800)],
    metadata: { blob: "D".repeat(2000) },
  })

  const request = permissionRequest(event, "/tmp")

  assert.equal(request.details.length, 1000)
  assert.ok(request.details.startsWith("{"))
  assert.ok(request.details.endsWith("\u2026"))
})

test("cwd lunga: clip 500 con ellissi", async () => {
  const { permissionRequest } = await loadClient()
  const directory = `C:\\${"p".repeat(700)}`

  const request = permissionRequest(baseEvent(), directory)

  assert.equal(request.cwd.length, 500)
  assert.ok(request.cwd.startsWith("C:\\"))
  assert.ok(request.cwd.endsWith("\u2026"))
})
