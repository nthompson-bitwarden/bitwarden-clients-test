using System.Text.Json;
using Dramaturge;
using e2e.SeederApi;

namespace e2e.Browser;

internal static class BrowserTestState
{
    internal static async Task ConfigureAsync(Page page, string serverUrl, SeededAccount account)
    {
        if (!Guid.TryParse(account.UserId, out var userId))
            throw new InvalidOperationException("Seeder API returned a missing or invalid account userId.");

        var baseUrl = serverUrl.TrimEnd('/');
        // Match DefaultGlobalState (global_<stateDefinition>_<key>), UserKeyDefinition (user_<userId>_<stateDefinition>_<key>),
        // and AbstractChromeStorageService serialization.
        // Write one key per chrome.storage.local.set call so updates$ (which ignores multi-key changes) propagates each update.
        var stateEntries = new List<KeyValuePair<string, object>>
        {
            new("global_extensionInitialInstall_extensionInstalled", true),
            new("global_vaultBrowserIntroCarousel_introCarouselDismissed", true),
            new("global_vaultBrowserDefaultPasswordManagerPrompt_defaultPasswordManagerPromptDismissed", true),
            new($"user_{userId:D}_encryptedMigration_encryptedMigrationDismissed", DateTime.UtcNow.ToString("O")),
            new("global_environment_environment", new Dictionary<string, object?>
            {
                ["region"] = "Self-hosted",
                ["urls"] = new Dictionary<string, object?>
                {
                    ["base"] = baseUrl,
                    ["api"] = null,
                    ["identity"] = null,
                    ["icons"] = null,
                    ["notifications"] = null,
                    ["events"] = null,
                    ["webVault"] = null,
                    ["keyConnector"] = null,
                    ["send"] = null,
                    ["scim"] = null,
                },
            }),
        };

        var serializedPairs = stateEntries.Select(pair => new
        {
            key = pair.Key,
            wrapped = new Dictionary<string, object>
            {
                ["__json__"] = true,
                ["value"] = JsonSerializer.Serialize(pair.Value),
            },
        });

        await page.EvaluateAsync<bool>($$"""
            async () => {
                const storageArea = globalThis.chrome?.storage?.local ?? globalThis.browser?.storage?.local;
                if (!storageArea) {
                    throw new Error("Extension storage.local API is unavailable on this page.");
                }
                const pairs = {{JsonSerializer.Serialize(serializedPairs)}};
                for (const { key, wrapped } of pairs) {
                    await new Promise((resolve, reject) => {
                        let settled = false;
                        const finish = (err) => {
                            if (settled) return;
                            settled = true;
                            if (err) reject(err);
                            else resolve();
                        };
                        const maybePromise = storageArea.set({ [key]: wrapped }, () => {
                            const lastError = globalThis.chrome?.runtime?.lastError;
                            finish(lastError ? new Error(lastError.message) : null);
                        });
                        if (maybePromise && typeof maybePromise.then === "function") {
                            maybePromise.then(() => finish(null), finish);
                        }
                    });
                }
                return true;
            }
            """);
    }
}
