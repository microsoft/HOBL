// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using Microsoft.Build.Framework;

public sealed class PartLogger : ILogger
{
    public LoggerVerbosity Verbosity { get; set; }
    public string Parameters { get; set; }
    sealed class Action
    {
        public long start;
        public string role, project;
        public readonly List<string> sources = new List<string>();
    }
    readonly Dictionary<string, Action> pending = new Dictionary<string, Action>();
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    StreamWriter writer;
    static string Key(BuildEventContext c)
    {
        return c.NodeId + ":" + c.ProjectContextId + ":" + c.TargetId + ":" + c.TaskId;
    }
    static long Micros(DateTime t) { return (t.ToUniversalTime().Ticks - 621355968000000000L) / 10; }
    static string Role(string task)
    {
        switch (task.ToUpperInvariant()) {
            case "CL": case "MULTITOOLTASK": case "MASM": case "ARMASM": case "ARMASM64": return "compile";
            case "LIB": return "archive";
            case "LINK": return "link";
            case "CUSTOMBUILD": case "EXEC": case "MIDL": case "RC": return "custom";
            default: return null;
        }
    }
    public void Initialize(IEventSource source)
    {
        ((IEventSource3)source).IncludeTaskInputs();
        writer = new StreamWriter(Parameters, false, new UTF8Encoding(false));
        source.TaskStarted += (sender, e) => {
            string role = Role(e.TaskName);
            if (role != null) pending.Add(Key(e.BuildEventContext),
                new Action { start = Micros(e.Timestamp), role = role, project = e.ProjectFile });
        };
        source.MessageRaised += (sender, e) => {
            var input = e as TaskParameterEventArgs;
            Action a;
            if (input == null || input.Kind != TaskParameterMessageKind.TaskInput ||
                    (input.ItemType != "Sources" && input.ParameterName != "Sources") ||
                    !pending.TryGetValue(Key(e.BuildEventContext), out a) || a.role != "compile") return;
            foreach (var item in input.Items) {
                var taskItem = item as ITaskItem;
                string path = taskItem == null ? item.ToString() : taskItem.ItemSpec;
                a.sources.Add(Path.GetFullPath(Path.Combine(Path.GetDirectoryName(a.project), path)));
            }
        };
        source.TaskFinished += (sender, e) => {
            string key = Key(e.BuildEventContext);
            Action a;
            if (!pending.TryGetValue(key, out a)) return;
            pending.Remove(key);
            if (e.Succeeded) writer.WriteLine(json.Serialize(new {
                role = a.role, target = Path.GetFileNameWithoutExtension(a.project), sources = a.sources,
                project = a.project, task = e.TaskName,
                start = a.start, end = Micros(e.Timestamp)
            }));
        };
    }
    public void Shutdown() { if (writer != null) writer.Dispose(); }
}
