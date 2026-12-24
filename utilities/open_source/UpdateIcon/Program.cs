
using System;
using System.Runtime.InteropServices;

namespace ConsoleApp1
{
    class Program
    {
        static int Main(string[] args)
        {
            if (args.Length < 2)
            {
                Console.WriteLine("Changes the folder icon of the specified path to indicate a pass or fail.");
                Console.WriteLine("Usage:  UpdateIcon <path_to_run_folder> pass|fail");
                return(1);
            }

            LPSHFOLDERCUSTOMSETTINGS FolderSettings = new LPSHFOLDERCUSTOMSETTINGS();
            FolderSettings.dwMask = 0x10;
            FolderSettings.pszIconFile = @"C:\WINDOWS\System32\SHELL32.dll";
            if (args[1] == "pass")
            {
                FolderSettings.iIconIndex = 296;
            }
            else
            {
                FolderSettings.iIconIndex = 131;
            }

            //UInt32 FCS_READ = 0x00000001;
            UInt32 FCS_FORCEWRITE = 0x00000002;
            //UInt32 FCS_WRITE = FCS_READ | FCS_FORCEWRITE;
            UInt32 FCS_WRITE = FCS_FORCEWRITE;

            //string pszPath = @"C:\data\results\Zeus_1\Facebook\timer_015";
            string pszPath = System.IO.Path.GetFullPath(args[0]);
            UInt32 HRESULT = SHGetSetFolderCustomSettings(ref FolderSettings, pszPath, FCS_WRITE);
            Console.WriteLine(HRESULT.ToString("x"));
            //Console.ReadLine();
            return ((int)HRESULT);

        }

        [DllImport("Shell32.dll", CharSet = CharSet.Auto)]
        static extern UInt32 SHGetSetFolderCustomSettings(ref LPSHFOLDERCUSTOMSETTINGS pfcs, string pszPath, UInt32 dwReadWrite);

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
        struct LPSHFOLDERCUSTOMSETTINGS
        {
            public UInt32 dwSize;
            public UInt32 dwMask;
            public IntPtr pvid;
            public string pszWebViewTemplate;
            public UInt32 cchWebViewTemplate;
            public string pszWebViewTemplateVersion;
            public string pszInfoTip;
            public UInt32 cchInfoTip;
            public IntPtr pclsid;
            public UInt32 dwFlags;
            public string pszIconFile;
            public UInt32 cchIconFile;
            public int iIconIndex;
            public string pszLogo;
            public UInt32 cchLogo;
        }
    }
}