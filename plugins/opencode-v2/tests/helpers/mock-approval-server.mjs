import http from "node:http"

/**
 * Minimal loopback HTTP server for approval-client tests. It never binds a
 * fixed port, so it can run alongside the real Dynamic Island server.
 */
export async function startMockApprovalServer(handler) {
  const requests = []

  const server = http.createServer((req, res) => {
    const chunks = []
    req.on("data", (chunk) => chunks.push(chunk))
    req.on("end", () => {
      const request = {
        method: req.method,
        url: req.url,
        headers: req.headers,
        body: Buffer.concat(chunks).toString("utf8"),
      }
      requests.push(request)
      Promise.resolve(handler(req, res, request, requests.length)).catch(() => {
        if (!res.headersSent) {
          res.statusCode = 500
          res.end()
        } else {
          res.destroy()
        }
      })
    })
    req.on("error", () => res.destroy())
  })

  await new Promise((resolve, reject) => {
    server.once("error", reject)
    server.listen(0, "127.0.0.1", resolve)
  })

  const { port } = server.address()

  return {
    endpoint: `http://127.0.0.1:${port}`,
    requests,
    close() {
      return new Promise((resolve) => {
        server.close(resolve)
        server.closeAllConnections?.()
      })
    },
  }
}

export function replyJson(res, status, data) {
  const body = JSON.stringify(data)
  try {
    res.writeHead(status, {
      "content-type": "application/json",
      "content-length": Buffer.byteLength(body),
    })
    res.end(body)
  } catch {
    // The client may have aborted (timeout test); the socket is already gone.
  }
}

export function replyRaw(res, status, body, contentType = "application/json") {
  try {
    res.writeHead(status, {
      "content-type": contentType,
      "content-length": Buffer.byteLength(body),
    })
    res.end(body)
  } catch {
    // Same as replyJson.
  }
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}
