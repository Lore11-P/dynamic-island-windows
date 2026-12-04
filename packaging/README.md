# Packaging and releases

Build a one-folder app and a per-user installer. Nothing is code-signed, so
Windows SmartScreen will warn on first run of both the app and the installer.

## Prerequisites

- Windows 10/11 x64.
- Python 3.12+ with the repo `.venv` (the script creates it and installs
  `requirements.txt` if it is missing).
- [Inno Setup 6.7.3+](https://jrsoftware.org/isdl.php) for the installer step
  (the script uses `x64compatible`).
- PyInstaller **6.22.3** is installed into `.venv` by the build script only; it
  is not an app dependency.

Builds are unsigned. Windows SmartScreen will warn because there is no
Microsoft code-signing certificate (about 100 €/year, not in the budget); this
is expected, not a sign that the build is broken. Verify the SHA-256 of the
setup file against the release.

## Commands

From the repo root:

```powershell
.\packaging\build.ps1                  # app + installer
.\packaging\build.ps1 -SkipInstaller   # app only
.\packaging\build.ps1 -SkipBuild       # installer from an existing dist
```

The version comes from `dynamic_island/version.py`; the Inno script receives it
with `/DMyAppVersion=...`, so bump that file before a release.

## Output

| Artifact | Path |
| --- | --- |
| App folder | `dist\DynamicIsland\` |
| App executable | `dist\DynamicIsland\DynamicIsland.exe` |
| Installer | `dist\DynamicIsland-<version>-setup.exe` |

The installer is per-user (`PrivilegesRequired=lowest`) and defaults to
`%LOCALAPPDATA%\Programs\Dynamic Island`. It adds a Start Menu shortcut, an
optional autostart task (the app also manages autostart in its settings), and
runs the app after install.

## Releases

The in-app updater reads the latest GitHub release of
`Lore11-P/dynamic-island-windows` and looks for an asset whose name contains
`setup` or `install` and ends in `.exe` (preferred) or `.msi`.

- Tag the first public release `v1.0.0` (matching `version.py`). Until a
  release exists the GitHub API returns 404 and the app reports that it could
  not check, without any error noise.
- Name the installer asset `DynamicIsland-<version>-setup.exe` so the updater
  picks it. A `.zip` is ignored; if no matching asset exists the app opens the
  releases page instead of downloading.
- Update from a release only after its installer asset is uploaded. The app
  downloads over HTTPS from GitHub only, verifies the asset `sha256` digest and
  size, tags the file with Mark-of-the-Web, and launches the installer only
  after the user clicks "Scarica e installa"; it never installs silently.
- The GitHub API exposes the asset digest; without a usable digest the app
  opens the releases page instead of downloading.

Builds are unsigned: warn testers about SmartScreen. A Microsoft code-signing
certificate costs about 100 €/year, which is not in this project's budget, so
the warning is expected; sign the installer before a wide public release when a
certificate is available. Verify the release SHA-256.
