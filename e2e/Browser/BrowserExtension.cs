using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using Dramaturge.Browsers;

namespace e2e.Browser;

internal static class BrowserExtension
{
    // Test-only RSA-2048 public key (SPKI DER base64) so Chromium always assigns ExpectedExtensionId.
    // No private key exists for this key; never use it for signing or release packaging.
    internal const string ManifestPublicKey =
        "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAr1M9Kk4VhAKOsG/IQJI44j6eCG7DwwqtaNdJ3+FjUxKcQqeWUaRDdHWuR3lqQ3bUWRVeTrQc7upgnY9sJB5KBrBRY6UT7x6M0inc4ILwbEZwuaTCggZtD6mXtnabfYvPbgeCx7KJoIvm+3lxDnByzpNVvYQiWDeXgenbTd9FfBKtK4fIXK0DOF75UKSW3tfaWUVXFj9aDsXKgSAme/jIzx0BA7LNp3n7fuYPonHdKtCiFWJSRb+hmluAsKoG0AQpEUfARqXQlhlPTFsHSmLnACWI7116sL8xO37TBuQfUUVTKZKcmsanPhgXQWhVdBNITb01u9gX27w8gd0px5WoGwIDAQAB";

    internal const string ExpectedExtensionId = "ndcjdkoblkmjmnapkmbolgcmphehfkao";

    private static readonly object Gate = new();
    private static readonly Dictionary<string, DateTime> StagedBuilds = new(StringComparer.OrdinalIgnoreCase);

    internal static string DeriveExtensionId(string publicKeyBase64)
    {
        var der = Convert.FromBase64String(publicKeyBase64);
        var hash = SHA256.HashData(der);
        Span<char> chars = stackalloc char[32];
        for (var i = 0; i < 16; i++)
        {
            chars[i * 2] = (char)('a' + ((hash[i] >> 4) & 0x0f));
            chars[i * 2 + 1] = (char)('a' + (hash[i] & 0x0f));
        }
        return new string(chars);
    }

    internal static string PrepareExtensionDirectory(string repositoryRoot, BrowserKind browser)
    {
        var sourceDir = Path.Combine(repositoryRoot, "apps", "browser", "build");
        var sourceManifest = Path.Combine(sourceDir, "manifest.json");
        if (!File.Exists(sourceManifest))
            throw new InvalidOperationException(
                $"Browser extension build is missing: {sourceManifest}. Run ./e2e/Browser/build.sh {browser.ToString().ToLowerInvariant()} before running Browser tests.");

        if (browser == BrowserKind.Firefox)
            return sourceDir;

        var targetName = browser.ToString().ToLowerInvariant();
        var stagingParent = Path.Combine(repositoryRoot, "e2e", "TestResults", "browser-extension");
        var stagedDir = Path.Combine(stagingParent, targetName);

        lock (Gate)
        {
            var sourceStamp = File.GetLastWriteTimeUtc(sourceManifest);
            if (StagedBuilds.TryGetValue(stagedDir, out var previousStamp) &&
                previousStamp == sourceStamp &&
                File.Exists(Path.Combine(stagedDir, "manifest.json")))
            {
                return stagedDir;
            }

            Directory.CreateDirectory(stagingParent);
            var tempDir = Path.Combine(stagingParent, $"{targetName}-{Guid.NewGuid():N}");
            try
            {
                CopyDirectory(sourceDir, tempDir);
                InjectManifestKey(Path.Combine(tempDir, "manifest.json"), ManifestPublicKey);

                if (Directory.Exists(stagedDir))
                    Directory.Delete(stagedDir, recursive: true);

                Directory.Move(tempDir, stagedDir);
                StagedBuilds[stagedDir] = sourceStamp;
                return stagedDir;
            }
            catch
            {
                if (Directory.Exists(tempDir))
                    Directory.Delete(tempDir, recursive: true);
                throw;
            }
        }
    }

    private static void InjectManifestKey(string manifestPath, string publicKeyBase64)
    {
        var root = JsonNode.Parse(File.ReadAllText(manifestPath))?.AsObject()
            ?? throw new InvalidOperationException($"Invalid manifest JSON at {manifestPath}.");
        root["key"] = publicKeyBase64;
        File.WriteAllText(manifestPath, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
    }

    private static void CopyDirectory(string sourceDir, string destinationDir)
    {
        Directory.CreateDirectory(destinationDir);
        foreach (var file in Directory.EnumerateFiles(sourceDir))
        {
            File.Copy(file, Path.Combine(destinationDir, Path.GetFileName(file)), overwrite: true);
        }
        foreach (var directory in Directory.EnumerateDirectories(sourceDir))
        {
            CopyDirectory(directory, Path.Combine(destinationDir, Path.GetFileName(directory)));
        }
    }
}
