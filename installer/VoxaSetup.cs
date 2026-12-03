// Voxa installer: a tiny .exe that downloads everything big from official sources while installing
// (Python from python.org, libraries from PyPI, speech model from Hugging Face).
// The person picks the speech model: large-v3, turbo, compact turbo (int8) or small (int8).
// Build: build_installer.ps1 (uses the C# compiler built into Windows, C# 5).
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
    static readonly string APP_VERSION = ReadVersion();  // lives only in diktat.py, read here from the embedded copy
    const string UNINSTALL_KEY = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Voxa";
    // faster-whisper and cuBLAS without dependencies: saves PyAV (28 MB, Voxa decodes no files) and nvrtc (76 MB)
    const string PACKAGES = "ctranslate2==4.9.1 PySide6-Essentials==6.12.1 sounddevice==0.5.6 numpy==2.5.5 " +
                            "onnxruntime==1.32.0 tokenizers==0.23.3 huggingface_hub==2.5.0 tqdm";
    const string NODEPS = "faster-whisper==1.2.1";
    const string GPU_NODEPS = "nvidia-cublas-cu12==12.9.2.10";
    const string PIP = "-m pip install --no-warn-script-location --disable-pip-version-check --no-cache-dir ";

    // Models from Hugging Face, pinned to a commit so a changed repository can't break the installer
    const string HF = "https://huggingface.co/";
    const string LARGE = HF + "Systran/faster-whisper-large-v3/resolve/main/";
    const string TURBO_FULL = HF + "mobiuslabsgmbh/faster-whisper-large-v3-turbo/resolve/main/";
    const string TURBO = HF + "Zoont/faster-whisper-large-v3-turbo-int8-ct2/resolve/846f74797293e5f605d509a6ab5395a1f2f2874e/";
    const string SMALL = HF + "rhasspy/faster-whisper-small-int8/resolve/a94e151d8147ce851767640f24b3e854cf60def7/";
    const string SYSTRAN_SMALL = HF + "Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/";
    // The folder name tells the app which model it is; the app takes the first one it finds in this order
    static readonly Model[] MODELS = {
        new Model("model-large-v3", "Beste Qualität", "Best quality", "large-v3 · am genauesten", "large-v3 · most accurate",
            new ModelFile(LARGE, "config.json", 2394), new ModelFile(LARGE, "preprocessor_config.json", 340),
            new ModelFile(LARGE, "tokenizer.json", 2480617), new ModelFile(LARGE, "vocabulary.json", 1068114),
            new ModelFile(LARGE, "model.bin", 3087284237)),
        new Model("model-large-v3-turbo-fp16", "Turbo", "Turbo", "large-v3-turbo · schnell und genau", "large-v3-turbo · fast and accurate",
            new ModelFile(TURBO_FULL, "config.json", 2263), new ModelFile(TURBO_FULL, "preprocessor_config.json", 340),
            new ModelFile(TURBO_FULL, "tokenizer.json", 2710337), new ModelFile(TURBO_FULL, "vocabulary.json", 1068114),
            new ModelFile(TURBO_FULL, "model.bin", 1617884929)),
        // large-v3-turbo quantized to int8: half the size, a touch less precise
        new Model("model-large-v3-turbo", "Turbo kompakt", "Turbo compact", "halb so groß, fast gleich gut", "half the size, nearly as good",
            new ModelFile(TURBO, "config.json", 2487), new ModelFile(TURBO, "preprocessor_config.json", 340),
            new ModelFile(TURBO, "tokenizer.json", 2710337), new ModelFile(TURBO, "vocabulary.json", 1119981),
            new ModelFile(TURBO, "model.bin", 814054531)),
        // "small" in int8; its repository has no tokenizer.json, so that one comes from Systran
        new Model("model-small", "Klein", "Small", "am schnellsten, auch ohne Grafikkarte", "fastest, fine without a graphics card",
            new ModelFile(SMALL, "config.json", 2020), new ModelFile(SYSTRAN_SMALL, "tokenizer.json", 2203239),
            new ModelFile(SMALL, "vocabulary.txt", 459861), new ModelFile(SMALL, "model.bin", 254058853)),
    };

    static readonly bool De = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
    static string L(string de, string en) { return De ? de : en; }

    internal static readonly Color Bg = Color.FromArgb(12, 11, 20), Card = Color.FromArgb(22, 21, 33),
        Text1 = Color.FromArgb(236, 236, 243), Muted = Color.FromArgb(138, 138, 160), Done = Color.FromArgb(52, 211, 153),
        A1 = Color.FromArgb(139, 92, 246), A2 = Color.FromArgb(244, 114, 182), A3 = Color.FromArgb(34, 211, 238);

    struct ModelFile
    {
        public string Url, Name; public long Size;
        public ModelFile(string baseUrl, string n, long s) { Url = baseUrl + n; Name = n; Size = s; }
    }

    class Model
    {
        public string Dir, Name, Note; public ModelFile[] Files; public long Size;
        public Model(string dir, string nameDe, string nameEn, string noteDe, string noteEn, params ModelFile[] files)
        {
            Dir = dir; Name = L(nameDe, nameEn); Note = L(noteDe, noteEn); Files = files;
            foreach (var f in files) Size += f.Size;
        }
    }

    readonly string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    string installDir, dataDir, pyDir;
    bool gpu, makeShortcuts = true, launch = true, auto;
    Label status, pkgLine, modelLine;
    Label[] steps;
    CheckBox desktopBox, autostartBox;
    Bar bar;
    Button button;
    bool done, update, wasRunning;
    string oldVersion, existingModel, pickArg;
    Model chosen;
    RadioButton[] cards;
    Label info;
    // progress of the two parallel parts (0..1) and their share of the total bar
    double pkgFrac, modelFrac, pkgWeight, modelWeight;
    Exception failure;

    Setup(string[] args)
    {
        installDir = Path.Combine(local, "Voxa");
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--dir" && i + 1 < args.Length) installDir = args[++i];
            else if (args[i] == "--model" && i + 1 < args.Length) pickArg = args[++i];  // folder name, e.g. model-small
            else if (args[i] == "--no-shortcuts") makeShortcuts = false;
            else if (args[i] == "--no-launch") launch = false;
            else if (args[i] == "--auto") auto = true;
        }
        dataDir = Path.Combine(local, "diktat");  // settings + model (name matches the app)
        pyDir = Path.Combine(installDir, "python");
        gpu = File.Exists(Path.Combine(Environment.SystemDirectory, "nvcuda.dll"));  // NVIDIA driver present
        // Already installed? Then this is an update: only the app file is replaced, model and libraries stay
        update = File.Exists(Path.Combine(pyDir, "python.exe")) && File.Exists(Path.Combine(installDir, "voxa.pyw"));
        foreach (var m in MODELS)
            if (existingModel == null && File.Exists(Path.Combine(dataDir, m.Dir, "model.bin"))) existingModel = m.Dir;
        using (var k = Registry.CurrentUser.OpenSubKey(UNINSTALL_KEY))
            oldVersion = k == null ? null : k.GetValue("DisplayVersion") as string;

        Text = L("Voxa installieren", "Install Voxa");
        ClientSize = new Size(580, 566);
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
        var title = new Label { Text = "Voxa", Font = new Font("Bahnschrift SemiBold", 24f), AutoSize = true,
                                Location = new Point(100, 26) };
        var sub = new Label { Text = L("Taste halten, sprechen, loslassen – läuft komplett auf deinem PC.",
                                       "Hold a key, speak, release – runs entirely on your PC."),
                              ForeColor = Muted, AutoSize = true, Location = new Point(103, 66) };
        info = new Label { ForeColor = Text1, BackColor = Card, Bounds = new Rectangle(34, 106, 512, 50),
                           Padding = new Padding(14, 7, 14, 7) };

        // One card per speech model: bigger = more accurate, smaller = faster download
        cards = new RadioButton[MODELS.Length];
        int pick = gpu ? 2 : 3;
        for (int i = 0; i < MODELS.Length; i++)
        {
            if (MODELS[i].Dir == (pickArg ?? (update ? existingModel : null))) pick = i;
            var m = MODELS[i];
            var c = new RadioButton { Appearance = Appearance.Button, FlatStyle = FlatStyle.Flat, TextAlign = ContentAlignment.MiddleLeft,
                                      Bounds = new Rectangle(34 + (i % 2) * 260, 168 + (i / 2) * 60, 252, 52), Tag = m,
                                      BackColor = Card, ForeColor = Text1, Cursor = Cursors.Hand, Padding = new Padding(8, 0, 0, 0),
                                      Font = new Font("Segoe UI", 9f) };
            c.FlatAppearance.BorderColor = Color.FromArgb(50, 50, 68);
            c.FlatAppearance.CheckedBackColor = Color.FromArgb(48, 36, 84);
            c.FlatAppearance.MouseOverBackColor = Color.FromArgb(32, 31, 46);
            c.CheckedChanged += (s2, e2) => { var r = (RadioButton)s2; if (r.Checked) Choose((Model)r.Tag); r.FlatAppearance.BorderColor = r.Checked ? A1 : Color.FromArgb(50, 50, 68); };
            cards[i] = c;
        }

        desktopBox = Check(L("Verknüpfung auf dem Desktop", "Desktop shortcut"), new Point(34, 292), makeShortcuts);
        autostartBox = Check(L("Mit Windows starten", "Start with Windows"), new Point(300, 292), true);
        desktopBox.Visible = makeShortcuts;

        steps = new Label[3];
        string[] names = { L("Python und Bibliotheken", "Python and libraries"), L("Sprachmodell", "Speech model"),
                           L("Einrichten", "Setting up") };
        for (int i = 0; i < 3; i++)
            steps[i] = new Label { Text = "○   " + names[i], Tag = names[i], ForeColor = Muted, AutoSize = true,
                                   Location = new Point(34, 332 + i * 26) };
        status = new Label { AutoSize = false, Bounds = new Rectangle(34, 416, 512, 22), Font = new Font("Segoe UI Semibold", 10f) };
        bar = new Bar { Bounds = new Rectangle(34, 442, 512, 10) };
        pkgLine = new Label { AutoSize = false, Bounds = new Rectangle(34, 458, 512, 18), ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
                              AutoEllipsis = true };
        modelLine = new Label { AutoSize = false, Bounds = new Rectangle(34, 476, 512, 18), ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
                                AutoEllipsis = true };
        button = new Button { Text = L("Installieren", "Install"), Bounds = new Rectangle(396, 510, 150, 38),
                              FlatStyle = FlatStyle.Flat, BackColor = A1, ForeColor = Color.White,
                              Font = new Font("Segoe UI Semibold", 10.5f), Cursor = Cursors.Hand };
        button.FlatAppearance.BorderSize = 0;
        button.FlatAppearance.MouseOverBackColor = Color.FromArgb(124, 76, 236);
        button.Click += OnButton;
        Controls.AddRange(new Control[] { logo, title, sub, info, desktopBox, autostartBox, status, bar, pkgLine, modelLine, button });
        Controls.AddRange(steps);
        Controls.AddRange(cards);
        if (update)
        {
            Text = L("Voxa aktualisieren", "Update Voxa");
            desktopBox.Visible = autostartBox.Visible = false;
            button.Text = L("Aktualisieren", "Update");
        }
        cards[pick].Checked = true;
        if (auto) Shown += (s, e) => OnButton(null, null);
    }

    static string Gb(long bytes) { return (bytes / 1e9).ToString("0.0", System.Globalization.CultureInfo.GetCultureInfo(De ? "de-DE" : "en-US")) + " GB"; }
    long LibBytes { get { return update ? 0 : gpu ? 700000000L : 150000000L; } }
    long Needed(Model m) { return update && m.Dir == existingModel ? 0 : m.Size; }

    void Choose(Model m)
    {
        chosen = m;
        foreach (var c in cards)
        {
            var cm = (Model)c.Tag;
            bool slow = !gpu && cm.Size > 500000000;
            c.Text = cm.Name + "   " + (Needed(cm) + LibBytes > 0 ? Gb(Needed(cm) + LibBytes) : L("schon da", "already there")) + "\n" +
                     (slow ? L("langsam ohne NVIDIA-Grafikkarte", "slow without an NVIDIA graphics card") : cm.Note);
            c.ForeColor = slow ? Muted : Text1;
        }
        long total = Needed(m) + LibBytes;
        info.Text = update
            ? L(("Voxa " + oldVersion).Trim() + " ist installiert, das Update bringt Version " + APP_VERSION + ".\n" +
                (total == 0 ? "Sprachmodell und Bibliotheken bleiben, fast nichts wird geladen." : "Neues Sprachmodell: " + Gb(total) + " Download."),
                ("Voxa " + oldVersion).Trim() + " is installed, the update brings version " + APP_VERSION + ".\n" +
                (total == 0 ? "Speech model and libraries stay, almost nothing is downloaded." : "New speech model: " + Gb(total) + " download."))
            : (gpu ? L("NVIDIA-Grafikkarte gefunden: Voxa nutzt ihre volle Kraft.", "NVIDIA graphics card found: Voxa uses its full power.")
                   : L("Keine NVIDIA-Grafikkarte: „Klein“ läuft am besten auf dem Prozessor.", "No NVIDIA graphics card: \"Small\" runs best on the processor.")) +
              L("\nWähle ein Sprachmodell – " + Gb(total) + " Download, danach alles offline.", "\nPick a speech model – " + Gb(total) + " download, then everything runs offline.");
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
        foreach (var c in cards) c.Enabled = c.Checked;
        double pkgMb = Math.Max(LibBytes, 1) / 1e6, modelMb = Math.Max(Needed(chosen), 1) / 1e6;
        pkgWeight = pkgMb / (pkgMb + modelMb) * 0.97;
        modelWeight = modelMb / (pkgMb + modelMb) * 0.97;
        button.Text = L("Installiere…", "Installing…");
        new Thread(Install) { IsBackground = true }.Start();
    }

    // ---------- Update the UI from the worker threads ----------
    void Ui(Action a) { if (IsHandleCreated) BeginInvoke(a); }
    void Status(string text) { Ui(() => status.Text = text); }
    void PkgLine(string text) { Ui(() => pkgLine.Text = text); }
    void ModelLine(string text) { Ui(() => modelLine.Text = text); }
    void Total(double setup) { bar.Target = pkgWeight * pkgFrac + modelWeight * modelFrac + setup; }
    void Step(int i, int state)  // 0 open, 1 running, 2 done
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
            // model and libraries in parallel: installing takes as long as the longer part, not both added up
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
            if (!File.Exists(settings))  // Voxa adds itself to autostart when it starts
                File.WriteAllText(settings, autostartBox.Checked ? "{\"autostart\": true}" : "{}");
            if (makeShortcuts && !update) CreateShortcuts(desktopBox.Checked);  // an update keeps the existing ones
            RegisterUninstall();
            Total(0.03);
            Step(2, 2);

            done = true;
            Ui(() =>
            {
                status.Text = update ? L("Fertig! Voxa ist jetzt auf Version " + APP_VERSION + ".", "Done! Voxa is now on version " + APP_VERSION + ".")
                                     : L("Fertig! Voxa ist installiert.", "Done! Voxa is installed.");
                if (update && wasRunning && launch) StartApp();  // was running before: start it again right away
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
        if (File.Exists(marker) && File.ReadAllText(marker) == wanted)  // libraries already there in exactly these versions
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
        // update and the same model picked: keep it untouched. Older installers put other builds into the same folder
        // (float16 turbo, float16 small), so its files must not be "resumed" as if they were this model.
        if (update && chosen.Dir == existingModel)
        {
            modelFrac = 1;
            Total(0);
            ModelLine(L("Sprachmodell bleibt: ", "Speech model kept: ") + chosen.Name + ".");
            Step(1, 2);
            return;
        }
        string modelDir = Path.Combine(dataDir, chosen.Dir);
        ModelFile[] files = chosen.Files;
        Directory.CreateDirectory(modelDir);
        long total = 0, doneBytes = 0;
        foreach (var f in files) total += f.Size;
        foreach (var f in files)
        {
            long before = doneBytes;
            ModelFile file = f;
            Download(f.Url, Path.Combine(modelDir, f.Name), f.Size,
                     p => { modelFrac = (before + p * file.Size) / total; Total(0); }, ModelLine);
            doneBytes += f.Size;
        }
        // only one model at a time: the new one is complete, so the others go (the app would pick the first it finds)
        foreach (var m in MODELS)
            if (m.Dir != chosen.Dir && Directory.Exists(Path.Combine(dataDir, m.Dir)))
                try { Directory.Delete(Path.Combine(dataDir, m.Dir), true); } catch (IOException) { }
        ModelLine(L("Sprachmodell fertig: ", "Speech model ready: ") + chosen.Name + ".");
        Step(1, 2);
    }

    // ---------- Download that resumes after an interruption ----------
    void Download(string url, string path, long size, Action<double> progress, Action<string> line)
    {
        if (size > 0 && File.Exists(path) && new FileInfo(path).Length == size) { progress(1); return; }
        if (size > 0 && File.Exists(path) && new FileInfo(path).Length > size) File.Delete(path);  // another build's file, not a partial one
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
                if (r != null && (int)r.StatusCode == 416) { progress(1); return; }  // was already complete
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

    // ---------- Run a program without a window, show its last line ----------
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
                    p += (p1 - p) * 0.1;  // pip doesn't say how much is left: creep towards the end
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
        // delete only Voxa's own files; anything else in %LOCALAPPDATA%\diktat stays
        var sb = new StringBuilder();
        sb.AppendLine("@echo off");
        sb.AppendLine("powershell -NoProfile -Command \"Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '" +
                      installDir + "\\*' } | Stop-Process -Force\"");
        sb.AppendLine("reg delete \"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\" /v Voxa /f >nul 2>&1");
        sb.AppendLine("reg delete \"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Voxa\" /f >nul 2>&1");
        sb.AppendLine("del \"" + desktop + "\" \"" + menu + "\" >nul 2>&1");
        foreach (var m in MODELS)
            sb.AppendLine("rmdir /s /q \"" + Path.Combine(dataDir, m.Dir) + "\" >nul 2>&1");
        foreach (var f in new[] { "settings.json", "history.json", "diktat.log", "last.wav" })
            sb.AppendLine("del \"" + Path.Combine(dataDir, f) + "\" >nul 2>&1");
        sb.AppendLine("rmdir \"" + dataDir + "\" >nul 2>&1");
        sb.AppendLine("start \"\" /b cmd /c \"timeout /t 2 >nul & rmdir /s /q \"\"" + installDir + "\"\"\"");
        File.WriteAllText(cmd, sb.ToString(), Encoding.Default);

        using (var k = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\Voxa"))
        {
            k.SetValue("DisplayName", "Voxa");
            k.SetValue("DisplayIcon", Path.Combine(installDir, "voxa.ico"));
            k.SetValue("Publisher", "Voxa");
            k.SetValue("DisplayVersion", APP_VERSION);
            k.SetValue("InstallLocation", installDir);
            k.SetValue("UninstallString", "cmd.exe /c \"\"" + cmd + "\"\"");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            k.SetValue("EstimatedSize", (int)(chosen.Size / 1024) + (gpu ? 1100000 : 400000), RegistryValueKind.DWord);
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

// Progress bar: glides smoothly to its target, gradient with a travelling shimmer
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
            float x = (shimmer - 0.3f) * track.Width;  // a bright stripe glides across the filled part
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
