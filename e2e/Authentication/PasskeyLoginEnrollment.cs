using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Dramaturge;
using e2e.SeederApi;
using e2e.ServerApi;

namespace e2e.Authentication;

internal sealed record PrfKeySet(string EncryptedUserKey, string EncryptedPublicKey, string EncryptedPrivateKey);

/// <summary>Enrolls a PRF-enabled login passkey through the server's authenticated WebAuthn endpoints.</summary>
internal sealed class PasskeyLoginEnrollment(string serverUrl, SeederSession seeds) : IDisposable
{
    private readonly ServerApiClient api = new(serverUrl);

    internal Task AuthenticateAsync() => api.AuthenticateAsync(seeds.Account, seeds.KdfIterations, seeds.PlayId);

    internal async Task EnrollPasskeyWithPrfAsync(Page page, string name = "E2E login passkey")
    {
        var attestation = await api.SendAsync(HttpMethod.Post, "webauthn/attestation-options",
            new { masterPasswordHash = api.MasterPasswordHash });
        var token = attestation.GetProperty("token").GetString()!;
        var optionsJson = attestation.GetProperty("options").GetRawText();

        var resultJson = await page.EvaluateAsync<string>($$"""
            async () => {
                const options = {{optionsJson}};
                const decode = value => Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
                const encodeUrl = value => btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
                const encodeB64 = value => btoa(String.fromCharCode(...new Uint8Array(value)));

                const prfSalt = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("passwordless-login")));
                options.challenge = decode(options.challenge);
                options.user.id = decode(options.user.id);
                options.excludeCredentials = (options.excludeCredentials || []).map(c => ({ ...c, id: decode(c.id) }));
                options.extensions = { prf: { eval: { first: prfSalt } } };

                const credential = await navigator.credentials.create({ publicKey: options });
                if (!(credential instanceof PublicKeyCredential)) {
                    throw new Error("navigator.credentials.create did not return a PublicKeyCredential.");
                }

                const prfExt = credential.getClientExtensionResults().prf;
                if (!prfExt?.enabled) {
                    throw new Error("Virtual authenticator did not report PRF support (prf.enabled !== true).");
                }

                let prfFirst = prfExt.results?.first;
                if (!prfFirst) {
                    const assertion = await navigator.credentials.get({
                        publicKey: {
                            challenge: options.challenge,
                            allowCredentials: [{ id: credential.rawId, type: "public-key" }],
                            rpId: options.rp.id,
                            timeout: options.timeout,
                            userVerification: options.authenticatorSelection?.userVerification,
                            extensions: { prf: { eval: { first: prfSalt } } },
                        },
                    });
                    if (assertion instanceof PublicKeyCredential) {
                        prfFirst = assertion.getClientExtensionResults().prf?.results?.first;
                    }
                }

                if (!prfFirst || prfFirst.byteLength === 0) {
                    throw new Error("Virtual authenticator returned no PRF output.");
                }

                return JSON.stringify({
                    deviceResponse: {
                        id: credential.id,
                        rawId: encodeUrl(credential.rawId),
                        type: credential.type,
                        extensions: {},
                        response: {
                            attestationObject: encodeUrl(credential.response.attestationObject),
                            clientDataJSON: encodeUrl(credential.response.clientDataJSON),
                            transports: credential.response.getTransports(),
                        },
                    },
                    prfResultB64: encodeB64(prfFirst),
                });
            }
            """);

        using var parsed = JsonDocument.Parse(resultJson);
        var prfOutput = Convert.FromBase64String(parsed.RootElement.GetProperty("prfResultB64").GetString()!);
        var userKeyBytes = Convert.FromBase64String(seeds.DecryptedUserKeyB64);
        var keySet = BuildPrfKeySet(prfOutput, userKeyBytes);
        var deviceResponse = parsed.RootElement.GetProperty("deviceResponse").Clone();

        await api.SendAsync(HttpMethod.Post, "webauthn", new
        {
            name,
            token,
            supportsPrf = true,
            deviceResponse,
            encryptedUserKey = keySet.EncryptedUserKey,
            encryptedPublicKey = keySet.EncryptedPublicKey,
            encryptedPrivateKey = keySet.EncryptedPrivateKey,
        });
    }

    internal static PrfKeySet BuildPrfKeySet(byte[] prfOutput, byte[] userKeyBytes)
    {
        if (prfOutput.Length < 32)
            throw new ArgumentException("PRF output must be at least 32 bytes.", nameof(prfOutput));
        if (userKeyBytes.Length != 64)
            throw new ArgumentException("User key must be 64 bytes.", nameof(userKeyBytes));

        var prfEncKey = HKDF.Expand(HashAlgorithmName.SHA256, prfOutput, 32, Encoding.UTF8.GetBytes("enc"));
        var prfMacKey = HKDF.Expand(HashAlgorithmName.SHA256, prfOutput, 32, Encoding.UTF8.GetBytes("mac"));
        var userEncKey = userKeyBytes.AsSpan(0, 32).ToArray();
        var userMacKey = userKeyBytes.AsSpan(32, 32).ToArray();

        using var rsa = RSA.Create(2048);
        var pubSpki = rsa.ExportSubjectPublicKeyInfo();
        var privPkcs8 = rsa.ExportPkcs8PrivateKey();

        var encryptedPrivateKey = EncryptAes256CbcHmac(privPkcs8, prfEncKey, prfMacKey);
        var encryptedPublicKey = EncryptAes256CbcHmac(pubSpki, userEncKey, userMacKey);
        var encryptedUserKey = "4." + Convert.ToBase64String(rsa.Encrypt(userKeyBytes, RSAEncryptionPadding.OaepSHA1));
        return new PrfKeySet(encryptedUserKey, encryptedPublicKey, encryptedPrivateKey);
    }

    private static string EncryptAes256CbcHmac(byte[] plaintext, byte[] encKey, byte[] macKey)
    {
        using var aes = Aes.Create();
        aes.Key = encKey;
        aes.GenerateIV();
        var iv = aes.IV;
        var ciphertext = aes.EncryptCbc(plaintext, iv, PaddingMode.PKCS7);
        var macInput = new byte[iv.Length + ciphertext.Length];
        iv.CopyTo(macInput, 0);
        ciphertext.CopyTo(macInput, iv.Length);
        var mac = HMACSHA256.HashData(macKey, macInput);
        return $"2.{Convert.ToBase64String(iv)}|{Convert.ToBase64String(ciphertext)}|{Convert.ToBase64String(mac)}";
    }

    public void Dispose() => api.Dispose();
}
