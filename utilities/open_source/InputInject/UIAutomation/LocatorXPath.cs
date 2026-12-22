using System.Globalization;
using System.Text.RegularExpressions;

namespace InputInject.UIAutomation;

// Deliberately a small XPath grammar, not an XML representation of the desktop.
internal sealed class LocatorXPath
{
    private const int MaximumExpressionLength = 4096;
    private const int MaximumPathSteps = 64;
    private const int MaximumTraversalDepth = 512;

    internal sealed record Test(string Attribute, string Value, bool Contains = false);
    // A bracketed predicate: a one-based position, or an OR of AND groups ("and" binds tighter).
    internal sealed record Predicate(int Position, IReadOnlyList<IReadOnlyList<Test>> AnyOf);
    internal sealed record Step(bool Descendant, string Type, IReadOnlyList<Predicate> Predicates);
    internal IReadOnlyList<Step> Steps { get; }
    private LocatorXPath(IReadOnlyList<Step> steps)
    {
        Steps = steps;
    }

    // A comparison is an exact attribute comparison or contains(attribute, literal).
    // Positive numeric positions are parsed separately, not by this expression.
    private static readonly Regex Comparison = new(
        "^(?:@(?<attribute>Name|ClassName|AutomationId)\\s*=\\s*(?<quote>['\"])(?<value>.*?)\\k<quote>|contains\\(\\s*@(?<contains>Name|ClassName|AutomationId)\\s*,\\s*(?<quote2>['\"])(?<value2>.*?)\\k<quote2>\\s*\\))$",
        RegexOptions.CultureInvariant | RegexOptions.Singleline);

    internal static LocatorXPath Parse(string expression)
    {
        if (string.IsNullOrWhiteSpace(expression) || expression.Length > MaximumExpressionLength)
        {
            throw new NotSupportedException("XPath must be a non-empty path of at most 4096 characters.");
        }

        int index = expression.StartsWith('.') ? 1 : 0;
        var steps = new List<Step>();
        while (index < expression.Length)
        {
            if (expression[index++] != '/')
            {
                throw Unsupported();
            }

            bool descendant = index < expression.Length && expression[index] == '/';
            if (descendant)
            {
                index++;
            }

            int start = index;
            while (index < expression.Length && (char.IsAsciiLetterOrDigit(expression[index]) || expression[index] == '_'))
            {
                index++;
            }

            if (index == start && index < expression.Length && expression[index] == '*')
            {
                index++;
            }

            if (index == start)
            {
                throw Unsupported();
            }

            string type = expression[start..index];
            var predicates = new List<Predicate>();
            while (index < expression.Length && expression[index] == '[')
            {
                start = ++index;
                char quote = '\0';
                while (index < expression.Length)
                {
                    char current = expression[index];
                    // A closing bracket inside a quoted literal does not end the predicate.
                    if (quote != '\0')
                    {
                        if (current == quote)
                        {
                            quote = '\0';
                        }
                    }
                    else if (current is '\'' or '"')
                    {
                        quote = current;
                    }
                    else if (current == ']')
                    {
                        break;
                    }

                    index++;
                }

                if (index == expression.Length || quote != '\0')
                {
                    throw Unsupported();
                }

                string predicate = expression[start..index++].Trim();
                if (int.TryParse(predicate, NumberStyles.None, CultureInfo.InvariantCulture, out int position) && position > 0)
                {
                    predicates.Add(new Predicate(position, Array.Empty<IReadOnlyList<Test>>()));
                }
                else
                {
                    var anyOf = SplitOn(predicate, "or")
                        .Select(group => (IReadOnlyList<Test>)SplitOn(group, "and").Select(ParseComparison).ToList())
                        .ToList();
                    predicates.Add(new Predicate(0, anyOf));
                }
            }
            steps.Add(new Step(descendant, type, predicates));
            if (steps.Count > MaximumPathSteps)
            {
                throw Unsupported();
            }
        }

        if (steps.Count == 0)
        {
            throw Unsupported();
        }

        return new LocatorXPath(steps);
    }

    private static Test ParseComparison(string text)
    {
        var match = Comparison.Match(text.Trim());
        if (!match.Success)
        {
            throw Unsupported();
        }

        bool contains = match.Groups["contains"].Success;
        string value = match.Groups[contains ? "value2" : "value"].Value;
        char delimiter = match.Groups[contains ? "quote2" : "quote"].Value[0];
        if (value.Contains(delimiter))
        {
            throw Unsupported();
        }

        return new Test(match.Groups[contains ? "contains" : "attribute"].Value, value, contains);
    }

    // Splits on a whitespace-delimited keyword outside quoted literals and contains(...).
    private static List<string> SplitOn(string text, string keyword)
    {
        var parts = new List<string>();
        char quote = '\0';
        int depth = 0;
        int start = 0;
        for (int i = 0; i < text.Length; i++)
        {
            char current = text[i];
            if (quote != '\0')
            {
                if (current == quote)
                {
                    quote = '\0';
                }
            }
            else if (current is '\'' or '"')
            {
                quote = current;
            }
            else if (current == '(')
            {
                depth++;
            }
            else if (current == ')')
            {
                depth--;
            }
            else if (depth == 0 && char.IsWhiteSpace(current)
                && i + keyword.Length + 1 < text.Length
                && string.CompareOrdinal(text, i + 1, keyword, 0, keyword.Length) == 0
                && char.IsWhiteSpace(text[i + keyword.Length + 1]))
            {
                parts.Add(text[start..i]);
                start = i + keyword.Length + 1;
                i = start - 1;
            }
        }

        parts.Add(text[start..]);
        return parts;
    }

    private static NotSupportedException Unsupported() => new("Supported XPath: / or // paths, control type or *, exact Name/ClassName/AutomationId, contains(), and/or within a predicate, and positive one-based positions. Other XPath syntax is not supported.");

    // Track path-prefix matches while walking once in ControlView preorder. Position counters
    // belong to a parent and predicate, so //ListItem[1] is not (//ListItem)[1].
    internal IEnumerable<T> Select<T>(T searchScope, Func<T, IEnumerable<T>> children,
        Func<T, string, bool> typeMatches, Func<T, Test, bool> testMatches)
    {
        return Walk(searchScope, new bool[Steps.Count], new bool[Steps.Count], 0);

        IEnumerable<T> Walk(T parent, bool[] parentMatches, bool[] ancestorMatches, int depth)
        {
            if (depth > MaximumTraversalDepth)
            {
                throw new InvalidOperationException("The UIA tree exceeds the supported traversal depth.");
            }

            var positions = Steps.Select(step => new int[step.Predicates.Count]).ToArray();
            foreach (T child in children(parent))
            {
                var matches = new bool[Steps.Count];
                for (int stepIndex = 0; stepIndex < Steps.Count; stepIndex++)
                {
                    Step step = Steps[stepIndex];
                    bool eligible;
                    if (stepIndex == 0)
                    {
                        // / starts at the context's children; // may start at any depth.
                        eligible = step.Descendant || depth == 0;
                    }
                    else if (step.Descendant)
                    {
                        eligible = ancestorMatches[stepIndex - 1] || parentMatches[stepIndex - 1];
                    }
                    else
                    {
                        eligible = parentMatches[stepIndex - 1];
                    }

                    if (!eligible || !typeMatches(child, step.Type))
                    {
                        continue;
                    }

                    bool matched = true;
                    for (int predicateIndex = 0; predicateIndex < step.Predicates.Count; predicateIndex++)
                    {
                        Predicate predicate = step.Predicates[predicateIndex];
                        bool predicateMatches;
                        if (predicate.Position > 0)
                        {
                            positions[stepIndex][predicateIndex]++;
                            predicateMatches = positions[stepIndex][predicateIndex] == predicate.Position;
                        }
                        else
                        {
                            predicateMatches = predicate.AnyOf.Any(group => group.All(test => testMatches(child, test)));
                        }

                        if (!predicateMatches)
                        {
                            matched = false;
                            break;
                        }
                    }
                    matches[stepIndex] = matched;
                }
                if (matches[^1])
                {
                    yield return child;
                }

                var ancestors = new bool[Steps.Count];
                for (int i = 0; i < Steps.Count; i++)
                {
                    ancestors[i] = ancestorMatches[i] || parentMatches[i];
                }

                bool descend = Steps[0].Descendant;
                for (int i = 1; i < Steps.Count && !descend; i++)
                {
                    descend = matches[i - 1] || Steps[i].Descendant && ancestors[i - 1];
                }

                if (descend)
                {
                    foreach (T descendant in Walk(child, matches, ancestors, depth + 1))
                    {
                        yield return descendant;
                    }
                }
            }
        }
    }
}