using System.Globalization;
using System.Text.RegularExpressions;

namespace InputInject.UIAutomation;

// Deliberately a small XPath grammar, not an XML representation of the desktop.
internal sealed class LocatorXPath
{
    private const int MaximumExpressionLength = 4096;
    private const int MaximumPathSteps = 64;
    private const int MaximumPredicateNesting = 8;
    private const int MaximumTraversalDepth = 512;

    // Path is set for a relative-path test such as [Group/Text[@Name='x']], true when it selects any element.
    internal sealed record Test(string Attribute, string Value, bool Contains = false, LocatorXPath? Path = null);
    // A bracketed predicate: a one-based position, or an OR of AND groups ("and" binds tighter).
    internal sealed record Predicate(int Position, IReadOnlyList<IReadOnlyList<Test>> AnyOf);
    internal sealed record Step(bool Descendant, string Type, IReadOnlyList<Predicate> Predicates);
    // The steps of every "|" branch, concatenated in order.
    internal IReadOnlyList<Step> Steps { get; }
    private readonly bool[] branchStart;
    private readonly bool[] branchEnd;
    private LocatorXPath(IReadOnlyList<Step> steps, IReadOnlyList<int> branchStarts)
    {
        Steps = steps;
        branchStart = new bool[steps.Count];
        branchEnd = new bool[steps.Count];
        foreach (int start in branchStarts)
        {
            branchStart[start] = true;
            if (start > 0)
            {
                branchEnd[start - 1] = true;
            }
        }

        branchEnd[^1] = true;
    }

    // A comparison is an exact attribute comparison or contains(attribute, literal).
    // Positive numeric positions are parsed separately, not by this expression.
    private static readonly Regex Comparison = new(
        "^(?:@(?<attribute>Name|ClassName|AutomationId|IsPassword)\\s*=\\s*(?<quote>['\"])(?<value>.*?)\\k<quote>|contains\\(\\s*@(?<contains>Name|ClassName|AutomationId)\\s*,\\s*(?<quote2>['\"])(?<value2>.*?)\\k<quote2>\\s*\\))$",
        RegexOptions.CultureInvariant | RegexOptions.Singleline);

    internal static LocatorXPath Parse(string expression)
    {
        if (string.IsNullOrWhiteSpace(expression) || expression.Length > MaximumExpressionLength)
        {
            throw new NotSupportedException("XPath must be a non-empty path of at most 4096 characters.");
        }

        var steps = new List<Step>();
        var branchStarts = new List<int>();
        foreach (string branch in SplitOn(expression, "|"))
        {
            branchStarts.Add(steps.Count);
            steps.AddRange(ParsePath(branch.Trim(), 0));
            if (steps.Count > MaximumPathSteps)
            {
                throw Unsupported();
            }
        }

        return new LocatorXPath(steps, branchStarts);
    }

    // Every step, including those of relative paths inside predicates.
    internal IEnumerable<Step> AllSteps() => Steps.Concat(Steps
        .SelectMany(step => step.Predicates)
        .SelectMany(predicate => predicate.AnyOf.SelectMany(group => group))
        .Where(test => test.Path is not null)
        .SelectMany(test => test.Path!.AllSteps()));

    private static List<Step> ParsePath(string expression, int nesting)
    {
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
                int depth = 0;
                while (index < expression.Length)
                {
                    char current = expression[index];
                    // A closing bracket inside a quoted literal or nested predicate does not end the predicate.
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
                    else if (current == '[')
                    {
                        depth++;
                    }
                    else if (current == ']')
                    {
                        if (depth == 0)
                        {
                            break;
                        }

                        depth--;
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
                        .Select(group => (IReadOnlyList<Test>)SplitOn(group, "and")
                            .Select(test => ParseTest(test, nesting)).ToList())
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

        return steps;
    }

    private static Test ParseTest(string text, int nesting)
    {
        text = text.Trim();
        var match = Comparison.Match(text);
        if (!match.Success)
        {
            // A relative path: Group/Text[...] (children) or .//Text[...] (descendants).
            if (nesting >= MaximumPredicateNesting || text.Length == 0
                || !(char.IsAsciiLetter(text[0]) || text[0] is '*' or '.'))
            {
                throw Unsupported();
            }

            var path = ParsePath(text[0] == '.' ? text : "./" + text, nesting + 1);
            return new Test("", "", Path: new LocatorXPath(path, new[] { 0 }));
        }

        bool contains = match.Groups["contains"].Success;
        string attribute = match.Groups[contains ? "contains" : "attribute"].Value;
        string value = match.Groups[contains ? "value2" : "value"].Value;
        char delimiter = match.Groups[contains ? "quote2" : "quote"].Value[0];
        // IsPassword compares against the page source's "True"/"False" spelling.
        if (value.Contains(delimiter) || attribute == "IsPassword" && value is not ("True" or "False"))
        {
            throw Unsupported();
        }

        return new Test(attribute, value, contains);
    }

    // Splits on a whitespace-delimited keyword, or on "|", outside quoted literals, (...) and [...].
    private static List<string> SplitOn(string text, string keyword)
    {
        bool spaced = keyword != "|";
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
            else if (current is '(' or '[')
            {
                depth++;
            }
            else if (current is ')' or ']')
            {
                depth--;
            }
            else if (depth == 0 && !spaced && current == '|')
            {
                parts.Add(text[start..i]);
                start = i + 1;
            }
            else if (depth == 0 && spaced && char.IsWhiteSpace(current)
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

    private static NotSupportedException Unsupported() => new("Supported XPath: / or // paths joined by |, control type or *, exact Name/ClassName/AutomationId, @IsPassword='True'/'False', contains(), relative paths and and/or within a predicate, and positive one-based positions. Other XPath syntax is not supported.");

    // Track path-prefix matches while walking once in ControlView preorder. Position counters
    // belong to a parent and predicate, so //ListItem[1] is not (//ListItem)[1].
    // A union walks once, so its matches are deduplicated and in document order.
    internal IEnumerable<T> Select<T>(T searchScope, Func<T, IEnumerable<T>> children,
        Func<T, string, bool> typeMatches, Func<T, Test, bool> testMatches)
    {
        return Walk(searchScope, new bool[Steps.Count], new bool[Steps.Count], 0);

        bool TestMatches(T element, Test test) => test.Path is null
            ? testMatches(element, test)
            : test.Path.Select(element, children, typeMatches, testMatches).Any();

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
                    if (branchStart[stepIndex])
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
                            predicateMatches = predicate.AnyOf.Any(group => group.All(test => TestMatches(child, test)));
                        }

                        if (!predicateMatches)
                        {
                            matched = false;
                            break;
                        }
                    }
                    matches[stepIndex] = matched;
                }
                if (Enumerable.Range(0, Steps.Count).Any(i => branchEnd[i] && matches[i]))
                {
                    yield return child;
                }

                var ancestors = new bool[Steps.Count];
                for (int i = 0; i < Steps.Count; i++)
                {
                    ancestors[i] = ancestorMatches[i] || parentMatches[i];
                }

                bool descend = false;
                for (int i = 0; i < Steps.Count && !descend; i++)
                {
                    descend = branchStart[i]
                        ? Steps[i].Descendant
                        : matches[i - 1] || Steps[i].Descendant && ancestors[i - 1];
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