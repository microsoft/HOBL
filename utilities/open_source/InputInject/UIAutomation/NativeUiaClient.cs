using System.Windows.Automation;
using Interop.UIAutomationClient;
using UiaElement = Interop.UIAutomationClient.IUIAutomationElement;
using NativeTreeScope = Interop.UIAutomationClient.TreeScope;
using NativeElementMode = Interop.UIAutomationClient.AutomationElementMode;
using NativeConditionFlags = Interop.UIAutomationClient.PropertyConditionFlags;

namespace InputInject.UIAutomation;

/// <summary>
/// Calls the Windows UI Automation COM API (commonly called UIA3).
/// Create and use this client only on ElementFinder's dedicated MTA worker.
/// Managed property/control-type descriptors are metadata for our existing schema;
/// this class never uses managed AutomationElement objects to query the desktop.
/// </summary>
internal sealed class NativeUiaClient
{
    internal const int ElementNotAvailableHResult = unchecked((int)0x80040201);
    internal const int InvalidArgumentHResult = unchecked((int)0x80070057);

    private readonly IUIAutomation automation;
    private readonly object notSupportedValue;

    internal NativeUiaClient()
    {
        // Interop.UIAutomationClient supplies the COM definitions. Windows supplies
        // the actual implementation; this is not another server or managed UIA wrapper.
        automation = new CUIAutomation();
        notSupportedValue = automation.ReservedNotSupportedValue;
    }

    internal UiaElement GetRootElement()
    {
        return automation.GetRootElement();
    }

    internal UiaElement GetElementFromHandle(IntPtr windowHandle)
    {
        return automation.ElementFromHandle(windowHandle);
    }

    internal IUIAutomationCondition CreatePropertyCondition(AutomationProperty property, object value)
    {
        // COM expects the numeric control-type ID, not the managed descriptor.
        object nativeValue = value is ControlType controlType ? controlType.Id : value;
        return automation.CreatePropertyCondition(property.Id, nativeValue);
    }

    internal IUIAutomationCondition CreateSubstringCondition(AutomationProperty property, string value)
    {
        // XPath contains() with an empty literal matches every element.
        if (value.Length == 0)
        {
            return automation.CreateTrueCondition();
        }

        return automation.CreatePropertyConditionEx(
            property.Id, value, NativeConditionFlags.PropertyConditionFlags_MatchSubstring);
    }

    internal IUIAutomationCondition CombineAnyConditions(IReadOnlyList<IUIAutomationCondition> conditions)
    {
        return conditions.Count == 1 ? conditions[0] : automation.CreateOrConditionFromArray(conditions.ToArray());
    }

    internal IUIAutomationCondition CombineConditions(IReadOnlyList<IUIAutomationCondition> conditions)
    {
        if (conditions.Count == 0)
        {
            return automation.CreateTrueCondition();
        }

        if (conditions.Count == 1)
        {
            return conditions[0];
        }

        return automation.CreateAndConditionFromArray(conditions.ToArray());
    }

    internal IEnumerable<UiaElement> FindDescendants(
        UiaElement root, IUIAutomationCondition condition, bool multiple, IUIAutomationCacheRequest cache)
    {
        // Keep the original ControlView contract. Do not silently broaden to RawView.
        var controlViewCondition = automation.CreateAndCondition(automation.ControlViewCondition, condition);
        if (!multiple)
        {
            var found = root.FindFirstBuildCache(NativeTreeScope.TreeScope_Descendants, controlViewCondition, cache);
            if (found is not null)
            {
                yield return found;
            }

            yield break;
        }

        var matches = root.FindAllBuildCache(NativeTreeScope.TreeScope_Descendants, controlViewCondition, cache);
        for (int index = 0; index < matches.Length; index++)
        {
            yield return matches.GetElement(index);
        }
    }

    internal IEnumerable<UiaElement> EnumerateControlViewChildren(UiaElement parent)
    {
        var walker = automation.ControlViewWalker;
        var child = walker.GetFirstChildElement(parent);
        while (child is not null)
        {
            yield return child;
            child = walker.GetNextSiblingElement(child);
        }
    }

    internal object? ReadCurrentProperty(UiaElement element, AutomationProperty property)
    {
        object? value = element.GetCurrentPropertyValueEx(property.Id, ignoreDefaultValue: 1);
        return Normalize(property, value);
    }

    internal object? ReadCachedProperty(
        UiaElement element, AutomationProperty property, bool ignoreDefaultValue = true)
    {
        // XML needs "unsupported" markers; lookup snapshots retain UIA's defaults.
        // COM represents this BOOL parameter as an integer in the interop definition.
        int ignoreDefaults = ignoreDefaultValue ? 1 : 0;
        object? value = element.GetCachedPropertyValueEx(property.Id, ignoreDefaults);
        return Normalize(property, value);
    }

    internal UiaElement CreateCachedElement(UiaElement element, IEnumerable<AutomationProperty> properties)
    {
        var request = automation.CreateCacheRequest();
        request.TreeScope = NativeTreeScope.TreeScope_Element;
        request.TreeFilter = automation.CreateTrueCondition();

        // Mode None: a property-only snapshot for page source, not a live navigation root.
        request.AutomationElementMode = NativeElementMode.AutomationElementMode_None;
        foreach (var property in properties)
        {
            request.AddProperty(property.Id);
        }

        return element.BuildUpdatedCache(request);
    }

    internal IUIAutomationCacheRequest CreateSnapshotCacheRequest(IEnumerable<AutomationProperty> properties)
    {
        var request = automation.CreateCacheRequest();
        request.TreeScope = NativeTreeScope.TreeScope_Element;
        request.TreeFilter = automation.CreateTrueCondition();

        // Full mode: the returned element is both the property snapshot and a live token root.
        request.AutomationElementMode = NativeElementMode.AutomationElementMode_Full;
        foreach (var property in properties)
        {
            request.AddProperty(property.Id);
        }

        return request;
    }

    internal UiaElement BuildCache(UiaElement element, IUIAutomationCacheRequest request)
    {
        return element.BuildUpdatedCache(request);
    }

    internal bool TryCloseWindow(UiaElement element)
    {
        if (element.GetCurrentPattern(WindowPattern.Pattern.Id) is not IUIAutomationWindowPattern pattern)
        {
            return false;
        }

        pattern.Close();
        return true;
    }

    private object? Normalize(AutomationProperty property, object? value)
    {
        bool unsupported = value is not null && value.Equals(notSupportedValue);
        return NormalizePropertyValue(property, value, unsupported);
    }

    // Native COM returns IDs and SAFEARRAYs where the managed serializer expects
    // ControlType and Rect. Unsupported values must not turn into fabricated defaults.
    internal static object? NormalizePropertyValue(AutomationProperty property, object? value, bool unsupported)
    {
        if (unsupported)
        {
            return AutomationElement.NotSupported;
        }

        if (property == AutomationElement.ControlTypeProperty && value is int typeId)
        {
            return ControlType.LookupById(typeId);
        }

        if (property == TogglePattern.ToggleStateProperty && value is int toggleState)
        {
            return (System.Windows.Automation.ToggleState)toggleState;
        }

        if (property == AutomationElement.BoundingRectangleProperty && value is double[] bounds)
        {
            if (bounds.Length != 4)
            {
                throw new InvalidOperationException("Invalid UIA bounding rectangle.");
            }

            // UIA returns x, y, width, height in physical screen pixels. No DPI scaling.
            return new System.Windows.Rect(bounds[0], bounds[1], bounds[2], bounds[3]);
        }

        return value;
    }
}