using System.Text.RegularExpressions;
using Dramaturge.Browsers;
using NUnit.Framework;
using e2e.Authentication;
using e2e.Browser.Pages;
using static Dramaturge.Assertions;

namespace e2e.Browser.Tests.Authentication;

public sealed class PasskeyLoginTests : BaseTest
{
    private PasskeyLoginEnrollment Enrollment = null!;
    private LoginPage LoginPage = null!;
    private VaultPage VaultPage = null!;
    private VirtualAuthenticator? authenticator;

    [SetUp]
    public async Task PreparePasskeyAsync()
    {
        LoginPage = new LoginPage(Page);
        VaultPage = new VaultPage(Page);
        Enrollment = new PasskeyLoginEnrollment(ServerUrl, Seeds);
        await Enrollment.AuthenticateAsync();
    }

    [TearDown]
    public async Task RemoveAuthenticatorAsync()
    {
        try
        {
            if (authenticator is not null) await authenticator.DisposeAsync();
        }
        finally
        {
            Enrollment?.Dispose();
        }
    }

    [Test]
    public async Task LogIn_WithPasskey_IsSuccessful()
    {
        //Arrange
        if (SetupFixture.Settings.Browser is not (BrowserKind.Chrome or BrowserKind.Edge))
            Assert.Ignore("Passkey login in the browser extension is supported on Chromium browsers only.");
        authenticator = new VirtualAuthenticator(Page, enablePrf: true);
        await authenticator.InitializeAsync();
        var loginFormComponent = LoginPage.LoginFormComponent;
        await loginFormComponent.LogInWithPasskeyButton.WaitForAsync();
        await Enrollment.EnrollPasskeyWithPrfAsync(Page);
        var signatureCount = await authenticator.GetSignatureCountAsync();

        //Act
        await loginFormComponent.LogInWithPasskeyAsync();

        //Assert
        await Expect(Page).ToHaveUrlAsync(new Regex(@"#/tabs/vault(?:[/?]|$)"));
        await Expect(VaultPage.SeededLogin).ToBeVisibleAsync();
        await Expect(VaultPage.MasterPassword).Not.ToBeVisibleAsync();
        Assert.That(await authenticator.GetSignatureCountAsync(), Is.GreaterThan(signatureCount));
    }
}
