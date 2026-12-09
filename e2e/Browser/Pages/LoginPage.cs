using Dramaturge;
using e2e.Browser.Components;

namespace e2e.Browser.Pages;

public sealed class LoginPage(Page page)
{
    public LoginForm LoginFormComponent { get; } = new(page);
}
