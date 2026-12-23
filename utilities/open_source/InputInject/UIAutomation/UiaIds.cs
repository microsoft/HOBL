using System.Reflection;
using Interop.UIAutomationClient;

namespace InputInject.UIAutomation;

/// <summary>A native UIA3 property ID plus the name used in XML and error lists.</summary>
internal sealed record UiaProperty(int Id, string Name);

internal static class UiaProperties
{
    internal static readonly UiaProperty Name = new(UIA_PropertyIds.UIA_NamePropertyId, "Name");
    internal static readonly UiaProperty ControlType = new(UIA_PropertyIds.UIA_ControlTypePropertyId, "ControlType");
    internal static readonly UiaProperty AutomationId = new(UIA_PropertyIds.UIA_AutomationIdPropertyId, "AutomationId");
    internal static readonly UiaProperty ClassName = new(UIA_PropertyIds.UIA_ClassNamePropertyId, "ClassName");
    internal static readonly UiaProperty LocalizedControlType = new(UIA_PropertyIds.UIA_LocalizedControlTypePropertyId, "LocalizedControlType");
    internal static readonly UiaProperty FrameworkId = new(UIA_PropertyIds.UIA_FrameworkIdPropertyId, "FrameworkId");
    internal static readonly UiaProperty ProcessId = new(UIA_PropertyIds.UIA_ProcessIdPropertyId, "ProcessId");
    internal static readonly UiaProperty NativeWindowHandle = new(UIA_PropertyIds.UIA_NativeWindowHandlePropertyId, "NativeWindowHandle");
    internal static readonly UiaProperty IsEnabled = new(UIA_PropertyIds.UIA_IsEnabledPropertyId, "IsEnabled");
    internal static readonly UiaProperty IsOffscreen = new(UIA_PropertyIds.UIA_IsOffscreenPropertyId, "IsOffscreen");
    internal static readonly UiaProperty IsPassword = new(UIA_PropertyIds.UIA_IsPasswordPropertyId, "IsPassword");
    internal static readonly UiaProperty HasKeyboardFocus = new(UIA_PropertyIds.UIA_HasKeyboardFocusPropertyId, "HasKeyboardFocus");
    internal static readonly UiaProperty IsKeyboardFocusable = new(UIA_PropertyIds.UIA_IsKeyboardFocusablePropertyId, "IsKeyboardFocusable");
    internal static readonly UiaProperty BoundingRectangle = new(UIA_PropertyIds.UIA_BoundingRectanglePropertyId, "BoundingRectangle");
    internal static readonly UiaProperty AcceleratorKey = new(UIA_PropertyIds.UIA_AcceleratorKeyPropertyId, "AcceleratorKey");
    internal static readonly UiaProperty AccessKey = new(UIA_PropertyIds.UIA_AccessKeyPropertyId, "AccessKey");
    internal static readonly UiaProperty HelpText = new(UIA_PropertyIds.UIA_HelpTextPropertyId, "HelpText");
    internal static readonly UiaProperty ItemStatus = new(UIA_PropertyIds.UIA_ItemStatusPropertyId, "ItemStatus");
    internal static readonly UiaProperty ItemType = new(UIA_PropertyIds.UIA_ItemTypePropertyId, "ItemType");
    internal static readonly UiaProperty ToggleState = new(UIA_PropertyIds.UIA_ToggleToggleStatePropertyId, "ToggleState");
    internal static readonly UiaProperty IsSelected = new(UIA_PropertyIds.UIA_SelectionItemIsSelectedPropertyId, "IsSelected");

    // Marks a property the provider does not support, distinct from null or a default value.
    internal static readonly object NotSupported = new();
}

internal static class UiaControlTypes
{
    // "Button" -> 50000, built from every UIA_*ControlTypeId constant.
    internal static readonly IReadOnlyDictionary<string, int> ByName = typeof(UIA_ControlTypeIds)
        .GetFields(BindingFlags.Public | BindingFlags.Static)
        .Where(field => field.IsLiteral)
        .ToDictionary(field => field.Name["UIA_".Length..^"ControlTypeId".Length],
            field => (int)field.GetRawConstantValue()!, StringComparer.Ordinal);

    private static readonly IReadOnlyDictionary<int, string> ById = ByName.ToDictionary(pair => pair.Value, pair => pair.Key);

    // Keeps the "ControlType.Button" format the managed ControlType.ProgrammaticName produced.
    internal static string? ProgrammaticName(int id)
    {
        return ById.TryGetValue(id, out string? name) ? "ControlType." + name : null;
    }
}
