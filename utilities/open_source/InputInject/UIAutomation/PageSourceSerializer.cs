using System.Globalization;
using System.Text;
using System.Xml;
using UiaElement = Interop.UIAutomationClient.IUIAutomationElement;

namespace InputInject.UIAutomation;

/// <summary>
/// On-demand ControlView XML, not the WinAppDriver schema. Control-type tags contain standard
/// UIA metadata and physical-screen-pixel x/y/width/height attributes; no Value or Text patterns
/// are read. The caller owns MTA dispatch. This is a live traversal,
/// not an atomic snapshot: unavailable properties are marked explicitly, while node loss or
/// traversal failures abort the entire operation.
/// </summary>
internal static class PageSourceSerializer
{
    private static readonly UiaProperty[] Properties =
    {
        UiaProperties.ControlType, UiaProperties.Name,
        UiaProperties.AutomationId, UiaProperties.ClassName,
        UiaProperties.LocalizedControlType, UiaProperties.FrameworkId,
        UiaProperties.ProcessId, UiaProperties.NativeWindowHandle,
        UiaProperties.IsEnabled, UiaProperties.IsOffscreen,
        UiaProperties.IsPassword, UiaProperties.HasKeyboardFocus,
        UiaProperties.IsKeyboardFocusable, UiaProperties.BoundingRectangle,
        UiaProperties.AcceleratorKey, UiaProperties.AccessKey,
        UiaProperties.HelpText, UiaProperties.ItemStatus,
        UiaProperties.ItemType
    };

    internal static string Serialize(IReadOnlyList<UiaElement> roots, NativeUiaClient client)
    {
        ArgumentNullException.ThrowIfNull(roots);
        return Serialize(roots, element =>
        {
            var cached = client.CreateCachedElement(element, Properties);
            return ReadMetadata(property => client.ReadCachedProperty(cached, property));
        }, client.EnumerateControlViewChildren);
    }

    internal static PageSourceNode ReadMetadata(Func<UiaProperty, object?> readProperty)
    {
        var unavailable = new List<string>();
        var errors = new List<string>();
        T? Read<T>(UiaProperty property)
        {
            string name = property.Name;

            object? value;
            try
            {
                value = readProperty(property);
            }
            catch (InvalidOperationException exception)
            {
                unavailable.Add(name);
                errors.Add($"{name}=0x{exception.HResult:X8}");
                return default;
            }
            catch (System.Runtime.InteropServices.COMException exception) when (
                exception.HResult != NativeUiaClient.ElementNotAvailableHResult)
            {
                unavailable.Add(name);
                errors.Add($"{name}=0x{exception.HResult:X8}");
                return default;
            }
            if (value is T typed)
            {
                return typed;
            }

            if (value is null || ReferenceEquals(value, UiaProperties.NotSupported))
            {
                unavailable.Add(name);
                return default;
            }
            throw new InvalidOperationException($"Unexpected cached UIA property type for {name}.");
        }

        var bounds = Read<ScreenBounds>(UiaProperties.BoundingRectangle);
        return new PageSourceNode(
            ControlType: Read<string>(UiaProperties.ControlType),
            Name: Read<string>(UiaProperties.Name) ?? "",
            AutomationId: Read<string>(UiaProperties.AutomationId) ?? "",
            ClassName: Read<string>(UiaProperties.ClassName) ?? "",
            LocalizedControlType: Read<string>(UiaProperties.LocalizedControlType) ?? "",
            FrameworkId: Read<string>(UiaProperties.FrameworkId) ?? "",
            ProcessId: Read<int>(UiaProperties.ProcessId),
            NativeWindowHandle: Read<int>(UiaProperties.NativeWindowHandle),
            IsEnabled: Read<bool>(UiaProperties.IsEnabled),
            IsOffscreen: Read<bool>(UiaProperties.IsOffscreen),
            IsPassword: Read<bool>(UiaProperties.IsPassword),
            HasKeyboardFocus: Read<bool>(UiaProperties.HasKeyboardFocus),
            IsKeyboardFocusable: Read<bool>(UiaProperties.IsKeyboardFocusable),
            // Unavailable bounds stay 0, as the old default(Rect) did.
            X: bounds?.X ?? 0,
            Y: bounds?.Y ?? 0,
            Width: bounds?.Width ?? 0,
            Height: bounds?.Height ?? 0,
            AcceleratorKey: Read<string>(UiaProperties.AcceleratorKey) ?? "",
            AccessKey: Read<string>(UiaProperties.AccessKey) ?? "",
            HelpText: Read<string>(UiaProperties.HelpText) ?? "",
            ItemStatus: Read<string>(UiaProperties.ItemStatus) ?? "",
            ItemType: Read<string>(UiaProperties.ItemType) ?? "",
            UnavailableProperties: unavailable,
            PropertyErrors: errors);
    }

    /// <summary>Shared traversal/writer seam; does not depend on a live UIA provider.</summary>
    internal static string Serialize<T>(IReadOnlyList<T> roots, Func<T, PageSourceNode> readMetadata,
        Func<T, IEnumerable<T>> children)
    {
        ArgumentNullException.ThrowIfNull(roots);
        ArgumentNullException.ThrowIfNull(readMetadata);
        ArgumentNullException.ThrowIfNull(children);
        var output = new StringBuilder();
        using var writer = XmlWriter.Create(output, new XmlWriterSettings
        {
            OmitXmlDeclaration = true,
            CheckCharacters = true,
            ConformanceLevel = ConformanceLevel.Document,
            NewLineHandling = NewLineHandling.Entitize
        });
        writer.WriteStartDocument();
        bool needsWrapper = roots.Count != 1;
        if (needsWrapper)
        {
            writer.WriteStartElement("UIAutomation");
            writer.WriteAttributeString("TreeView", "ControlView");
        }

        var stack = new Stack<(IEnumerator<T> Items, bool CloseElement)>();
        stack.Push((roots.GetEnumerator(), false));
        try
        {
            while (stack.Count != 0)
            {
                var frame = stack.Peek();
                if (!frame.Items.MoveNext())
                {
                    stack.Pop();
                    frame.Items.Dispose();
                    if (frame.CloseElement)
                    {
                        writer.WriteEndElement();
                    }

                    continue;
                }

                T node = frame.Items.Current;
                WriteNode(writer, readMetadata(node));
                stack.Push((children(node).GetEnumerator(), true));
            }
        }
        finally
        {
            while (stack.Count != 0)
            {
                stack.Pop().Items.Dispose();
            }
        }

        if (needsWrapper)
        {
            writer.WriteEndElement();
        }

        writer.WriteEndDocument();
        writer.Flush();
        return output.ToString();
    }

    private static void WriteNode(XmlWriter writer, PageSourceNode node)
    {
        const string prefix = "ControlType.";
        string tag;
        if (string.IsNullOrEmpty(node.ControlType))
        {
            tag = "Element";
        }
        else
        {
            tag = node.ControlType.StartsWith(prefix, StringComparison.Ordinal)
                ? node.ControlType[prefix.Length..]
                : node.ControlType;
        }

        // Reject malformed names rather than silently changing the provider's control type.
        XmlConvert.VerifyNCName(tag);
        writer.WriteStartElement(tag);
        var unavailable = node.UnavailableProperties?.Count > 0
            ? new HashSet<string>(node.UnavailableProperties, StringComparer.Ordinal) : null;
        void Attribute(string name, string value, string? property = null)
        {
            if (unavailable?.Contains(property ?? name) != true)
            {
                writer.WriteAttributeString(name, value);
            }
        }

        if (unavailable is not null)
        {
            writer.WriteAttributeString("UnavailableProperties", string.Join(" ", unavailable));
        }

        if (node.PropertyErrors?.Count > 0)
        {
            writer.WriteAttributeString("PropertyErrors", string.Join(" ", node.PropertyErrors));
        }

        Attribute("Name", node.Name);
        Attribute("AutomationId", node.AutomationId);
        Attribute("ClassName", node.ClassName);
        writer.WriteAttributeString("ControlType", string.IsNullOrEmpty(node.ControlType) ? "" : tag);
        if (string.IsNullOrEmpty(node.ControlType))
        {
            writer.WriteAttributeString("ControlTypeUnavailable", "true");
        }
        Attribute("LocalizedControlType", node.LocalizedControlType);
        Attribute("FrameworkId", node.FrameworkId);
        Attribute("ProcessId", node.ProcessId.ToString(CultureInfo.InvariantCulture));
        Attribute("NativeWindowHandle", node.NativeWindowHandle.ToString(CultureInfo.InvariantCulture));
        Attribute("IsEnabled", XmlConvert.ToString(node.IsEnabled));
        Attribute("IsOffscreen", XmlConvert.ToString(node.IsOffscreen));
        Attribute("IsPassword", XmlConvert.ToString(node.IsPassword));
        Attribute("HasKeyboardFocus", XmlConvert.ToString(node.HasKeyboardFocus));
        Attribute("IsKeyboardFocusable", XmlConvert.ToString(node.IsKeyboardFocusable));
        Attribute("x", XmlConvert.ToString(node.X), "BoundingRectangle");
        Attribute("y", XmlConvert.ToString(node.Y), "BoundingRectangle");
        Attribute("width", XmlConvert.ToString(node.Width), "BoundingRectangle");
        Attribute("height", XmlConvert.ToString(node.Height), "BoundingRectangle");
        Attribute("AcceleratorKey", node.AcceleratorKey);
        Attribute("AccessKey", node.AccessKey);
        Attribute("HelpText", node.HelpText);
        Attribute("ItemStatus", node.ItemStatus);
        Attribute("ItemType", node.ItemType);
    }
}

internal sealed record PageSourceNode(
    string? ControlType, string Name = "", string AutomationId = "", string ClassName = "",
    string LocalizedControlType = "", string FrameworkId = "", int ProcessId = 0,
    int NativeWindowHandle = 0, bool IsEnabled = false, bool IsOffscreen = false,
    bool IsPassword = false, bool HasKeyboardFocus = false, bool IsKeyboardFocusable = false,
    double X = 0, double Y = 0, double Width = 0, double Height = 0,
    string AcceleratorKey = "", string AccessKey = "", string HelpText = "",
    string ItemStatus = "", string ItemType = "", IReadOnlyList<string>? UnavailableProperties = null,
    IReadOnlyList<string>? PropertyErrors = null);