# Client builds for test runs

These Bash entry points use the npm workspace commands in the parent repository.
They can be invoked from any working directory. Install the repository's Node/npm
dependencies with `npm ci` first. Desktop also requires the native build
prerequisites used by `apps/desktop/desktop_native` (Rust and platform libraries).

Run the Web script from a terminal with Node/npm on `PATH`. With NVM, install the
version in `.nvmrc` before installing dependencies. Web tests do not need npm on
the test runner's `PATH`.

From the repository root:

| Script                             | Result                                                                                               |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `./e2e/Web/build-and-start.sh`     | Builds and serves the licensed development web vault at `https://localhost:8080` by default.         |
| `./e2e/Browser/build.sh [browser]` | Builds the licensed extension for the selected browser in `apps/browser/build` (default: Chrome).    |
| `./e2e/Desktop/build.sh`           | Builds the native module, then Electron main, renderer, and preload bundles in `apps/desktop/build`. |

Build scripts return a nonzero exit code on failure. They do not install
dependencies or launch the browser/desktop clients. Additional arguments are
forwarded to the final npm build command, for example
`./e2e/Web/build-and-start.sh --port 8081`.

The browser target can be `chrome`, `edge`, `firefox`, `opera`, or `safari`:

```bash
./e2e/Browser/build.sh firefox
./e2e/Browser/build.sh edge --watch
```

Each build writes to the same output directory, so build browser targets sequentially.

The Web script stays in the foreground and watches for changes. Start it manually
and wait for successful compilation before running Web tests. Tests do not start,
build, probe readiness, or stop either the Web server or its backend.

The Web script always uses the standard licensed development workspace command
and the existing `apps/web/config` settings, including `local.json` overrides.

## Running Web tests

Start the [local backend](Server/README.md) from the repository root:

```bash
./e2e/Server/server.sh up
```

Merge the following settings into the ignored `apps/web/config/local.json` to
route the development client to the local backend. Preserve any other local
settings you need. The proxy targets include the self-hosted path prefixes because
the dev proxy strips those prefixes from incoming requests.

```json
{
  "urls": {
    "base": "https://localhost:18080",
    "webVault": "https://localhost:18080",
    "api": "https://localhost:18080/api",
    "identity": "https://localhost:18080/identity",
    "notifications": "https://localhost:18080/notifications",
    "events": "https://localhost:18080/events",
    "icons": "https://localhost:18080/icons",
    "scim": "https://localhost:18080/scim"
  },
  "dev": {
    "port": 18080,
    "proxyApi": "http://localhost:18090/api",
    "proxyIdentity": "http://localhost:18090/identity",
    "proxyNotifications": "http://localhost:18090/notifications",
    "proxyEvents": "http://localhost:18090/events",
    "proxyIcons": "http://localhost:18090/icons",
    "wsConnectSrc": "wss://localhost:18080"
  }
}
```

Start Web in a separate terminal and wait for successful compilation:

```bash
./e2e/Web/build-and-start.sh
```

Use the backend's actual URL in the proxy targets if its port was customized. Then run the tests from
Rider or with `dotnet test e2e/e2e.csproj --filter FullyQualifiedName~e2e.Web.Tests`.
Tests read credentials from `Server/.state/test-environment.json`; a missing
manifest reports the backend startup command. Both servers stay running after tests.

Web tests open `https://localhost:18080` by default. To use another port, set
`E2E_WEB_PORT` in the test runner and update the web URLs, `dev.port`, and
`dev.wsConnectSrc` in `local.json` to match. An unavailable Web server fails normal page
navigation; the tests do not retry server startup or wait for compilation.

## NUnit base classes

Tests in each client directory inherit its `BaseTest`:

```csharp
using NUnit.Framework;

namespace e2e.Web.Tests;

public class AuthenticationTests : e2e.Web.BaseTest
{
    [Test]
    public async Task ShowsLogin()
    {
        await Page.GetByLabel("Email address").FillAsync(Account.Email);
        // Page is the built client; ServerUrl comes from configuration; Account is provisioned per test through Seeder API.
    }
}
```

Use `e2e.Browser.BaseTest` for the extension and `e2e.Desktop.BaseTest` for Electron.
The client base classes provide `Page`, `Group`, `ServerUrl`, and the respective
per-test `Account.Email` / `Account.Password`. Web inherits Dramaturge NUnit's `PageTest`;
Browser and Desktop inherit the shared `e2e.BaseTest`. Client base classes make fixtures parallelizable and create an instance per test case.
Keep mutable state isolated per test; the runtime synchronizes shared build preparation.

For Browser, start the local backend (`./e2e/Server/server.sh up`) and build the target
extension (`./e2e/Browser/build.sh [browser]`) before running tests, matching Web's manual
startup/build model. For Desktop, the runtime verifies temporary Seeder API provisioning,
password login, vault sync, and cleanup; if that check fails or the server manifest is
missing, it runs `Server/server.sh up` and waits for verification to finish, and builds
Desktop once per test process.

- **Web:** reads the existing service manifest, provisions a per-test Seeder API account, and navigates to the manually
  started Web server. Dramaturge `PageTest` opens an isolated browser
  and page per test within the run's shared browser group, configured to accept the
  local development certificate. Web page/component objects own login interactions
  and expose locators; tests own assertions and vault readiness expectations.
  Before navigation, Web tests inject account-specific `localStorage` values for
  extension setup, welcome/upgrade dialogs, vault onboarding, and the new-experience
  tour so authentication tests can reach the vault without unrelated prompts. The account ID
  comes from the current test's Seeder API response.
- **Browser:** reads the existing service manifest and pre-built extension in `apps/browser/build`, launches a fresh headed browser per test (use `xvfb-run` on headless Linux; Chrome `--headless=new` stalls MV3 `chrome.runtime.connect`), installs
  the extension through WebDriver BiDi (staging Chromium builds under `e2e/TestResults/browser-extension/` with a test-only manifest key for deterministic FIDO2 origin allowlisting),
  and opens its popup with `?uilocation=popout`. `ExtensionId` is available to derived tests.
  During setup, `BrowserTestState` pre-configures the Self-hosted `ServerUrl` and dismisses first-run onboarding and encrypted-migration prompts in extension storage before opening the login view.
- **Desktop:** builds the native module and Electron bundles, launches the built
  Electron app with a fresh `BITWARDEN_APPDATA_DIR` and dynamic DevTools port per
  test, and attaches Dramaturge to the actual main window. Choose `ServerUrl` in
  the client's environment selector before logging in. Headed runs require a display;
  headless Linux runs use `xvfb-run` (install Xvfb and xauth).

Teardown closes each Web test's isolated browser, or the custom Browser/Electron
process. Web's namespace setup fixture closes its shared group at namespace teardown. The manually
started Web server and Docker backend remain running. Logs and fresh desktop
profiles are under ignored `e2e/TestResults/`.
Failures and startup timeouts point to the relevant log file.

```bash
dotnet test e2e/e2e.csproj
dotnet test e2e/e2e.csproj --filter FullyQualifiedName~e2e.Web.Tests
dotnet test e2e/e2e.csproj --filter TestCategory=Infrastructure
```

Each client directory has a `SetupFixture.cs` with editable browser and headless
defaults. Environment variables override those defaults independently:

| Client  | Browser override      | Headless override      | Defaults                             |
| ------- | --------------------- | ---------------------- | ------------------------------------ |
| Web     | `E2E_WEB_BROWSER`     | `E2E_WEB_HEADLESS`     | Chrome, headed                       |
| Browser | `E2E_BROWSER_BROWSER` | `E2E_BROWSER_HEADLESS` | Chrome, headed                       |
| Desktop | `E2E_DESKTOP_BROWSER` | `E2E_DESKTOP_HEADLESS` | Electron/Chromium (`chrome`), headed |

Browser values are `chrome`, `firefox`, `edge`, or `safari` for Web (subject to
Dramaturge/platform support), and `chrome`, `firefox`, or `edge` for extension tests.
Desktop attaches to Electron and accepts only `chrome`; selecting another browser
cannot change Electron's engine. Desktop headless mode uses a virtual display on Linux.
Headless values accept `true`/`false` or `1`/`0`.

For example, run headed Firefox Web tests with:

```bash
E2E_WEB_BROWSER=firefox E2E_WEB_HEADLESS=false \
dotnet test e2e/e2e.csproj --filter FullyQualifiedName~e2e.Web.Tests
```

`DRAMATURGE_BROWSER` and `DRAMATURGE_HEADED` remain global fallbacks when the
client-specific variable is absent. `DRAMATURGE_CHANNEL` selects the Web/extension
release channel. Set `E2E_REPO_ROOT` if the test assembly runs outside a repository checkout.

All client bases expose `Seeds`, the per-test [Seeder API session](SeederApi/README.md).
Each session creates a verified free account and a small encrypted vault, then
deletes its play-scoped data during teardown. Web tests do not start backend services.
