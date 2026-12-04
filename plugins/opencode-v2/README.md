# Dynamic Island approvals for OpenCode V2

Sends OpenCode's `ask` permission prompts to the local Dynamic Island approval
server. Allow / deny answers become the permission effect; everything else
leaves OpenCode's normal prompt untouched.

Requires OpenCode 2.x (`@opencode/plugin` V2 API). This replaces the V1
`scripts/opencode_approval_plugin.js`, which stays for OpenCode 1.x only.

## Install

Either copy this folder into the global plugins directory:

- Windows: `%USERPROFILE%\.config\opencode\plugins\dynamic-island-approvals`
- Linux/macOS: `~/.config/opencode/plugins/dynamic-island-approvals`

or reference this directory from the global `opencode.json(c)` under the V2
`plugins` key:

```jsonc
{
  "plugins": [
    "C:/Users/me/DynamicIsland/plugins/opencode-v2"
  ]
}
```

The path must point to the directory, not to `index.ts`. OpenCode loads the
plugin without a build; config reloads automatically. Keep Dynamic Island
running: it publishes the token and URL used here.

No other configuration is needed. If the host passes plugin options, these are
read (each optional, and they win over discovery):

| Option | Meaning |
| --- | --- |
| `endpoint` | Base URL, must be `http://127.0.0.1:<port>` |
| `token` | Approval token |
| `timeoutSeconds` | Request budget, default `45` |

There is intentionally no default endpoint: if the island has not published
`approvals.url`, the plugin does not send anything and OpenCode keeps its own
prompt. Discovery can also come from `DYNAMIC_ISLAND_APPROVAL_URL`,
`DYNAMIC_ISLAND_APPROVAL_TOKEN`, `DYNAMIC_ISLAND_APPROVAL_TOKEN_FILE` and
`DYNAMIC_ISLAND_DATA_DIR`, or from `approvals.url` / `approvals.json` and
`approvals.token` in the data directory (`%APPDATA%\DynamicIsland` on Windows).
The token is read only from `approvals.token`, never from `approvals.json`.

## Fallback

The hook only acts on `ask`; explicit deny rules are never sent to the island.
A missing token or endpoint, a closed island, a timeout, a non-2xx response or
an unknown decision all leave the effect as `ask`, so the normal OpenCode prompt
appears. Requests are accepted only on loopback HTTP, without redirects,
credentials, paths or query strings. Concurrent evaluations of the same tool
call share one request; there is no retry and the token is never logged.
