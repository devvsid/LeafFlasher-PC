using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Leaf Flasher PC Setup")]
[assembly: AssemblyDescription("Windows Setup Installer for Leaf Flasher PC")]
[assembly: AssemblyCompany("sid_imp")]
[assembly: AssemblyProduct("Leaf Flasher PC")]
[assembly: AssemblyCopyright("Copyright (C) 2026 sid_imp")]
[assembly: AssemblyVersion("1.5.0.0")]
[assembly: AssemblyFileVersion("1.5.0.0")]

namespace LeafFlasherSetup
{
    internal static class Program
    {
        private const string AppName = "Leaf Flasher";
        private const string AppPublisher = "sid_imp";
        private const string AppVersion = "1.5.0";
        private const string ExeName = "LeafFlasher.exe";
        private const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\LeafFlasher";

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool uninstall = false;
            bool noLaunch = false;
            foreach (string a in args)
            {
                if (a.Equals("--uninstall", StringComparison.OrdinalIgnoreCase)) uninstall = true;
                if (a.Equals("--silent", StringComparison.OrdinalIgnoreCase) || a.Equals("--no-launch", StringComparison.OrdinalIgnoreCase)) noLaunch = true;
            }

            if (uninstall)
            {
                PerformUninstall(false);
                return;
            }

            if (noLaunch)
            {
                PerformInstall(null);
                return;
            }

            Application.Run(new SetupForm());
        }

        internal static string InstallDir
        {
            get
            {
                string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                return Path.Combine(localAppData, "Programs", "LeafFlasher");
            }
        }

        internal static string InstalledExePath { get { return Path.Combine(InstallDir, ExeName); } }
        internal static string InstalledIconPath { get { return Path.Combine(InstallDir, "icon.ico"); } }
        internal static string DesktopShortcutPath { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), AppName + ".lnk"); } }
        internal static string StartMenuShortcutPath { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), AppName + ".lnk"); } }

        internal static void PerformInstall(Action<int, string> onProgress)
        {
            if (onProgress != null) onProgress(10, "Preparing installation directory...");
            StopRunningLeafFlasher();

            Directory.CreateDirectory(InstallDir);

            if (onProgress != null) onProgress(35, "Extracting Leaf Flasher executable...");
            ExtractResource("LeafFlasher.exe", InstalledExePath);

            if (onProgress != null) onProgress(60, "Installing application icon & uninstaller...");
            ExtractResource("icon.ico", InstalledIconPath);

            string selfPath = Assembly.GetExecutingAssembly().Location;
            string uninstCopy = Path.Combine(InstallDir, "Uninstall.exe");
            if (!string.Equals(selfPath, uninstCopy, StringComparison.OrdinalIgnoreCase) && File.Exists(selfPath))
            {
                File.Copy(selfPath, uninstCopy, true);
            }

            if (onProgress != null) onProgress(80, "Creating Desktop & Start Menu shortcuts...");
            CreateShortcut(DesktopShortcutPath, InstalledExePath, InstallDir, InstalledIconPath, "Leaf Flasher — Android Flashing & Recovery Suite");
            CreateShortcut(StartMenuShortcutPath, InstalledExePath, InstallDir, InstalledIconPath, "Leaf Flasher — Android Flashing & Recovery Suite");

            if (onProgress != null) onProgress(92, "Registering application in Windows...");
            RegisterUninstallEntry(uninstCopy);

            if (onProgress != null) onProgress(100, "Installation complete! Launching Leaf Flasher...");
        }

        private static void PerformUninstall(bool silent)
        {
            StopRunningLeafFlasher();
            try { if (File.Exists(DesktopShortcutPath)) File.Delete(DesktopShortcutPath); } catch { }
            try { if (File.Exists(StartMenuShortcutPath)) File.Delete(StartMenuShortcutPath); } catch { }
            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch { }
            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = "cmd.exe",
                    Arguments = string.Format("/C timeout /T 2 /NOBREAK > NUL & rmdir /S /Q \"{0}\"", InstallDir),
                    WindowStyle = ProcessWindowStyle.Hidden,
                    CreateNoWindow = true,
                });
            }
            catch { }

            if (!silent)
            {
                MessageBox.Show("Leaf Flasher has been uninstalled from your PC.", AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
        }

        private static void StopRunningLeafFlasher()
        {
            foreach (Process p in Process.GetProcessesByName("LeafFlasher"))
            {
                try
                {
                    p.Kill();
                    p.WaitForExit(3000);
                }
                catch { }
            }
        }

        private static void ExtractResource(string resName, string destPath)
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            using (Stream s = asm.GetManifestResourceStream(resName))
            {
                if (s == null) throw new InvalidOperationException("Missing installer payload: " + resName);
                using (FileStream fs = new FileStream(destPath, FileMode.Create, FileAccess.Write, FileShare.None))
                {
                    s.CopyTo(fs);
                }
            }
        }

        private static void CreateShortcut(string lnkPath, string targetPath, string workDir, string iconPath, string desc)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            object shell = Activator.CreateInstance(shellType);
            object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
            Type scType = sc.GetType();
            scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetPath });
            scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
            scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { iconPath + ",0" });
            scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { desc });
            scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
        }

        private static void RegisterUninstallEntry(string uninstExe)
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallKey))
            {
                if (key == null) return;
                key.SetValue("DisplayName", AppName);
                key.SetValue("DisplayVersion", AppVersion);
                key.SetValue("Publisher", AppPublisher);
                key.SetValue("DisplayIcon", InstalledIconPath);
                key.SetValue("InstallLocation", InstallDir);
                key.SetValue("UninstallString", string.Format("\"{0}\" --uninstall", uninstExe));
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                key.SetValue("EstimatedSize", 64000, RegistryValueKind.DWord);
            }
        }
    }

    internal sealed class SetupForm : Form
    {
        private int _pct = 0;
        private string _status = "Starting Leaf Flasher installer...";
        private Icon _appIcon;

        public SetupForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(460, 230);
            BackColor = Color.FromArgb(9, 15, 12);
            DoubleBuffered = true;

            try
            {
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("icon.ico"))
                {
                    if (s != null)
                    {
                        _appIcon = new Icon(s);
                        Icon = _appIcon;
                    }
                }
            }
            catch { }

            Load += delegate { BeginInstall(); };
        }

        private void BeginInstall()
        {
            Thread th = new Thread(delegate()
            {
                try
                {
                    Program.PerformInstall(delegate(int pct, string msg)
                    {
                        if (!IsDisposed)
                        {
                            BeginInvoke((Action)delegate()
                            {
                                _pct = pct;
                                _status = msg;
                                Invalidate();
                            });
                        }
                        Thread.Sleep(160);
                    });
                    Thread.Sleep(350);
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = Program.InstalledExePath,
                        WorkingDirectory = Program.InstallDir,
                        UseShellExecute = true,
                    });
                    if (!IsDisposed) BeginInvoke((Action)Close);
                }
                catch (Exception ex)
                {
                    if (!IsDisposed)
                    {
                        BeginInvoke((Action)delegate()
                        {
                            MessageBox.Show("Installation failed:\n" + ex.Message, "Leaf Flasher Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                            Close();
                        });
                    }
                }
            });
            th.IsBackground = true;
            th.Start();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;

            Rectangle r = new Rectangle(1, 1, Width - 3, Height - 3);
            using (LinearGradientBrush bg = new LinearGradientBrush(r, Color.FromArgb(14, 30, 23), Color.FromArgb(9, 18, 22), 35f))
            using (GraphicsPath path = RoundedRect(r, 22))
            using (Pen pen = new Pen(Color.FromArgb(90, 30, 212, 132), 1.4f))
            {
                g.FillPath(bg, path);
                g.DrawPath(pen, path);
            }

            if (_appIcon != null)
            {
                g.DrawIcon(_appIcon, new Rectangle(32, 34, 52, 52));
            }

            using (Font fTitle = new Font("Segoe UI", 17f, FontStyle.Bold))
            using (Font fSub = new Font("Segoe UI", 9.5f, FontStyle.Bold))
            using (Font fStatus = new Font("Segoe UI", 9.5f, FontStyle.Regular))
            using (SolidBrush brTitle = new SolidBrush(Color.FromArgb(242, 247, 244)))
            using (SolidBrush brSub = new SolidBrush(Color.FromArgb(30, 212, 132)))
            using (SolidBrush brStatus = new SolidBrush(Color.FromArgb(165, 194, 179)))
            using (SolidBrush brPct = new SolidBrush(Color.FromArgb(74, 222, 128)))
            {
                g.DrawString("Leaf Flasher", fTitle, brTitle, 96, 34);
                g.DrawString("by sid_imp  |  Desktop Edition", fSub, brSub, 98, 66);
                g.DrawString(_status, fStatus, brStatus, 32, 132);
                g.DrawString(_pct + "%", fSub, brPct, Width - 74, 132);
            }

            Rectangle track = new Rectangle(32, 164, Width - 64, 12);
            using (GraphicsPath pTrack = RoundedRect(track, 6))
            using (SolidBrush brTrack = new SolidBrush(Color.FromArgb(27, 37, 32)))
            {
                g.FillPath(brTrack, pTrack);
            }
            if (_pct > 0)
            {
                int fw = Math.Max(12, (int)(track.Width * (_pct / 100.0)));
                Rectangle fill = new Rectangle(track.X, track.Y, Math.Min(track.Width, fw), track.Height);
                using (GraphicsPath pFill = RoundedRect(fill, 6))
                using (SolidBrush brFill = new SolidBrush(Color.FromArgb(30, 212, 132)))
                {
                    g.FillPath(brFill, pFill);
                }
            }
        }

        private static GraphicsPath RoundedRect(Rectangle b, int r)
        {
            GraphicsPath path = new GraphicsPath();
            int d = r * 2;
            path.AddArc(b.X, b.Y, d, d, 180, 90);
            path.AddArc(b.Right - d, b.Y, d, d, 270, 90);
            path.AddArc(b.Right - d, b.Bottom - d, d, d, 0, 90);
            path.AddArc(b.X, b.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }
    }
}
