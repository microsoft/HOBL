// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.
using System;
using System.ComponentModel;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Web.Script.Serialization;

// One private accounting job per invocation; never sample all processes named cl.
internal static class PartCpu
{
    [StructLayout(LayoutKind.Sequential)]
    struct Startup {
        public int size;
        public IntPtr reserved, desktop, title;
        public uint x, y, width, height, columns, rows, fill, flags;
        public ushort show, reservedSize;
        public IntPtr reservedBytes, stdin, stdout, stderr;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct ProcessInfo { public IntPtr process, thread; public uint pid, tid; }
    [StructLayout(LayoutKind.Sequential)]
    struct Accounting {
        public long user, kernel, periodUser, periodKernel;
        public uint faults, total, active, terminated;
    }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool CreateProcess(string app, StringBuilder cmd, IntPtr pa, IntPtr ta,
        bool inherit, uint flags, IntPtr env, string cwd, ref Startup startup, out ProcessInfo pi);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr proc);
    [DllImport("kernel32.dll", SetLastError=true)] static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32.dll", SetLastError=true)] static extern uint WaitForSingleObject(IntPtr h, uint timeout);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool GetExitCodeProcess(IntPtr h, out uint code);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool QueryInformationJobObject(IntPtr job,
        int infoClass, out Accounting data, int bytes, IntPtr written);
    [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int id);
    [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr h, uint result);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);

    static long Now() { return (DateTime.UtcNow.Ticks - 621355968000000000L) / 10; }
    static int Run() {
        string compiler = Environment.GetEnvironmentVariable("HOBL_PART_CPU_DRIVER");
        if (String.IsNullOrEmpty(compiler) || !Path.IsPathRooted(compiler) || !File.Exists(compiler))
            throw new InvalidDataException("Missing absolute compiler command for CPU accounting: " + compiler);
        string receipt = Environment.GetEnvironmentVariable("HOBL_PART_CPU_RECEIPT");
        string project = null;
        if (String.IsNullOrEmpty(receipt)) {
            string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            project = File.ReadAllText(Path.Combine(dir, "project.txt")).Trim();
            receipt = Path.Combine(Environment.GetEnvironmentVariable("HOBL_OPENCV_PART_EVENTS"),
                                   Guid.NewGuid().ToString("N") + ".cpu");
        }
        // Replace only argv[0]. Preserve quotes, backslashes and @response files
        // exactly as supplied by the native build tool.
        string original = Environment.CommandLine.TrimStart();
        int offset = original[0] == '"' ? original.IndexOf('"', 1) + 1 : original.IndexOfAny(new char[]{' ', '\t'});
        if (offset == 0) throw new InvalidDataException("Unterminated launcher path");
        string tail = offset < 0 ? "" : original.Substring(offset);
        var cmd = new StringBuilder("\"" + compiler + "\"" + tail);
        var startup = new Startup { size = Marshal.SizeOf(typeof(Startup)), flags = 0x100,
            stdin = GetStdHandle(-10), stdout = GetStdHandle(-11), stderr = GetStdHandle(-12) };
        var job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) throw new Win32Exception();
        var pi = new ProcessInfo();
        bool started = false;
        try {
            long start = Now();
            if (!CreateProcess(compiler, cmd, IntPtr.Zero, IntPtr.Zero, true, 4 /* CREATE_SUSPENDED */,
                               IntPtr.Zero, null, ref startup, out pi)) throw new Win32Exception();
            if (!AssignProcessToJobObject(job, pi.process) || ResumeThread(pi.thread) == UInt32.MaxValue)
                throw new Win32Exception();
            started = true;
            if (WaitForSingleObject(pi.process, UInt32.MaxValue) != 0) throw new Win32Exception();
            long end = Now();
            uint exit;
            if (!GetExitCodeProcess(pi.process, out exit)) throw new Win32Exception();
            if (exit != 0) return unchecked((int)exit);
            Accounting data;
            if (!QueryInformationJobObject(job, 1 /* BasicAccountingInformation */, out data,
                                           Marshal.SizeOf(typeof(Accounting)), IntPtr.Zero)) throw new Win32Exception();
            object cpu = data.active == 0 ? (object)new { user_us = data.user / 10, kernel_us = data.kernel / 10 } : null;
            var record = new { project, start, end, cpu, cpu_status = cpu == null ? "live descendants" : "measured" };
            File.WriteAllText(receipt, new JavaScriptSerializer().Serialize(record), new UTF8Encoding(false));
            return 0;
        } finally {
            if (!started && pi.process != IntPtr.Zero) TerminateProcess(pi.process, 1);
            if (pi.thread != IntPtr.Zero) CloseHandle(pi.thread);
            if (pi.process != IntPtr.Zero) CloseHandle(pi.process);
            CloseHandle(job);
        }
    }
    public static int Main() {
        try { return Run(); }
        catch (Win32Exception e) { Console.Error.WriteLine("Compiler CPU accounting: " + e.Message); return 1; }
        catch (IOException e) { Console.Error.WriteLine("Compiler CPU receipt: " + e.Message); return 1; }
    }
}
