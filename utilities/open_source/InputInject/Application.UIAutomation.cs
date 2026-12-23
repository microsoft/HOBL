#if WINDOWS
using InputInject.UIAutomation;

namespace InputInject;

// Windows UIA entry points exposed through the existing InputInject plugin.
// Only UIA calls create the retained MTA worker. Input construction and input methods are unchanged.
public partial class Application : IDisposable
{
    private readonly object uiaGate = new();
    private ElementFinder? elementFinder;
    private bool uiaDisposed;

    /// <summary>Finds the first matching descendant in the requested live UIA scope.</summary>
    public GenericLookupResult FindElement(string strategy, string value, string searchScope = "desktop")
    {
        return GetElementFinder().Find(strategy, value, searchScope, multiple: false);
    }

    /// <summary>Finds matching descendants, up to the finder's explicit result limit.</summary>
    public GenericLookupResult FindElements(string strategy, string value, string searchScope = "desktop")
    {
        return GetElementFinder().Find(strategy, value, searchScope, multiple: true);
    }

    /// <summary>Explicitly captures ControlView XML. Element lookups never call this method.</summary>
    public PageSourceResult GetPageSource(string searchScope = "desktop")
    {
        return GetElementFinder().GetPageSource(searchScope);
    }

    /// <summary>Closes a window search scope or element token through UIA WindowPattern.Close.</summary>
    public UiaActionResult CloseWindow(string searchScope)
    {
        return GetElementFinder().CloseWindow(searchScope);
    }

    private ElementFinder GetElementFinder()
    {
        lock (uiaGate)
        {
            ObjectDisposedException.ThrowIf(uiaDisposed, this);
            elementFinder ??= new ElementFinder();
            return elementFinder;
        }
    }

    /// <summary>Stops accepting UIA requests. Does not dispose the existing input/capture resources.</summary>
    public void Dispose()
    {
        lock (uiaGate)
        {
            if (uiaDisposed)
            {
                return;
            }

            uiaDisposed = true;
            elementFinder?.Dispose();
        }
        // Do not change the existing input/capture lifetime or block on an unmanaged UIA provider.
    }
}
#endif