import test from "node:test"
import assert from "node:assert/strict"
import { mkdtemp, rm, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { loadClient } from "./helpers/load-client.mjs"

async function tempDataDir(t) {
  const dir = await mkdtemp(join(tmpdir(), "island-discovery-"))
  t.after(() => rm(dir, { recursive: true, force: true }))
  return dir
}

test("legge endpoint da approvals.url e token da approvals.token", async (t) => {
  const dataDir = await tempDataDir(t)
  await writeFile(join(dataDir, "approvals.url"), "http://127.0.0.1:4321", "utf8")
  await writeFile(join(dataDir, "approvals.token"), "file-token", "utf8")

  const { readDiscovery } = await loadClient()
  const discovery = await readDiscovery({ dataDir, env: {} })

  assert.deepEqual(discovery, {
    endpoint: "http://127.0.0.1:4321",
    token: "file-token",
  })
})

test("legge endpoint da approvals.json", async (t) => {
  const dataDir = await tempDataDir(t)
  await writeFile(
    join(dataDir, "approvals.json"),
    JSON.stringify({ url: "http://127.0.0.1:4322", port: 4322 }),
    "utf8",
  )
  await writeFile(join(dataDir, "approvals.token"), "json-token", "utf8")

  const { readDiscovery } = await loadClient()
  const discovery = await readDiscovery({ dataDir, env: {} })

  assert.deepEqual(discovery, {
    endpoint: "http://127.0.0.1:4322",
    token: "json-token",
  })
})

test("gli override da env hanno precedenza sui file", async (t) => {
  const dataDir = await tempDataDir(t)
  await writeFile(join(dataDir, "approvals.url"), "http://127.0.0.1:1111", "utf8")
  await writeFile(join(dataDir, "approvals.token"), "file-token", "utf8")

  const { readDiscovery } = await loadClient()
  const discovery = await readDiscovery({
    dataDir,
    env: {
      DYNAMIC_ISLAND_APPROVAL_URL: "http://127.0.0.1:5555",
      DYNAMIC_ISLAND_APPROVAL_TOKEN: "env-token",
    },
  })

  assert.deepEqual(discovery, {
    endpoint: "http://127.0.0.1:5555",
    token: "env-token",
  })
})

test("senza file ne env non inventa un endpoint", async (t) => {
  const dataDir = await tempDataDir(t)

  const { readDiscovery } = await loadClient()
  const discovery = await readDiscovery({ dataDir, env: {} })

  assert.equal(discovery.endpoint, "")
  assert.equal(discovery.token, "")
})

test("approvals.json malformato non lancia e non inventa un endpoint", async (t) => {
  const dataDir = await tempDataDir(t)
  await writeFile(join(dataDir, "approvals.json"), "{rotto", "utf8")
  await writeFile(join(dataDir, "approvals.token"), "still-here", "utf8")

  const { readDiscovery } = await loadClient()
  const discovery = await readDiscovery({ dataDir, env: {} })

  assert.equal(discovery.endpoint, "")
  assert.equal(discovery.token, "still-here")
})

test("accetta solo loopback http con porta, senza path/query/credenziali", async (t) => {
  const dataDir = await tempDataDir(t)
  const { readDiscovery } = await loadClient()

  const cases = [
    ["http://127.0.0.1:8766", "http://127.0.0.1:8766"],
    ["http://127.0.0.1:8766/", "http://127.0.0.1:8766"],
    ["http://127.0.0.1:8766/request", ""],
    ["http://127.0.0.1:8766?x=1", ""],
    ["http://user@127.0.0.1:8766", ""],
    ["https://127.0.0.1:8766", ""],
    ["http://localhost:8766", ""],
    ["http://192.168.1.10:8766", ""],
    ["http://127.0.0.1", ""],
  ]

  for (const [input, expected] of cases) {
    await writeFile(join(dataDir, "approvals.url"), input, "utf8")
    const discovery = await readDiscovery({ dataDir, env: {} })
    assert.equal(discovery.endpoint, expected, input)
  }
})
