namespace InputInject.UIAutomation;

/// <summary>An explicit XML capture response. Failures never return partially generated XML.</summary>
public sealed record PageSourceResult(bool Success, string? ErrorCode, string? Message, string? Source)
{
    public static PageSourceResult Failure(string code, string message)
    {
        return new PageSourceResult(false, code, message, null);
    }

    public static PageSourceResult Found(string source)
    {
        return new PageSourceResult(true, null, null, source);
    }
}