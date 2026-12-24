namespace InputInject.UIAutomation;

/// <summary>Physical screen pixels, including negative coordinates on secondary displays.</summary>
public sealed record ScreenBounds(double X, double Y, double Width, double Height);
public sealed record ScreenPoint(double X, double Y);

/// <summary>
/// Lookup-time metadata plus an opaque token for later live searches.
/// The metadata does not refresh automatically. ClickPoint is a bounding-box center,
/// not a guarantee that the point is visible, unobstructed or clickable.
/// </summary>
public sealed record GenericElementSnapshot(
    string ElementId,
    string Name,
    string ControlType,
    string AutomationId,
    string ClassName,
    int ProcessId,
    bool IsEnabled,
    bool IsOffscreen,
    int NativeWindowHandle,
    ScreenBounds Bounds,
    ScreenPoint ClickPoint,
    string Scope,
    string? ToggleState,
    bool? IsSelected)
{
    public string CoordinateSpace => "physicalScreenPixels";
    public string ClickPointSource => "boundingRectangleCenter";
}

/// <summary>A lookup response. A plural search with no matches is a successful empty list.</summary>
public sealed record GenericLookupResult(
    bool Success, string? ErrorCode, string? Message, IReadOnlyList<GenericElementSnapshot> Elements)
{
    public static GenericLookupResult Failure(string code, string message)
    {
        return new GenericLookupResult(false, code, message, Array.Empty<GenericElementSnapshot>());
    }

    public static GenericLookupResult Found(IReadOnlyList<GenericElementSnapshot> elements)
    {
        return new GenericLookupResult(true, null, null, elements);
    }
}

/// <summary>A UIA action response with no payload.</summary>
public sealed record UiaActionResult(bool Success, string? ErrorCode, string? Message)
{
    public static UiaActionResult Failure(string code, string message)
    {
        return new UiaActionResult(false, code, message);
    }

    public static UiaActionResult Done()
    {
        return new UiaActionResult(true, null, null);
    }
}