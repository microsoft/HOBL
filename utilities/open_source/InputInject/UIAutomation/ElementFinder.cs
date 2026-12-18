using System.Collections.Concurrent;
using System.ComponentModel;
using System.Globalization;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Automation;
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

    // These are static metadata descriptors, not managed UIA desktop queries.
    private static readonly IReadOnlyDictionary<string, ControlType> ControlTypes = typeof(ControlType)
        .GetFields(BindingFlags.Public | BindingFlags.Static)
        .Where(field => field.FieldType == typeof(ControlType))
        .ToDictionary(field => field.Name, field => (ControlType)field.GetValue(null)!, StringComparer.Ordinal);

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

    public GenericLookupResult Find(string strategy, string value, string root = "desktop", bool multiple = false)
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(strategy) || value is null || string.IsNullOrWhiteSpace(root))
        {
            return GenericLookupResult.Failure("InvalidArgument", "Strategy, locator value, and root are required.");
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
                if (path.Steps.Any(step => step.Type != "*" && !ControlTypes.ContainsKey(step.Type)))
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

        if (!IsValidRoot(root))
        {
            return GenericLookupResult.Failure("InvalidArgument", "Root must be desktop, window:<decimal HWND>, or a returned element token.");
        }

        return Enqueue(
            () => query(strategy, value, root, multiple),
            () => GenericLookupResult.Failure("Busy", "The UIA request queue is full; no lookup was performed."));
    }

    public PageSourceResult GetPageSource(string root = "desktop")
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(root) || !IsValidRoot(root))
        {
            return PageSourceResult.Failure("InvalidArgument", "A desktop, window, or returned element root is required.");
        }

        return Enqueue(
            () => pageSourceQuery(root),
            () => PageSourceResult.Failure("Busy", "The UIA request queue is full; no page source was captured."));
    }

    public UiaActionResult CloseWindow(string root)
    {
        lock (gate)
        {
            ObjectDisposedException.ThrowIf(disposed, this);
        }

        if (string.IsNullOrWhiteSpace(root) || root == "desktop" || !IsValidRoot(root))
        {
            return UiaActionResult.Failure("InvalidArgument", "Root must be window:<decimal HWND> or a returned element token.");
        }

        return Enqueue(
            () => WithRoots(
                root,
                roots => NativeUia.TryCloseWindow(roots[0])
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

    private static bool IsValidRoot(string root)
    {
        if (root == "desktop" || root.StartsWith("uia:", StringComparison.Ordinal))
        {
            return true;
        }

        return root.StartsWith("window:", StringComparison.Ordinal)
            && TryWindowHandle(root[7..], out _);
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

    private GenericLookupResult Query(string strategy, string value, string root, bool multiple)
    {
        return WithRoots(root, roots =>
        {
            var cache = NativeUia.CreateSnapshotCacheRequest(SnapshotProperties);
            var matches = new List<UiaElement>();
            foreach (UiaElement scope in roots)
            {
                foreach (UiaElement match in Search(scope, strategy, value, multiple, cache))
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
            var snapshots = matches.Select(element => Snapshot(element, root)).ToArray();
            var tokens = elements.AddBatch(matches);
            for (int index = 0; index < snapshots.Length; index++)
            {
                snapshots[index] = snapshots[index] with { ElementId = tokens[index] };
            }

            return GenericLookupResult.Found(snapshots);
        }, GenericLookupResult.Failure);
    }

    private PageSourceResult QueryPageSource(string root)
    {
        return WithRoots(
            root,
            roots => PageSourceResult.Found(PageSourceSerializer.Serialize(roots, NativeUia)),
            PageSourceResult.Failure);
    }

    private T WithRoots<T>(string root, Func<IReadOnlyList<UiaElement>, T> action, Func<string, string, T> failure)
    {
        using var process = System.Diagnostics.Process.GetCurrentProcess();
        if (!Environment.UserInteractive || process.SessionId == 0)
        {
            return failure("InteractiveDesktopRequired", "Run the server in the signed-in user's desktop session.");
        }

        // Bounds use the process DPI awareness, the same space Tap normalizes in.
        try
        {
            var roots = ResolveRoots(root);
            if (roots.Count == 0)
            {
                return failure("ScopeNotFound", "The requested window was not found.");
            }

            return action(roots);
        }
        catch (StaleTokenException exception)
        {
            return failure("StaleElementReference", exception.Message);
        }
        catch (ElementNotAvailableException exception)
        {
            string errorCode = root.StartsWith("uia:", StringComparison.Ordinal)
                ? "StaleElementReference"
                : "ProviderFailure";
            return failure(errorCode, exception.Message);
        }
        catch (COMException exception)
        {
            return failure(NativeErrorCode(root, exception.HResult), exception.Message);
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

    internal static string NativeErrorCode(string root, int hresult)
    {
        bool tokenBecameUnavailable = hresult == NativeUiaClient.ElementNotAvailableHResult
            && root.StartsWith("uia:", StringComparison.Ordinal);

        return tokenBecameUnavailable ? "StaleElementReference" : "ProviderFailure";
    }

    private IReadOnlyList<UiaElement> ResolveRoots(string root)
    {
        if (root.StartsWith("uia:", StringComparison.Ordinal))
        {
            if (!elements.TryGet(root, out UiaElement? element))
            {
                throw new StaleTokenException();
            }

            // A token can still be cached even after its provider has destroyed the element.
            _ = NativeUia.ReadCurrentProperty(element!, AutomationElement.ProcessIdProperty);
            return new[] { element! };
        }
        if (root.StartsWith("window:", StringComparison.Ordinal))
        {
            TryWindowHandle(root[7..], out IntPtr handle);
            try
            {
                var element = NativeUia.GetElementFromHandle(handle);
                return element is null ? Array.Empty<UiaElement>() : new[] { element };
            }
            catch (ElementNotAvailableException)
            {
                return Array.Empty<UiaElement>();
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
        UiaElement root, string strategy, string value, bool multiple, IUIAutomationCacheRequest cache)
    {
        if (strategy != "xpath")
        {
            // Build COM conditions directly, without initializing the managed search API.
            UiaCondition condition = strategy switch
            {
                "name" => NativeUia.CreatePropertyCondition(AutomationElement.NameProperty, value),
                "class name" => NativeUia.CreatePropertyCondition(AutomationElement.ClassNameProperty, value),
                "accessibility id" => NativeUia.CreatePropertyCondition(AutomationElement.AutomationIdProperty, value),
                _ => NativeUia.CreatePropertyCondition(AutomationElement.ControlTypeProperty, ControlTypes[value])
            };
            return NativeUia.FindDescendants(root, condition, multiple, cache);
        }

        LocatorXPath path = LocatorXPath.Parse(value);
        if (CanUseNativeXPathSearch(path))
        {
            return SearchSingleXPathStep(root, path.Steps[0], multiple, cache);
        }

        // Positions, child axes and multi-step paths require a live ControlView walk.
        // This does not generate XML, search page source or retry a failed lookup.
        return path.Select(
            root,
            NativeUia.EnumerateControlViewChildren,
            MatchesControlType,
            Matches).Select(element => NativeUia.BuildCache(element, cache));
    }

    internal static bool CanUseNativeXPathSearch(LocatorXPath path)
    {
        return path.Steps.Count == 1 && path.Steps[0].Descendant
            && path.Steps[0].Predicates.All(predicate => predicate.Position == 0);
    }

    private IEnumerable<UiaElement> SearchSingleXPathStep(
        UiaElement root, LocatorXPath.Step step, bool multiple, IUIAutomationCacheRequest cache)
    {
        var conditions = new List<UiaCondition>();
        if (step.Type != "*")
        {
            conditions.Add(NativeUia.CreatePropertyCondition(
                AutomationElement.ControlTypeProperty, ControlTypes[step.Type]));
        }

        foreach (var predicate in step.Predicates)
        {
            conditions.Add(NativeUia.CombineAnyConditions(predicate.AnyOf
                .Select(group => NativeUia.CombineConditions(group.Select(Condition).ToList()))
                .ToList()));
        }

        return NativeUia.FindDescendants(root, NativeUia.CombineConditions(conditions), multiple, cache);
    }

    private UiaCondition Condition(LocatorXPath.Test test) => test.Contains
        ? NativeUia.CreateSubstringCondition(Attribute(test.Attribute), test.Value)
        : NativeUia.CreatePropertyCondition(Attribute(test.Attribute), test.Value);

    private bool MatchesControlType(UiaElement element, string type)
    {
        if (type == "*")
        {
            return true;
        }

        var actual = NativeUia.ReadCurrentProperty(element, AutomationElement.ControlTypeProperty);
        return Equals(actual, ControlTypes[type]);
    }

    private static AutomationProperty Attribute(string name) => name switch
    {
        "Name" => AutomationElement.NameProperty,
        "ClassName" => AutomationElement.ClassNameProperty,
        "AutomationId" => AutomationElement.AutomationIdProperty,
        _ => throw new InvalidOperationException("Unsupported compiled XPath attribute.")
    };

    private bool Matches(UiaElement element, LocatorXPath.Test test)
    {
        var actual = NativeUia.ReadCurrentProperty(element, Attribute(test.Attribute)) as string ?? "";
        if (test.Contains)
        {
            return actual.Contains(test.Value, StringComparison.Ordinal);
        }

        return actual == test.Value;
    }

    private static readonly AutomationProperty[] SnapshotProperties =
    {
        AutomationElement.NameProperty,
        AutomationElement.ControlTypeProperty,
        AutomationElement.AutomationIdProperty,
        AutomationElement.ClassNameProperty,
        AutomationElement.ProcessIdProperty,
        AutomationElement.IsEnabledProperty,
        AutomationElement.IsOffscreenProperty,
        AutomationElement.NativeWindowHandleProperty,
        AutomationElement.BoundingRectangleProperty,
        TogglePattern.ToggleStateProperty,
        SelectionItemPattern.IsSelectedProperty
    };

    // The element must come from Search, which already cached SnapshotProperties.
    private GenericElementSnapshot Snapshot(UiaElement element, string scope)
    {
        T Read<T>(AutomationProperty property)
        {
            // Lookup snapshots historically used defaults for unsupported properties.
            return (T)NativeUia.ReadCachedProperty(element, property, ignoreDefaultValue: false)!;
        }

        // Null when the element does not support the pattern, rather than UIA's default value.
        var toggleState = NativeUia.ReadCachedProperty(element, TogglePattern.ToggleStateProperty) as ToggleState?;
        var isSelected = NativeUia.ReadCachedProperty(element, SelectionItemPattern.IsSelectedProperty) as bool?;

        var bounds = Read<System.Windows.Rect>(AutomationElement.BoundingRectangleProperty);
        return new GenericElementSnapshot(
            ElementId: "", // Assigned only after every snapshot in the batch succeeds.
            Name: Read<string>(AutomationElement.NameProperty),
            ControlType: Read<ControlType>(AutomationElement.ControlTypeProperty).ProgrammaticName,
            AutomationId: Read<string>(AutomationElement.AutomationIdProperty),
            ClassName: Read<string>(AutomationElement.ClassNameProperty),
            ProcessId: Read<int>(AutomationElement.ProcessIdProperty),
            IsEnabled: Read<bool>(AutomationElement.IsEnabledProperty),
            IsOffscreen: Read<bool>(AutomationElement.IsOffscreenProperty),
            NativeWindowHandle: Read<int>(AutomationElement.NativeWindowHandleProperty),
            Bounds: new ScreenBounds(bounds.X, bounds.Y, bounds.Width, bounds.Height),
            ClickPoint: new ScreenPoint(bounds.X + bounds.Width / 2, bounds.Y + bounds.Height / 2),
            Scope: scope,
            ToggleState: toggleState?.ToString(),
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