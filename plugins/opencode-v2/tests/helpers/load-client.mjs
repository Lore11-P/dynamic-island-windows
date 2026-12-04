import { access } from "node:fs/promises"
import { fileURLToPath, pathToFileURL } from "node:url"

const source = fileURLToPath(new URL("../../src/island-client.js", import.meta.url))
let loaded

/**
 * Loads the implementation once. A missing file is reported as a normal test
 * failure with a clear message instead of an opaque module-resolution stack.
 */
export function loadClient() {
  loaded ??= (async () => {
    try {
      await access(source)
    } catch {
      throw new Error(
        `src/island-client.js non trovato (${source}): eseguire i test dopo l'implementazione del client`,
      )
    }

    const module = await import(pathToFileURL(source).href)
    const fallback = module.default && typeof module.default === "object" ? module.default : {}
    return { ...fallback, ...module }
  })()

  return loaded
}
