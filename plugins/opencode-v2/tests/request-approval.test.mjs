import test from "node:test"
import assert from "node:assert/strict"
import {
  startMockApprovalServer,
  replyJson,
  replyRaw,
  sleep,
} from "./helpers/mock-approval-server.mjs"
import { loadClient } from "./helpers/load-client.mjs"

const requestBody = {
  source: "opencode",
  tool: "bash",
  summary: "git status",
  details: '{\n  "action": "bash"\n}',
  cwd: "C:\\projects\\demo",
}

test("POST /request: payload e header esatti, risposta allow", async (t) => {
  const mock = await startMockApprovalServer((req, res) =>
    replyJson(res, 200, { decision: "allow", reason: "ok" }),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: mock.endpoint,
    token: "secret-token",
    timeoutMs: 45000,
    body: requestBody,
  })

  assert.deepEqual(result, { decision: "allow", reason: "ok" })
  assert.equal(mock.requests.length, 1)

  const [request] = mock.requests
  assert.equal(request.method, "POST")
  assert.equal(request.url, "/request")
  assert.match(request.headers["content-type"], /^application\/json\b/)
  assert.equal(request.headers["x-approval-token"], "secret-token")
  // Header in secondi, un secondo sotto il budget: il client molla prima del server.
  assert.equal(request.headers["x-approval-timeout"], "44")
  assert.deepEqual(JSON.parse(request.body), requestBody)
})

test("deny: restituisce decision e reason del server", async (t) => {
  const mock = await startMockApprovalServer((req, res) =>
    replyJson(res, 200, { decision: "deny", reason: "comando non consentito" }),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: mock.endpoint,
    token: "t",
    timeoutMs: 2000,
    body: requestBody,
  })

  assert.deepEqual(result, { decision: "deny", reason: "comando non consentito" })
  assert.equal(mock.requests[0].headers["x-approval-timeout"], "1")
})

test("decision invalida o assente: null", async (t) => {
  const responses = [{ decision: "maybe" }, { reason: "senza decision" }, null]
  let index = 0
  const mock = await startMockApprovalServer((req, res) =>
    replyJson(res, 200, responses[index++]),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  for (let i = 0; i < responses.length; i += 1) {
    const result = await requestApproval({
      endpoint: mock.endpoint,
      token: "t",
      body: requestBody,
    })
    assert.equal(result, null)
  }
})

test("HTTP 401 e 500: null", async (t) => {
  const statuses = [401, 500]
  const mock = await startMockApprovalServer((req, res, request, count) =>
    replyJson(res, statuses[count - 1] ?? 500, { error: "no" }),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  const unauthorized = await requestApproval({
    endpoint: mock.endpoint,
    token: "tom",
    body: requestBody,
  })
  const serverError = await requestApproval({
    endpoint: mock.endpoint,
    token: "tom",
    body: requestBody,
  })

  assert.equal(unauthorized, null)
  assert.equal(serverError, null)
  assert.equal(mock.requests.length, 2)
})

test("JSON malformato: null", async (t) => {
  const mock = await startMockApprovalServer((req, res) =>
    replyRaw(res, 200, '{"decision": "allow"'),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: mock.endpoint,
    token: "t",
    body: requestBody,
  })

  assert.equal(result, null)
})

test("endpoint non loopback: null senza fare fetch", async () => {
  let called = 0
  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: "http://192.168.1.50:8766",
    token: "t",
    body: requestBody,
    fetchImpl: async () => {
      called += 1
      throw new Error("must not be called")
    },
  })

  assert.equal(result, null)
  assert.equal(called, 0)
})

test("redirect: null e nessun follow", async (t) => {
  let secondHits = 0
  const second = await startMockApprovalServer((req, res) => {
    secondHits += 1
    replyJson(res, 200, { decision: "allow" })
  })
  const first = await startMockApprovalServer((req, res) => {
    res.writeHead(302, { location: `${second.endpoint}/request` })
    res.end()
  })
  t.after(() => first.close())
  t.after(() => second.close())

  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: first.endpoint,
    token: "t",
    body: requestBody,
  })

  assert.equal(result, null)
  assert.equal(secondHits, 0)
})

test("timeout con server lento: null", async (t) => {
  const mock = await startMockApprovalServer(async (req, res) => {
    await sleep(500)
    replyJson(res, 200, { decision: "allow" })
  })
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  const started = Date.now()
  const result = await requestApproval({
    endpoint: mock.endpoint,
    token: "t",
    timeoutMs: 100,
    body: requestBody,
  })
  const elapsed = Date.now() - started

  assert.equal(result, null)
  assert.ok(elapsed < 2000, `timeout troppo lento: ${elapsed}ms`)
  assert.equal(mock.requests.length, 1)
})

test("fetch che lancia: null, nessuna eccezione", async () => {
  const { requestApproval } = await loadClient()
  const result = await requestApproval({
    endpoint: "http://127.0.0.1:1",
    token: "t",
    body: requestBody,
    fetchImpl: async () => {
      throw new Error("offline")
    },
  })

  assert.equal(result, null)
})

test("token mancante: nessuna richiesta HTTP", async (t) => {
  const mock = await startMockApprovalServer((req, res) =>
    replyJson(res, 200, { decision: "allow" }),
  )
  t.after(() => mock.close())

  const { requestApproval } = await loadClient()
  for (const token of ["", undefined, null]) {
    const result = await requestApproval({
      endpoint: mock.endpoint,
      token,
      body: requestBody,
    })
    assert.equal(result, null)
  }

  assert.equal(mock.requests.length, 0)
})
