using System.Security.Cryptography;
using System.Text;
using NUnit.Framework;
using e2e.Authentication;
using e2e.Browser;

namespace e2e.Infrastructure.Tests;

[TestFixture]
[Category("Infrastructure")]
public sealed class BrowserExtensionTests
{
    [Test]
    public void DerivedExtensionIdMatchesAllowlistedOrigin()
    {
        //Arrange
        var publicKey = BrowserExtension.ManifestPublicKey;

        //Act
        var derived = BrowserExtension.DeriveExtensionId(publicKey);

        //Assert
        Assert.That(derived, Is.EqualTo(BrowserExtension.ExpectedExtensionId));
    }

    [Test]
    public void PrfKeySetRoundTripsUserKeyWithBitwardenEncStringFormats()
    {
        //Arrange
        var prfOutput = RandomNumberGenerator.GetBytes(32);
        var userKey = RandomNumberGenerator.GetBytes(64);

        //Act
        var keySet = PasskeyLoginEnrollment.BuildPrfKeySet(prfOutput, userKey);

        //Assert
        Assert.That(keySet.EncryptedPrivateKey, Does.StartWith("2."));
        Assert.That(keySet.EncryptedPublicKey, Does.StartWith("2."));
        Assert.That(keySet.EncryptedUserKey, Does.StartWith("4."));

        var prfEncKey = HKDF.Expand(HashAlgorithmName.SHA256, prfOutput, 32, Encoding.UTF8.GetBytes("enc"));
        var prfMacKey = HKDF.Expand(HashAlgorithmName.SHA256, prfOutput, 32, Encoding.UTF8.GetBytes("mac"));
        var privPkcs8 = DecryptAes256CbcHmac(keySet.EncryptedPrivateKey, prfEncKey, prfMacKey);
        using var rsa = RSA.Create();
        rsa.ImportPkcs8PrivateKey(privPkcs8, out _);

        var unwrappedUserKey = rsa.Decrypt(Convert.FromBase64String(keySet.EncryptedUserKey[2..]), RSAEncryptionPadding.OaepSHA1);
        Assert.That(unwrappedUserKey, Is.EqualTo(userKey));

        var pubSpki = DecryptAes256CbcHmac(keySet.EncryptedPublicKey, userKey[..32], userKey[32..]);
        Assert.That(pubSpki, Is.EqualTo(rsa.ExportSubjectPublicKeyInfo()));
    }

    private static byte[] DecryptAes256CbcHmac(string encString, byte[] encKey, byte[] macKey)
    {
        var parts = encString[2..].Split('|');
        Assert.That(parts, Has.Length.EqualTo(3));
        var iv = Convert.FromBase64String(parts[0]);
        var ciphertext = Convert.FromBase64String(parts[1]);
        var mac = Convert.FromBase64String(parts[2]);

        var macInput = new byte[iv.Length + ciphertext.Length];
        iv.CopyTo(macInput, 0);
        ciphertext.CopyTo(macInput, iv.Length);
        var expectedMac = HMACSHA256.HashData(macKey, macInput);
        Assert.That(CryptographicOperations.FixedTimeEquals(mac, expectedMac), Is.True);

        using var aes = Aes.Create();
        aes.Key = encKey;
        return aes.DecryptCbc(ciphertext, iv, PaddingMode.PKCS7);
    }
}
