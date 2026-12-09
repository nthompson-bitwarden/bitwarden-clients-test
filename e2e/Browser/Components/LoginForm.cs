using Dramaturge;

namespace e2e.Browser.Components;

public sealed class LoginForm(Page page)
{
    public ElementLocator EmailAddress => page.GetByLabel("Email address");
    public ElementLocator MasterPassword => page.GetByLabel("Master password");
    // The icon inside the button adds leading whitespace that breaks exact role-name matching.
    public ElementLocator LogInWithPasskeyButton => page.GetByTestId("login-with-passkey-button");

    public Task LogInWithPasskeyAsync() => LogInWithPasskeyButton.ClickAsync();
}
