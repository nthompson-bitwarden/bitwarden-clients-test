using Dramaturge;

namespace e2e.Browser.Pages;

public sealed class VaultPage(Page page)
{
    public ElementLocator SeededLogin => page.GetByText("E2E login", exact: true);
    public ElementLocator MasterPassword => page.GetByLabel("Master password");
}
