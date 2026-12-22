using System.Collections.Concurrent;
using System.ComponentModel;
using System.Globalization;
using System.Runtime.InteropServices;
using UiaElement = Interop.UIAutomationClient.IUIAutomationElement;
using UiaCondition = Interop.UIAutomationClient.IUIAutomationCondition;
using IUIAutomationCacheRequest = Interop.UIAutomationClient.IUIAutomationCacheRequest;

namespace InputInject.UIAutomation;

/// <summary>
/// Validates requests, then runs live UIA3 searches and explicit XML captures on one MTA worker.
/// Returned tokens identify live COM elements owned by this finder, not XML nodes.
/// </summary>
public sealed class ElementFinder : IDisposable
{
    internal const int MaximumElements = 256;
    private const int StoredElementLimit = 64;
    private const int RequestQueueCapacity = 16;

    private sealed record Request(Action Execute, Action<Exception> Fail);
    private readonly BlockingCollection<Request> requests = new(RequestQueueCapacity);
    private readonly object gate = new();
    private readonly Thread worker;
    private readonly Func<string, string, string, bool, GenericLookupResult> query;
    private readonly Func<string, PageSourceResult> pageSourceQuery;
    private readonly ElementTokenCache<UiaElement> elements = new(StoredElementLimit);
    private NativeUiaClient? nativeUia;
    private bool disposed;

    // Only the worker accesses this property. Invalid requests never initialize COM.
    private NativeUiaClient NativeUia
    {
        get
        {
            nativeUia ??= new NativeUiaClient();
            return nativeUia;
        }
    }

    private static readonly IReadOnlyDictionary<string, int> ControlTypes = UiaControlTypes.ByName;

    public ElementFinder()
    {
        query = Query;
        pageSourceQuery = QueryPageSource;
        worker = StartWorker();
    }

    internal ElementFinder(Func<string, string, string, bool, GenericLookupResult> query,
        Func<string, PageSourceResult>? pageSourceQuery = null)
    {
        this.query = query;
        this.pageSourceQuery = pageSourceQuery ?? QueryPageSource;
        worker = StartWorker();
    }

    private Thread StartWorker()
    {
        var thread = new Thread(Work) { IsBackground = true, Name = "InputInject generic UIA" };
        thread.SetApartmentState(ApartmentState.MTA);
        thread.Start();
        return thread;
    }

    public GenericLookupResult Find(string strategy, string value, string searchScope = "desktop", bool multiple = false)
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(strategy) || value is null || string.IsNullOrWhiteSpace(searchScope))
        {
            return GenericLookupResult.Failure("InvalidArgument", "Strategy, locator value, and search scope are required.");
        }

        if (strategy is not ("name" or "class name" or "accessibility id" or "xpath" or "tag name"))
        {
            return GenericLookupResult.Failure("UnsupportedLocator", "Supported locators: name, class name, accessibility id, xpath, tag name.");
        }

        if (strategy == "xpath")
        {
            try
            {
                var path = LocatorXPath.Parse(value);
                if (path.AllSteps().Any(step => step.Type != "*" && !ControlTypes.ContainsKey(step.Type)))
                {
                    return GenericLookupResult.Failure("UnsupportedXPath", "The XPath contains an unknown UIA control type.");
                }
            }
            catch (NotSupportedException exception)
            {
                return GenericLookupResult.Failure("UnsupportedXPath", exception.Message);
            }
        }

        if (strategy == "tag name" && !ControlTypes.ContainsKey(value))
        {
            return GenericLookupResult.Failure("InvalidArgument", "Tag name must be a UIA control type such as Button or ListItem.");
        }

        if (!IsValidSearchScope(searchScope))
        {
            return GenericLookupResult.Failure("InvalidArgument", "Search scope must be desktop, window:<decimal HWND>, or a returned element token.");
        }

        return Enqueue(
            () => query(strategy, value, searchScope, multiple),
            () => GenericLookupResult.Failure("Busy", "The UIA request queue is full; no lookup was performed."));
    }

    public PageSourceResult GetPageSource(string searchScope = "desktop")
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(searchScope) || !IsValidSearchScope(searchScope))
        {
            return PageSourceResult.Failure("InvalidArgument", "A desktop, window, or returned element search scope is required.");
        }

        return Enqueue(
            () => pageSourceQuery(searchScope),
            () => PageSourceResult.Failure("Busy", "The UIA request queue is full; no page source was captured."));
    }

    public UiaActionResult CloseWindow(string searchScope)
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(searchScope) || searchScope == "desktop" || !IsValidSearchScope(searchScope))
        {
            return UiaActionResult.Failure("InvalidArgument", "Search scope must be window:<decimal HWND> or a returned element token.");
        }

        return Enqueue(
            () => WithSearchScope(
                searchScope,
                scopeElements => NativeUia.TryCloseWindow(scopeElements[0])
                    ? UiaActionResult.Done()
                    : UiaActionResult.Failure("PatternNotSupported", "The element does not support WindowPattern."),
                UiaActionResult.Failure),
            () => UiaActionResult.Failure("Busy", "The UIA request queue is full; no window was closed."));
    }

    private T Enqueue<T>(Func<T> action, Func<T> busyResult)
    {
        var completion = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
            var request = new Request(
                Execute: () => completion.SetResult(action()),
                Fail: exception => completion.SetException(exception));

            // No blocking enqueue, retry or hidden polling when the queue is full.
            if (!requests.TryAdd(request))
            {
                return busyResult();
            }
        }

        return completion.Task.GetAwaiter().GetResult();
    }

    private static bool IsValidSearchScope(string searchScope)
    {
        if (searchScope == "desktop" || searchScope.StartsWith("uia:", StringComparison.Ordinal))
        {
            return true;
        }

        return searchScope.StartsWith("window:", StringComparison.Ordinal)
            && TryWindowHandle(searchScope[7..], out _);
    }

    internal static bool TryWindowHandle(string value, out IntPtr handle)
    {
        handle = IntPtr.Zero;
        if (!ulong.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out ulong numeric) || numeric == 0
            || IntPtr.Size == 4 && numeric > uint.MaxValue)
        {
            return false;
        }

        handle = IntPtr.Size == 8 ? new IntPtr(unchecked((long)numeric)) : new IntPtr(unchecked((int)numeric));
        return true;
    }

    private void Work()
    {
        try
        {
            foreach (Request request in requests.GetConsumingEnumerable())
            {
                try
                {
                    request.Execute();
                }
                catch (Exception exception)
                {
                    // Preserve propagation to this caller while keeping the worker alive.
                    request.Fail(exception);
                }
            }
        }
        finally
        {
            elements.Clear();
            nativeUia = null;
            requests.Dispose();
        }
    }

    public void Dispose()
    {
        lock (gate)
        {
            if (disposed)
            {
                return;
            }

            disposed = true;
            requests.CompleteAdding();
        }
        // Never block shutdown on an unresponsive unmanaged provider. The worker drains and releases its references.
    }

    private GenericLookupResult Query(string strategy, string value, string searchScope, bool multiple)
    {
        return WithSearchScope(searchScope, scopeElements =>
        {
            var cache = NativeUia.CreateSnapshotCacheRequest(SnapshotProperties);
            var matches = new List<UiaElement>();
            foreach (UiaElement scopeElement in scopeElements)
            {
                foreach (UiaElement match in Search(scopeElement, strategy, value, multiple, cache))
                {
                    matches.Add(match);
                    if (matches.Count > MaximumElements)
                    {
                        return GenericLookupResult.Failure("ResultLimitExceeded", $"More than {MaximumElements} elements matched; use a narrower scope or locator.");
                    }

                    if (!multiple)
                    {
                        break;
                    }
                }

                if (!multiple && matches.Count != 0)
                {
                    break;
                }
            }

            if (matches.Count == 0 && !multiple)
            {
                return GenericLookupResult.Failure("NotFound", "No matching element was found in the requested scope.");
            }

            // Build every snapshot before publishing tokens, so failures cannot evict references or publish a partial response.
            var snapshots = matches.Select(element => Snapshot(element, searchScope)).ToArray();
            var tokens = elements.AddBatch(matches);
            for (int index = 0; index < snapshots.Length; index++)
            {
                snapshots[index] = snapshots[index] with { ElementId = tokens[index] };
            }

            return GenericLookupResult.Found(snapshots);
        }, GenericLookupResult.Failure);
    }

    private PageSourceResult QueryPageSource(string searchScope)
    {
        return WithSearchScope(
            searchScope,
            scopeElements => PageSourceResult.Found(PageSourceSerializer.Serialize(scopeElements, NativeUia)),
            PageSourceResult.Failure);
    }

    private T WithSearchScope<T>(string searchScope, Func<IReadOnlyList<UiaElement>, T> action, Func<string, string, T> failure)
    {
        using var process = System.Diagnostics.Process.GetCurrentProcess();
        if (!Environment.UserInteractive || process.SessionId == 0)
        {
            return failure("InteractiveDesktopRequired", "Run the server in the signed-in user's desktop session.");
        }

        // Bounds use the process DPI awareness, the same space Tap normalizes in.
        try
        {
            var scopeElements = ResolveSearchScope(searchScope);
            if (scopeElements.Count == 0)
            {
                return failure("ScopeNotFound", "The requested window was not found.");
            }

            return action(scopeElements);
        }
        catch (StaleTokenException exception)
        {
            return failure("StaleElementReference", exception.Message);
        }
        catch (COMException exception)
        {
            return failure(NativeErrorCode(searchScope, exception.HResult), exception.Message);
        }
        catch (Win32Exception exception)
        {
            return failure("ProviderFailure", exception.Message);
        }
        catch (UnauthorizedAccessException exception)
        {
            return failure("ProviderFailure", exception.Message);
        }
    }

    internal static string NativeErrorCode(string searchScope, int hresult)
    {
        bool tokenBecameUnavailable = hresult == NativeUiaClient.ElementNotAvailableHResult
            && searchScope.StartsWith("uia:", StringComparison.Ordinal);

        return tokenBecameUnavailable ? "StaleElementReference" : "ProviderFailure";
    }

    private IReadOnlyList<UiaElement> ResolveSearchScope(string searchScope)
    {
        if (searchScope.StartsWith("uia:", StringComparison.Ordinal))
        {
            if (!elements.TryGet(searchScope, out UiaElement? element))
            {
                throw new StaleTokenException();
            }

            // A token can still be cached even after its provider has destroyed the element.
            _ = NativeUia.ReadCurrentProperty(element!, UiaProperties.ProcessId);
            return new[] { element! };
        }
        if (searchScope.StartsWith("window:", StringComparison.Ordinal))
        {
            TryWindowHandle(searchScope[7..], out IntPtr handle);
            try
            {
                var element = NativeUia.GetElementFromHandle(handle);
                return element is null ? Array.Empty<UiaElement>() : new[] { element };
            }
            catch (ArgumentException)
            {
                return Array.Empty<UiaElement>();
            }
            catch (COMException exception) when (
                exception.HResult == NativeUiaClient.ElementNotAvailableHResult
                || exception.HResult == NativeUiaClient.InvalidArgumentHResult)
            {
                return Array.Empty<UiaElement>();
            }
        }
        return new[] { NativeUia.GetRootElement() };
    }

    // Every returned element carries SnapshotProperties in its cache.
    private IEnumerable<UiaElement> Search(
        UiaElement searchScope, string strategy, string value, bool multiple, IUIAutomationCacheRequest cache)
    {
        if (strategy != "xpath")
        {
            // Build COM conditions directly, without initializing the managed search API.
            UiaCondition condition = strategy switch
            {
                "name" => NativeUia.CreatePropertyCondition(UiaProperties.Name, value),
                "class name" => NativeUia.CreatePropertyCondition(UiaProperties.ClassName, value),
                "accessibility id" => NativeUia.CreatePropertyCondition(UiaProperties.AutomationId, value),
                _ => NativeUia.CreatePropertyCondition(UiaProperties.ControlType, ControlTypes[value])
            };
            return NativeUia.FindDescendants(searchScope, condition, multiple, cache);
        }

        LocatorXPath path = LocatorXPath.Parse(value);
        if (CanUseNativeXPathSearch(path))
        {
            return SearchSingleXPathStep(searchScope, path.Steps[0], multiple, cache);
        }

        // Positions, child axes, multi-step paths, unions and relative-path predicates require a live ControlView walk.
        // This does not generate XML, search page source or retry a failed lookup.
        return path.Select(
            searchScope,
            NativeUia.EnumerateControlViewChildren,
            MatchesControlType,
            Matches).Select(element => NativeUia.BuildCache(element, cache));
    }

    internal static bool CanUseNativeXPathSearch(LocatorXPath path)
    {
        return path.Steps.Count == 1 && path.Steps[0].Descendant
            && path.Steps[0].Predicates.All(predicate => predicate.Position == 0
                && predicate.AnyOf.All(group => group.All(test => test.Path is null)));
    }

    private IEnumerable<UiaElement> SearchSingleXPathStep(
        UiaElement searchScope, LocatorXPath.Step step, bool multiple, IUIAutomationCacheRequest cache)
    {
        var conditions = new List<UiaCondition>();
        if (step.Type != "*")
        {
            conditions.Add(NativeUia.CreatePropertyCondition(
                UiaProperties.ControlType, ControlTypes[step.Type]));
        }

        foreach (var predicate in step.Predicates)
        {
            conditions.Add(NativeUia.CombineAnyConditions(predicate.AnyOf
                .Select(group => NativeUia.CombineConditions(group.Select(Condition).ToList()))
                .ToList()));
        }

        return NativeUia.FindDescendants(searchScope, NativeUia.CombineConditions(conditions), multiple, cache);
    }

    private UiaCondition Condition(LocatorXPath.Test test) => test.Contains
        ? NativeUia.CreateSubstringCondition(Attribute(test.Attribute), test.Value)
        : test.Attribute == "IsPassword"
            ? NativeUia.CreatePropertyCondition(UiaProperties.IsPassword, test.Value == "True")
            : NativeUia.CreatePropertyCondition(Attribute(test.Attribute), test.Value);

    private bool MatchesControlType(UiaElement element, string type)
    {
        if (type == "*")
        {
            return true;
        }

        var actual = NativeUia.ReadCurrentProperty(element, UiaProperties.ControlType);
        return Equals(actual, UiaControlTypes.ProgrammaticName(ControlTypes[type]));
    }

    private static UiaProperty Attribute(string name) => name switch
    {
        "Name" => UiaProperties.Name,
        "ClassName" => UiaProperties.ClassName,
        "AutomationId" => UiaProperties.AutomationId,
        "IsPassword" => UiaProperties.IsPassword,
        _ => throw new InvalidOperationException("Unsupported compiled XPath attribute.")
    };

    private bool Matches(UiaElement element, LocatorXPath.Test test)
    {
        if (test.Attribute == "IsPassword")
        {
            bool isPassword = NativeUia.ReadCurrentProperty(element, UiaProperties.IsPassword) is true;
            return (isPassword ? "True" : "False") == test.Value;
        }

        var actual = NativeUia.ReadCurrentProperty(element, Attribute(test.Attribute)) as string ?? "";
        if (test.Contains)
        {
            return actual.Contains(test.Value, StringComparison.Ordinal);
        }

        return actual == test.Value;
    }

    private static readonly UiaProperty[] SnapshotProperties =
    {
        UiaProperties.Name,
        UiaProperties.ControlType,
        UiaProperties.AutomationId,
        UiaProperties.ClassName,
        UiaProperties.ProcessId,
        UiaProperties.IsEnabled,
        UiaProperties.IsOffscreen,
        UiaProperties.NativeWindowHandle,
        UiaProperties.BoundingRectangle,
        UiaProperties.ToggleState,
        UiaProperties.IsSelected
    };

    // The element must come from Search, which already cached SnapshotProperties.
    private GenericElementSnapshot Snapshot(UiaElement element, string scope)
    {
        T Read<T>(UiaProperty property)
        {
            // Lookup snapshots historically used defaults for unsupported properties.
            return (T)NativeUia.ReadCachedProperty(element, property, ignoreDefaultValue: false)!;
        }

        // Null when the element does not support the pattern, rather than UIA's default value.
        var toggleState = NativeUia.ReadCachedProperty(element, UiaProperties.ToggleState) as string;
        var isSelected = NativeUia.ReadCachedProperty(element, UiaProperties.IsSelected) as bool?;

        var bounds = Read<ScreenBounds>(UiaProperties.BoundingRectangle);
        return new GenericElementSnapshot(
            ElementId: "", // Assigned only after every snapshot in the batch succeeds.
            Name: Read<string>(UiaProperties.Name),
            ControlType: Read<string>(UiaProperties.ControlType),
            AutomationId: Read<string>(UiaProperties.AutomationId),
            ClassName: Read<string>(UiaProperties.ClassName),
            ProcessId: Read<int>(UiaProperties.ProcessId),
            IsEnabled: Read<bool>(UiaProperties.IsEnabled),
            IsOffscreen: Read<bool>(UiaProperties.IsOffscreen),
            NativeWindowHandle: Read<int>(UiaProperties.NativeWindowHandle),
            Bounds: bounds,
            ClickPoint: new ScreenPoint(bounds.X + bounds.Width / 2, bounds.Y + bounds.Height / 2),
            Scope: scope,
            ToggleState: toggleState,
            IsSelected: isSelected);
    }

    private sealed class StaleTokenException : Exception
    {
        internal StaleTokenException() : base("The element token has expired or is not owned by this finder; locate the element again.") { }
    }
}

// Only the owning MTA worker accesses this FIFO cache. A response never evicts its own tokens.
internal sealed class ElementTokenCache<T> where T : class
{
    private readonly int capacity;
    private readonly Dictionary<string, T> entries = new(StringComparer.Ordinal);
    private readonly Queue<string> order = new();
    internal ElementTokenCache(int capacity)
    {
        this.capacity = capacity;
    }

    internal bool TryGet(string token, out T? value)
    {
        return entries.TryGetValue(token, out value);
    }

    internal IReadOnlyList<string> AddBatch(IReadOnlyList<T> values)
    {
        // Evict old tokens before adding any new ones; a batch never evicts itself.
        // A batch larger than capacity replaces everything and is trimmed by the next batch.
        while (order.Count > 0 && entries.Count + values.Count > capacity)
        {
            string oldestToken = order.Dequeue();
            entries.Remove(oldestToken);
        }

        var tokens = new string[values.Count];
        for (int i = 0; i < values.Count; i++)
        {
            string token = "uia:" + Guid.NewGuid().ToString("N");
            entries.Add(token, values[i]);
            order.Enqueue(token);
            tokens[i] = token;
        }
        return tokens;
    }
    internal void Clear()
    {
        entries.Clear();
        order.Clear();
    }
}