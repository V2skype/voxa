// Voxa-Installer: winzige .exe, laedt beim Installieren alles Grosse aus offiziellen Quellen
// (Python von python.org, Bibliotheken von PyPI, Sprachmodell von Hugging Face).
// Zwei Varianten aus dieser Datei: normal (large-v3, 3,1 GB) und mit /define:LITE (large-v3-turbo, 1,6 GB).
// Bauen: build_installer.ps1 (nutzt den in Windows eingebauten C#-Compiler, C# 5).
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

class Setup : Form
{
    const string PY_VER = "3.13.7";
    static readonly string APP_VERSION = ReadVersion();  // steht nur in diktat.py, hier aus der eingebetteten Kopie gelesen
    const string UNINSTALL_KEY = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Voxa";
    // faster-whisper und cuBLAS ohne Abhaengigkeiten: spart PyAV (28 MB, Voxa dekodiert keine Dateien) und nvrtc (76 MB)
    const string PACKAGES = "ctranslate2==4.9.1 PySide6-Essentials==6.12.1 sounddevice==0.5.6 numpy==2.5.5 " +
                            "onnxruntime==1.32.0 tokenizers==0.23.3 huggingface_hub==2.5.0 tqdm";
    const string NODEPS = "faster-whisper==1.2.1";
    const string GPU_NODEPS = "nvidia-cublas-cu12==12.9.2.10";
    const string PIP = "-m pip install --no-warn-script-location --disable-pip-version-check --no-cache-dir ";

#if LITE
    const string GPU_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo", GPU_DIR = "model-large-v3-turbo";
    static readonly ModelFile[] GPU_FILES = { new ModelFile("config.json", 2263), new ModelFile("preprocessor_config.json", 340),
        new ModelFile("tokenizer.json", 2710337), new ModelFile("vocabulary.json", 1068114), new ModelFile("model.bin", 1617884929) };
    const string GPU_SIZE = "2,3", VARIANT = " Lite";
#else
    const string GPU_REPO = "Systran/faster-whisper-large-v3", GPU_DIR = "model-large-v3";
    static readonly ModelFile[] GPU_FILES = { new ModelFile("config.json", 2394), new ModelFile("preprocessor_config.json", 340),
        new ModelFile("tokenizer.json", 2480617), new ModelFile("vocabulary.json", 1068114), new ModelFile("model.bin", 3087284237) };
    const string GPU_SIZE = "3,8", VARIANT = "";
#endif
    static readonly ModelFile[] CPU_FILES = { new ModelFile("config.json", 2370), new ModelFile("tokenizer.json", 2203239),
        new ModelFile("vocabulary.txt", 459861), new ModelFile("model.bin", 483546902) };

    static readonly bool De = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
    static string L(string de, string en) { return De ? de : en; }

    internal static readonly Color Bg = Color.FromArgb(12, 11, 20), Card = Color.FromArgb(22, 21, 33),
        Text1 = Color.FromArgb(236, 236, 243), Muted = Color.FromArgb(138, 138, 160), Done = Color.FromArgb(52, 211, 153),
        A1 = Color.FromArgb(139, 92, 246), A2 = Color.FromArgb(244, 114, 182), A3 = Color.FromArgb(34, 211, 238);

    struct ModelFile { public string Name; public long Size; public ModelFile(string n, long s) { Name = n; Size = s; } }

    readonly string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    string installDir, dataDir, pyDir;
    bool gpu, makeShortcuts = true, launch = true, auto;
    Label status, pkgLine, modelLine;
    Label[] steps;
    CheckBox desktopBox, autostartBox;
    Bar bar;
    Button button;
    bool done, update, wasRunning;
    string oldVersion, existingModel;
    // Fortschritt der beiden parallelen Teile (0..1) und ihr Gewicht am Gesamtbalken
    double pkgFrac, modelFrac, pkgWeight, modelWeight;
    Exception failure;

    Setup(string[] args)
    {
        installDir = Path.Combine(local, "Voxa");
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--dir" && i + 1 < args.Length) installDir = args[++i];
            else if (args[i] == "--no-shortcuts") makeShortcuts = false;
            else if (args[i] == "--no-launch") launch = false;
            else if (args[i] == "--auto") auto = true;
        }
        dataDir = Path.Combine(local, "diktat");  // Einstellungen + Modell (Name passt zur App)
        pyDir = Path.Combine(installDir, "python");
        gpu = File.Exists(Path.Combine(Environment.SystemDirectory, "nvcuda.dll"));  // NVIDIA-Treiber vorhanden
        // Schon installiert? Dann ist das ein Update: nur die App-Datei wird ersetzt, Modell und Bibliotheken bleiben
        update = File.Exists(Path.Combine(pyDir, "python.exe")) && File.Exists(Path.Combine(installDir, "voxa.pyw"));
        foreach (var m in new[] { "model-large-v3", "model-large-v3-turbo", "model-small" })
            if (existingModel == null && File.Exists(Path.Combine(dataDir, m, "model.bin"))) existingModel = m;
        using (var k = Registry.CurrentUser.OpenSubKey(UNINSTALL_KEY))
            oldVersion = k == null ? null : k.GetValue("DisplayVersion") as string;
        long pkgMb = gpu ? 700 : 150, modelMb = gpu ? GPU_FILES[4].Size / 1048576 : 465;
        pkgWeight = pkgMb / (double)(pkgMb + modelMb) * 0.97;
        modelWeight = modelMb / (double)(pkgMb + modelMb) * 0.97;

        Text = L("Voxa" + VARIANT + " installieren", "Install Voxa" + VARIANT);
        ClientSize = new Size(580, 470);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Bg;
        ForeColor = Text1;
        Font = new Font("Segoe UI", 10f);
        Icon = LoadIcon();
        DoubleBuffered = true;

        var logo = new PictureBox { Image = new Icon(Icon, 64, 64).ToBitmap(), SizeMode = PictureBoxSizeMode.Zoom,
                                    Bounds = new Rectangle(34, 30, 54, 54) };
        var title = new Label { Text = "Voxa" + VARIANT, Font = new Font("Bahnschrift SemiBold", 24f), AutoSize = true,
                                Location = new Point(100, 26) };
        var sub = new Label { Text = L("Taste halten, sprechen, loslassen – läuft komplett auf deinem PC.",
                                       "Hold a key, speak, release – runs entirely on your PC."),
                              ForeColor = Muted, AutoSize = true, Location = new Point(103, 66) };
        var info = new Label { ForeColor = Text1, BackColor = Card, Bounds = new Rectangle(34, 106, 512, 70),
                               Padding = new Padding(14, 10, 14, 10),
                               Text = gpu
                                   ? L("NVIDIA-Grafikkarte gefunden: Voxa nutzt ihre volle Kraft.\nDownload ca. " + GPU_SIZE + " GB, danach läuft alles offline.",
                                       "NVIDIA graphics card found: Voxa uses its full power.\nAbout " + GPU_SIZE.Replace(',', '.') + " GB download, then everything runs offline.")
                                   : L("Keine NVIDIA-Grafikkarte: Voxa nutzt ein schlankes Modell, das auf dem Prozessor flott läuft.\nDownload ca. 0,6 GB, danach läuft alles offline.",
                                       "No NVIDIA graphics card: Voxa uses a lean model that runs fast on the processor.\nAbout 0.6 GB download, then everything runs offline.") };
        desktopBox = Check(L("Verknüpfung auf dem Desktop", "Desktop shortcut"), new Point(34, 188), makeShortcuts);
        autostartBox = Check(L("Mit Windows starten", "Start with Windows"), new Point(300, 188), true);
        desktopBox.Visible = makeShortcuts;

        steps = new Label[3];
        string[] names = { L("Python und Bibliotheken", "Python and libraries"), L("Sprachmodell", "Speech model"),
                           L("Einrichten", "Setting up") };
        for (int i = 0; i < 3; i++)
            steps[i] = new Label { Text = "○   " + names[i], Tag = names[i], ForeColor = Muted, AutoSize = true,
                                   Location = new Point(34, 232 + i * 26) };
        status = new Label { AutoSize = false, Bounds = new Rectangle(34, 318, 512, 22), Font = new Font("Segoe UI Semibold", 10f) };
        bar = new Bar { Bounds = new Rectangle(34, 344, 512, 10) };
        pkgLine = new Label { AutoSize = false, Bounds = new Rectangle(34, 360, 512, 18), ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
                              AutoEllipsis = true };
        modelLine = new Label { AutoSize = false, Bounds = new Rectangle(34, 378, 512, 18), ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
                                AutoEllipsis = true };
        button = new Button { Text = L("Installieren", "Install"), Bounds = new Rectangle(396, 412, 150, 38),
                              FlatStyle = FlatStyle.Flat, BackColor = A1, ForeColor = Color.White,
                              Font = new Font("Segoe UI Semibold", 10.5f), Cursor = Cursors.Hand };
        button.FlatAppearance.BorderSize = 0;
        button.FlatAppearance.MouseOverBackColor = Color.FromArgb(124, 76, 236);
        button.Click += OnButton;
        Controls.AddRange(new Control[] { logo, title, sub, info, desktopBox, autostartBox, status, bar, pkgLine, modelLine, button });
        Controls.AddRange(steps);
        if (update)
        {
            Text = L("Voxa aktualisieren", "Update Voxa");
            info.Text = L("Voxa " + (oldVersion ?? "") + " ist schon installiert. Das Update spielt nur Version " + APP_VERSION +
                          " ein –\nSprachmodell und Bibliotheken bleiben, fast nichts wird heruntergeladen.",
                          "Voxa " + (oldVersion ?? "") + " is already installed. The update only adds version " + APP_VERSION +
                          " –\nthe speech model and libraries stay, almost nothing is downloaded.");
            desktopBox.Visible = autostartBox.Visible = false;
            button.Text = L("Aktualisieren", "Update");
        }
        if (auto) Shown += (s, e) => OnButton(null, null);
    }

    static CheckBox Check(string text, Point at, bool on)
    {
        var c = new CheckBox { Text = text, Checked = on, AutoSize = true, Location = at, ForeColor = Text1, Cursor = Cursors.Hand,
                               FlatStyle = FlatStyle.Flat };
        c.FlatAppearance.CheckedBackColor = A1;
        c.FlatAppearance.BorderColor = Color.FromArgb(70, 70, 92);
        return c;
    }

    static string ReadVersion()
    {
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("voxa.pyw")))
        {
            string line;
            while ((line = r.ReadLine()) != null)
                if (line.StartsWith("APP_VERSION = \"")) return line.Split('"')[1];
        }
        return "?";
    }

    static Icon LoadIcon()
    {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("voxa.ico"))
            return new Icon(s);
    }

    void OnButton(object sender, EventArgs e)
    {
        if (done)
        {
            if (launch && sender != null) StartApp();
            Close();
            return;
        }
        button.Enabled = false;
        desktopBox.Enabled = autostartBox.Enabled = false;
        button.Text = L("Installiere…", "Installing…");
        new Thread(Install) { IsBackground = true }.Start();
    }

    // ---------- Oberflaeche aus den Arbeits-Threads aktualisieren ----------
    void Ui(Action a) { if (IsHandleCreated) BeginInvoke(a); }
    void Status(string text) { Ui(() => status.Text = text); }
    void PkgLine(string text) { Ui(() => pkgLine.Text = text); }
    void ModelLine(string text) { Ui(() => modelLine.Text = text); }
    void Total(double setup) { bar.Target = pkgWeight * pkgFrac + modelWeight * modelFrac + setup; }
    void Step(int i, int state)  // 0 offen, 1 laeuft, 2 fertig
    {
        Ui(() =>
        {
            steps[i].Text = (state == 2 ? "✓   " : state == 1 ? "●   " : "○   ") + steps[i].Tag;
            steps[i].ForeColor = state == 2 ? Done : state == 1 ? Text1 : Muted;
        });
    }

    void Install()
    {
        try
        {
            failure = null;
            wasRunning = StopRunning();
            Directory.CreateDirectory(installDir);
            Directory.CreateDirectory(dataDir);
            Status(update ? L("Prüfe, was fehlt…", "Checking what's missing…")
                          : L("Lade Bibliotheken und Sprachmodell gleichzeitig…", "Downloading libraries and speech model at once…"));
            Step(0, 1);
            Step(1, 1);
            // Modell und Bibliotheken parallel: die Installation dauert so lange wie der laengere Teil, nicht beide zusammen
            var modelThread = new Thread(() => Guard(InstallModel)) { IsBackground = true };
            modelThread.Start();
            Guard(InstallPackages);
            modelThread.Join();
            if (failure != null) throw failure;

            Step(2, 1);
            Status(L("Richte Voxa ein…", "Setting up Voxa…"));
            ExtractResource("voxa.pyw", Path.Combine(installDir, "voxa.pyw"));
            ExtractResource("voxa.ico", Path.Combine(installDir, "voxa.ico"));
            string settings = Path.Combine(dataDir, "settings.json");
            if (!File.Exists(settings))  // Voxa traegt sich beim Start selbst in den Autostart ein
                File.WriteAllText(settings, autostartBox.Checked ? "{\"autostart\": true}" : "{}");
            if (makeShortcuts && !update) CreateShortcuts(desktopBox.Checked);  // beim Update bleiben die vorhandenen
            RegisterUninstall();
            Total(0.03);
            Step(2, 2);

            done = true;
            Ui(() =>
            {
                status.Text = update ? L("Fertig! Voxa ist jetzt auf Version " + APP_VERSION + ".", "Done! Voxa is now on version " + APP_VERSION + ".")
                                     : L("Fertig! Voxa ist installiert.", "Done! Voxa is installed.");
                if (update && wasRunning && launch) StartApp();  // lief vorher: gleich wieder starten
                pkgLine.Text = L("Halte Strg + Win, sprich und lass los.", "Hold Ctrl + Win, speak and release.");
                modelLine.Text = L("Taste, Farben und Leuchten änderst du im Voxa-Fenster.", "Change the key, colours and glow in the Voxa window.");
                button.Text = launch ? L("Voxa starten", "Start Voxa") : L("Schließen", "Close");
                button.Enabled = true;
                if (auto) Close();
            });
        }
        catch (Exception ex)
        {
            File.WriteAllText(Path.Combine(installDir, "install-error.txt"), ex.ToString());
            Ui(() =>
            {
                status.Text = L("Installation fehlgeschlagen.", "Installation failed.");
                string m = ex.Message;
                pkgLine.Text = m.Length > 160 ? m.Substring(m.Length - 160) : m;
                modelLine.Text = L("Erneut versuchen macht dort weiter, wo es aufgehört hat.", "Try again resumes where it stopped.");
                button.Text = L("Erneut versuchen", "Try again");
                button.Enabled = true;
                if (auto) { Environment.ExitCode = 1; Close(); }
            });
        }
    }

    void Guard(Action a)
    {
        try { a(); }
        catch (Exception ex) { lock (this) if (failure == null) failure = ex; }
    }

    void InstallPackages()
    {
        string py = Path.Combine(pyDir, "python.exe");
        string marker = Path.Combine(installDir, "packages.txt");
        string wanted = PACKAGES + " | " + NODEPS + (gpu ? " " + GPU_NODEPS : "");
        if (File.Exists(marker) && File.ReadAllText(marker) == wanted)  // Bibliotheken schon in genau diesen Versionen da
        {
            pkgFrac = 1;
            Total(0);
            PkgLine(L("Bibliotheken schon aktuell.", "Libraries already up to date."));
            Step(0, 2);
            return;
        }
        if (!File.Exists(py))
        {
            string zip = Path.Combine(installDir, "python.zip");
            Download("https://www.python.org/ftp/python/" + PY_VER + "/python-" + PY_VER + "-embed-amd64.zip", zip, 0,
                     f => { pkgFrac = f * 0.04; Total(0); }, PkgLine);
            if (Directory.Exists(pyDir)) Directory.Delete(pyDir, true);
            ZipFile.ExtractToDirectory(zip, pyDir);
            File.Delete(zip);
            string pth = Directory.GetFiles(pyDir, "python*._pth")[0];
            File.WriteAllText(pth, File.ReadAllText(pth).Replace("#import site", "import site"));
        }
        if (!File.Exists(Path.Combine(pyDir, "Scripts", "pip.exe")))
        {
            string getPip = Path.Combine(installDir, "get-pip.py");
            Download("https://bootstrap.pypa.io/get-pip.py", getPip, 0, f => { }, PkgLine);
            Run(py, "\"" + getPip + "\" --no-warn-script-location --no-cache-dir", 0.04, 0.08);
            File.Delete(getPip);
        }
        Run(py, PIP + PACKAGES, 0.08, 0.6);
        Run(py, PIP + "--no-deps " + NODEPS + (gpu ? " " + GPU_NODEPS : ""), 0.6, 1.0);
        File.WriteAllText(marker, wanted);
        PkgLine(L("Bibliotheken fertig.", "Libraries done."));
        Step(0, 2);
    }

    void InstallModel()
    {
        if (update && existingModel != null)  // Update: vorhandenes Modell behalten, egal welches
        {
            modelFrac = 1;
            Total(0);
            ModelLine(L("Sprachmodell bleibt (", "Speech model kept (") + existingModel + ").");
            Step(1, 2);
            return;
        }
        string repo = gpu ? GPU_REPO : "Systran/faster-whisper-small";
        string modelDir = Path.Combine(dataDir, gpu ? GPU_DIR : "model-small");
        ModelFile[] files = gpu ? GPU_FILES : CPU_FILES;
        Directory.CreateDirectory(modelDir);
        long total = 0, doneBytes = 0;
        foreach (var f in files) total += f.Size;
        foreach (var f in files)
        {
            long before = doneBytes;
            ModelFile file = f;
            Download("https://huggingface.co/" + repo + "/resolve/main/" + f.Name, Path.Combine(modelDir, f.Name), f.Size,
                     p => { modelFrac = (before + p * file.Size) / total; Total(0); }, ModelLine);
            doneBytes += f.Size;
        }
        ModelLine(L("Sprachmodell fertig.", "Speech model done."));
        Step(1, 2);
    }

    // ---------- Download mit Fortsetzen nach Abbruch ----------
    void Download(string url, string path, long size, Action<double> progress, Action<string> line)
    {
        if (size > 0 && File.Exists(path) && new FileInfo(path).Length == size) { progress(1); return; }
        string name = Path.GetFileName(path);
        for (int attempt = 0; ; attempt++)
        {
            long have = File.Exists(path) ? new FileInfo(path).Length : 0;
            if (size > 0 && have > size) { File.Delete(path); have = 0; }
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.UserAgent = "VoxaSetup/1.1";
                req.Timeout = 30000;
                req.ReadWriteTimeout = 30000;
                if (have > 0) req.AddRange(have);
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    bool partial = resp.StatusCode == HttpStatusCode.PartialContent;
                    if (!partial) have = 0;
                    long expect = size > 0 ? size : have + Math.Max(0, resp.ContentLength);
                    using (var s = resp.GetResponseStream())
                    using (var f = new FileStream(path, partial ? FileMode.Append : FileMode.Create))
                    {
                        var buf = new byte[1 << 20];
                        int n;
                        var clock = Stopwatch.StartNew();
                        long lastBytes = have;
                        double lastT = 0, speed = 0;
                        while ((n = s.Read(buf, 0, buf.Length)) > 0)
                        {
                            f.Write(buf, 0, n);
                            have += n;
                            double t = clock.Elapsed.TotalSeconds;
                            if (t - lastT > 0.4 && expect > 0)
                            {
                                double now = (have - lastBytes) / (t - lastT) / 1048576;
                                speed = speed == 0 ? now : speed * 0.7 + now * 0.3;
                                lastBytes = have;
                                lastT = t;
                                progress((double)have / expect);
                                double left = (expect - have) / 1048576.0 / Math.Max(0.1, speed);
                                line(string.Format("{0}   {1:0} / {2:0} MB   {3:0.0} MB/s   {4}", name, have / 1048576.0,
                                                   expect / 1048576.0, speed, Remaining(left)));
                            }
                        }
                    }
                }
                if (size <= 0 || new FileInfo(path).Length == size) { progress(1); return; }
            }
            catch (WebException ex)
            {
                var r = ex.Response as HttpWebResponse;
                if (r != null && (int)r.StatusCode == 416) { progress(1); return; }  // war schon komplett
                if (attempt >= 60) throw new Exception(name + ": " + ex.Message);
                line(L("Verbindung unterbrochen – mache gleich weiter… ", "Connection dropped – resuming… ") + name);
                Thread.Sleep(3000);
            }
            catch (IOException ex)
            {
                if (attempt >= 60) throw new Exception(name + ": " + ex.Message);
                Thread.Sleep(3000);
            }
        }
    }

    static string Remaining(double secs)
    {
        if (secs < 60) return L("noch " + (int)secs + " s", (int)secs + " s left");
        return L("noch ca. " + (int)Math.Ceiling(secs / 60) + " min", "about " + (int)Math.Ceiling(secs / 60) + " min left");
    }

    // ---------- Programm ohne Fenster ausfuehren, letzte Zeile anzeigen ----------
    void Run(string exe, string args, double p0, double p1)
    {
        var psi = new ProcessStartInfo(exe, args)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = installDir
        };
        psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        var errors = new StringBuilder();
        double p = p0;
        using (var proc = new Process { StartInfo = psi })
        {
            proc.OutputDataReceived += (s, e) =>
            {
                if (string.IsNullOrEmpty(e.Data)) return;
                PkgLine(e.Data.Trim());
                if (e.Data.StartsWith("Collecting") || e.Data.StartsWith("Downloading") || e.Data.StartsWith("Installing"))
                {
                    p += (p1 - p) * 0.1;  // pip sagt nicht, wie viel noch kommt: naehert sich dem Ende an
                    pkgFrac = p;
                    Total(0);
                }
            };
            proc.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (errors) errors.AppendLine(e.Data); };
            proc.Start();
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            proc.WaitForExit();
            if (proc.ExitCode != 0)
                throw new Exception(L("Bibliotheken konnten nicht installiert werden: ", "Could not install libraries: ") + errors);
        }
        pkgFrac = p1;
        Total(0);
    }

    bool StopRunning()
    {
        bool any = false;
        foreach (var p in Process.GetProcessesByName("pythonw"))
        {
            try
            {
                if (p.MainModule.FileName.StartsWith(installDir, StringComparison.OrdinalIgnoreCase)) { p.Kill(); p.WaitForExit(5000); any = true; }
            }
            catch (Exception) { }
        }
        return any;
    }

    static void ExtractResource(string name, string path)
    {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (var f = File.Create(path))
            s.CopyTo(f);
    }

    string Pythonw { get { return Path.Combine(pyDir, "pythonw.exe"); } }

    void StartApp()
    {
        Process.Start(new ProcessStartInfo(Pythonw, "\"" + Path.Combine(installDir, "voxa.pyw") + "\"")
                      { WorkingDirectory = installDir, UseShellExecute = false });
    }

    void CreateShortcuts(bool desktop)
    {
        if (desktop) Shortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Voxa.lnk"));
        Shortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Voxa.lnk"));
    }

    void Shortcut(string lnkPath)
    {
        Type t = Type.GetTypeFromProgID("WScript.Shell");
        object shell = Activator.CreateInstance(t);
        object lnk = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
        Type lt = lnk.GetType();
        Action<string, object> set = (k, v) => lt.InvokeMember(k, BindingFlags.SetProperty, null, lnk, new[] { v });
        set("TargetPath", Pythonw);
        set("Arguments", "\"" + Path.Combine(installDir, "voxa.pyw") + "\"");
        set("WorkingDirectory", installDir);
        set("IconLocation", Path.Combine(installDir, "voxa.ico"));
        set("Description", "Voxa");
        lt.InvokeMember("Save", BindingFlags.InvokeMethod, null, lnk, null);
    }

    void RegisterUninstall()
    {
        string desktop = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Voxa.lnk");
        string menu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Voxa.lnk");
        string cmd = Path.Combine(installDir, "uninstall.cmd");
        // Nur Voxas eigene Dateien loeschen; ein fremder Ordner in %LOCALAPPDATA%\diktat bleibt stehen
        var sb = new StringBuilder();
        sb.AppendLine("@echo off");
        sb.AppendLine("powershell -NoProfile -Command \"Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '" +
                      installDir + "\\*' } | Stop-Process -Force\"");
        sb.AppendLine("reg delete \"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\" /v Voxa /f >nul 2>&1");
        sb.AppendLine("reg delete \"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Voxa\" /f >nul 2>&1");
        sb.AppendLine("del \"" + desktop + "\" \"" + menu + "\" >nul 2>&1");
        foreach (var m in new[] { "model-large-v3", "model-large-v3-turbo", "model-small" })
            sb.AppendLine("rmdir /s /q \"" + Path.Combine(dataDir, m) + "\" >nul 2>&1");
        foreach (var f in new[] { "settings.json", "history.json", "diktat.log", "last.wav" })
            sb.AppendLine("del \"" + Path.Combine(dataDir, f) + "\" >nul 2>&1");
        sb.AppendLine("rmdir \"" + dataDir + "\" >nul 2>&1");
        sb.AppendLine("start \"\" /b cmd /c \"timeout /t 2 >nul & rmdir /s /q \"\"" + installDir + "\"\"\"");
        File.WriteAllText(cmd, sb.ToString(), Encoding.Default);

        using (var k = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\Voxa"))
        {
            k.SetValue("DisplayName", "Voxa" + VARIANT);
            k.SetValue("DisplayIcon", Path.Combine(installDir, "voxa.ico"));
            k.SetValue("Publisher", "Voxa");
            k.SetValue("DisplayVersion", APP_VERSION);
            k.SetValue("InstallLocation", installDir);
            k.SetValue("UninstallString", "cmd.exe /c \"\"" + cmd + "\"\"");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            k.SetValue("EstimatedSize", gpu ? (int)(GPU_FILES[4].Size / 1024) + 1100000 : 800000, RegistryValueKind.DWord);
        }
    }

    [STAThread]
    static void Main(string[] args)
    {
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        ServicePointManager.DefaultConnectionLimit = 8;
        Application.EnableVisualStyles();
        Application.Run(new Setup(args));
    }
}

// Fortschrittsbalken: gleitet weich zum Ziel, Farbverlauf mit wanderndem Lichtschimmer
class Bar : Control
{
    public double Target;
    double shown;
    float shimmer;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 15 };

    public Bar()
    {
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint |
                 ControlStyles.ResizeRedraw, true);
        timer.Tick += (s, e) =>
        {
            shown += (Math.Min(1, Target) - shown) * 0.08;
            shimmer = (shimmer + 0.008f) % 1.6f;
            Invalidate();
        };
        timer.Start();
    }

    static GraphicsPath Pill(RectangleF r)
    {
        var p = new GraphicsPath();
        float d = r.Height;
        p.AddArc(r.X, r.Y, d, d, 90, 180);
        p.AddArc(r.Right - d, r.Y, d, d, 270, 180);
        p.CloseFigure();
        return p;
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.Clear(Setup.Bg);
        var track = new RectangleF(0, 0, Width - 1, Height - 1);
        using (var b = new SolidBrush(Setup.Card)) using (var p = Pill(track)) g.FillPath(b, p);
        float w = (float)(track.Width * shown);
        if (w < track.Height) return;
        var fill = new RectangleF(0, 0, w, track.Height);
        using (var p = Pill(fill))
        {
            using (var b = new LinearGradientBrush(new RectangleF(0, 0, track.Width, track.Height), Setup.A1, Setup.A3, 0f))
            {
                b.InterpolationColors = new ColorBlend { Colors = new[] { Setup.A1, Setup.A2, Setup.A3 }, Positions = new[] { 0f, 0.5f, 1f } };
                g.FillPath(b, p);
            }
            float x = (shimmer - 0.3f) * track.Width;  // heller Streifen gleitet ueber den gefuellten Teil
            var band = new RectangleF(x, 0, track.Width * 0.3f, track.Height);
            using (var b = new LinearGradientBrush(band, Color.FromArgb(0, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 0f))
            {
                b.InterpolationColors = new ColorBlend
                {
                    Colors = new[] { Color.FromArgb(0, 255, 255, 255), Color.FromArgb(110, 255, 255, 255), Color.FromArgb(0, 255, 255, 255) },
                    Positions = new[] { 0f, 0.5f, 1f }
                };
                g.SetClip(p);
                g.FillRectangle(b, band);
                g.ResetClip();
            }
        }
    }
}
