import { execFile } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { promisify } from "node:util";
import { _electron as electron } from "playwright";

const execFileAsync = promisify(execFile);

async function synthesizeWav(wavPath, phrase) {
  await execFileAsync("powershell.exe", [
    "-NoProfile",
    "-Command",
    `Add-Type -AssemblyName System.Runtime.WindowsRuntime;
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime];
$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation\`1' } | Select-Object -First 1;
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer;
$v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq 'en-IN' } | Select-Object -First 1;
if ($v) { $s.Voice = $v };
$st = $m.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($s.SynthesizeTextToStreamAsync('${phrase.replace(/'/g, "''")}'))).GetAwaiter().GetResult();
$r = New-Object Windows.Storage.Streams.DataReader($st.GetInputStreamAt(0));
$null = $r.LoadAsync([uint32]$st.Size).GetAwaiter().GetResult();
$b = New-Object byte[] $st.Size;
$r.ReadBytes($b);
[System.IO.File]::WriteAllBytes('${wavPath.replace(/'/g, "''")}', $b);`,
  ]);
}

function fixtureHtml() {
  return `<!doctype html>
<html data-yashna-whatsapp-fixture="true">
  <head><title>WhatsApp Acceptance Fixture (Local Test Only)</title></head>
  <body>
    <div data-testid="fixture-banner"><strong>LOCAL TEST FIXTURE</strong></div>
    <div style="display:flex; gap:16px">
      <aside id="pane-side">
        <input id="wa-search-input" data-testid="chat-list-search" aria-label="Search chats" type="text" />
        <ul data-wa-contact-list="true" style="list-style:none; padding:0">
          <li role="listitem" data-chat-id="chat-ananya" data-display-name="Ananya" data-recipient-kind="individual"><span data-contact-name="Ananya" title="Ananya">Ananya</span></li>
          <li role="listitem" data-chat-id="chat-sathwika-a" data-display-name="Sathwika Sharma" data-recipient-kind="individual"><span data-contact-name="Sathwika Sharma" title="Sathwika Sharma">Sathwika Sharma</span></li>
        </ul>
      </aside>
      <main id="main">
        <header data-testid="conversation-header" data-chat-id="" data-chat-name="" data-recipient-kind="individual">
          <div id="activeChatNode" data-active-chat-id="" data-recipient-kind="individual">
            <span id="chatTitle" data-chat-title="true" title=""></span>
          </div>
        </header>
        <section id="messages"></section>
        <footer>
          <textarea id="wa-composer" data-testid="conversation-compose-box-input"></textarea>
          <button id="wa-send-btn" data-testid="compose-btn-send" aria-label="Send" type="button">Send</button>
        </footer>
      </main>
    </div>
    <script>
      const chats = {
        "chat-ananya": { name: "Ananya", kind: "individual", msgs: [] },
        "chat-sathwika-a": { name: "Sathwika Sharma", kind: "individual", msgs: [] },
      };
      let currentChat = "chat-sathwika-a";
      const header = document.querySelector('[data-testid="conversation-header"]');
      const activeNode = document.getElementById("activeChatNode");
      const titleEl = document.getElementById("chatTitle");
      const msgBox = document.getElementById("messages");
      const composer = document.getElementById("wa-composer");

      function renderChat() {
        const c = chats[currentChat];
        header.setAttribute("data-chat-id", currentChat);
        header.setAttribute("data-chat-name", c.name);
        header.setAttribute("data-recipient-kind", c.kind);
        activeNode.setAttribute("data-active-chat-id", currentChat);
        activeNode.setAttribute("data-recipient-kind", c.kind);
        titleEl.setAttribute("title", c.name);
        titleEl.textContent = c.name;
        msgBox.innerHTML = "";
        for (const text of c.msgs) {
          const row = document.createElement("div");
          row.className = "message-out";
          row.setAttribute("data-message-direction", "out");
          row.setAttribute("data-delivery-status", "sent");
          const txtSpan = document.createElement("span");
          txtSpan.className = "wa-msg-text";
          txtSpan.textContent = text;
          const icon = document.createElement("span");
          icon.className = "wa-check-sent";
          icon.setAttribute("data-icon", "msg-check");
          icon.textContent = "✓";
          row.appendChild(txtSpan);
          row.appendChild(icon);
          msgBox.appendChild(row);
        }
      }
      renderChat();
      for (const li of document.querySelectorAll('#pane-side [role="listitem"]')) {
        li.addEventListener("click", () => {
          const cid = li.getAttribute("data-chat-id");
          if (cid && chats[cid]) {
            currentChat = cid;
            renderChat();
          }
        });
      }
      document.getElementById("wa-send-btn").addEventListener("click", () => {
        const txt = composer.value.trim();
        if (!txt) return;
        chats[currentChat].msgs.push(txt);
        composer.value = "";
        renderChat();
      });
    </script>
  </body>
</html>`;
}

function median(vals) {
  const s = [...vals].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)] ?? 0;
}

async function samplePythonRssMb() {
  try {
    const { stdout } = await execFileAsync("powershell.exe", [
      "-NoProfile",
      "-Command",
      "(Get-Process python* -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum / 1MB",
    ]);
    return Math.round((Number(stdout.trim()) || 0) * 10) / 10;
  } catch {
    return 0;
  }
}

const profile = await mkdtemp(path.join(tmpdir(), "yashna-bench-m3-"));
const wavDir = await mkdtemp(path.join(tmpdir(), "yashna-bench-wav-"));
const wavFile = path.join(wavDir, "bench_msg.wav");
await synthesizeWav(wavFile, "Message Ananya saying hello from Yashna");
const wavB64 = (await readFile(wavFile)).toString("base64");

const server = createServer((req, res) => {
  res.writeHead(200, { "content-type": "text/html" });
  if ((req.url || "/").startsWith("/fg")) {
    res.end(
      "<html><head><title>Foreground Work</title></head><body>OK</body></html>",
    );
    return;
  }
  res.end(fixtureHtml());
}).listen(0, "127.0.0.1");
await once(server, "listening");
const origin = "http://127.0.0.1:" + server.address().port;

let app;
try {
  app = await electron.launch({
    args: [".", "--user-data-dir=" + profile],
    chromiumSandbox: true,
    env: { ...process.env, YASHNA_TEST_WINDOW_ISOLATED: "1" },
  });
  const shell = await app.firstWindow({ timeout: 20000 });
  const readyDeadline = Date.now() + 15000;
  while (Date.now() < readyDeadline) {
    const st = await shell
      .getByRole("status")
      .innerText()
      .catch(() => "");
    if (st.includes("Online")) break;
    await shell.waitForTimeout(200);
  }
  await shell.locator(".whatsapp-settings summary").click();
  await shell.getByLabel("Enable WhatsApp integration").check();

  // Open fixture in Tab 1, Foreground Work in Tab 2
  const address = shell.getByRole("textbox", { name: "Address" });
  await address.fill(origin + "/");
  await shell.getByRole("button", { name: "Go", exact: true }).click();
  const waitFix = Date.now() + 5000;
  while (Date.now() < waitFix) {
    const titles = await app.evaluate(({ webContents }) =>
      webContents.getAllWebContents().map((w) => w.getTitle()),
    );
    if (titles.includes("WhatsApp Acceptance Fixture (Local Test Only)")) break;
    await shell.waitForTimeout(100);
  }
  await shell.getByRole("button", { name: "New tab" }).click();
  await shell.waitForTimeout(250);
  await address.fill(origin + "/fg");
  await shell.getByRole("button", { name: "Go", exact: true }).click();
  await shell.waitForTimeout(400);

  // 1. Voice transcription benchmark (1 cold + 2 warm Faster-Whisper base.en INT8)
  const sttLatencies = [];
  for (let i = 0; i < 3; i++) {
    const t0 = performance.now();
    const res = await shell.evaluate(async (b64) => {
      return window.yashna.transcribeVoice({
        audio_base64: b64,
        format: "wav",
        sample_rate: 16000,
        channels: 1,
      });
    }, wavB64);
    const dt = performance.now() - t0;
    if (!res.ok) throw Error("STT benchmark failed: " + res.error_message);
    sttLatencies.push(Math.round(dt));
  }

  // Prime Chromium CPU meters before running background messaging passes
  await app.evaluate(({ app }) => app.getAppMetrics());
  const pyBefore = await execFileAsync("powershell.exe", [
    "-NoProfile",
    "-Command",
    "((Get-Process python* -ErrorAction SilentlyContinue | Measure-Object CPU -Sum).Sum) -as [double]",
  ])
    .then((r) => Number(r.stdout.trim()) || 0)
    .catch(() => 0);

  // 2. End-to-end messaging benchmarks in background fixture tab (excluding approval wait)
  const cmdBox = shell.getByRole("textbox", { name: "Assistant command" });
  const runBtn = shell.getByRole("button", { name: "Run", exact: true });
  const wallBgT0 = performance.now();
  const runs = [];
  for (let i = 1; i <= 3; i++) {
    await cmdBox.fill(`Message Ananya saying benchmark run ${i}`);
    const tProp0 = performance.now();
    await runBtn.click();
    await shell
      .locator(".assistant-message-proposal")
      .waitFor({ state: "visible", timeout: 15000 });
    const propWallMs = Math.round(performance.now() - tProp0);

    const tDisp0 = performance.now();
    await shell
      .locator(".assistant-message-proposal")
      .getByRole("button", { name: "Approve & Send", exact: true })
      .click();
    while (true) {
      const meta = await shell
        .locator(".assistant-meta")
        .innerText()
        .catch(() => "");
      if (meta.includes("COMPLETED")) break;
      await shell.waitForTimeout(50);
    }
    const dispWallMs = Math.round(performance.now() - tDisp0);
    const timingText = await shell
      .locator(".assistant-metrics")
      .innerText()
      .catch(() => "");
    const stepText = await shell
      .locator(".assistant-steps")
      .innerText()
      .catch(() => "");
    runs.push({
      run: i,
      proposal_creation_wall_ms: propWallMs,
      approve_to_verified_wall_ms: dispWallMs,
      total_excluding_wait_ms: propWallMs + dispWallMs,
      reported_timing: timingText,
      reported_steps: stepText,
    });
  }
  const wallBgDtSec = Math.max(0.05, (performance.now() - wallBgT0) / 1000);
  const pyAfter = await execFileAsync("powershell.exe", [
    "-NoProfile",
    "-Command",
    "((Get-Process python* -ErrorAction SilentlyContinue | Measure-Object CPU -Sum).Sum) -as [double]",
  ])
    .then((r) => Number(r.stdout.trim()) || 0)
    .catch(() => 0);
  const pythonAvgCpuPct =
    Math.round(((pyAfter - pyBefore) / wallBgDtSec) * 1000) / 10;

  // 3. Process memory & CPU telemetry
  const electronMetrics = await app.evaluate(({ app }) =>
    app.getAppMetrics().map((m) => ({
      type: m.type,
      rss_mb: Math.round((m.memory.workingSetSize / 1024) * 10) / 10,
      cpu_pct: Math.round((m.cpu.percentCPUUsage || 0) * 10) / 10,
    })),
  );
  const electronTotalMb =
    Math.round(electronMetrics.reduce((s, m) => s + m.rss_mb, 0) * 10) / 10;
  const pythonRssMb = await samplePythonRssMb();

  const summary = {
    stt_faster_whisper_cold_ms: sttLatencies[0],
    stt_faster_whisper_warm_ms: sttLatencies.slice(1),
    stt_warm_median_ms: median(sttLatencies.slice(1)),
    proposal_wall_median_ms: median(
      runs.map((r) => r.proposal_creation_wall_ms),
    ),
    approve_to_verified_median_ms: median(
      runs.map((r) => r.approve_to_verified_wall_ms),
    ),
    total_excluding_wait_median_ms: median(
      runs.map((r) => r.total_excluding_wait_ms),
    ),
    electron_total_working_set_mb: electronTotalMb,
    electron_total_cpu_pct:
      Math.round(electronMetrics.reduce((s, m) => s + m.cpu_pct, 0) * 10) / 10,
    python_backend_working_set_mb: pythonRssMb,
    python_avg_cpu_pct: pythonAvgCpuPct,
    electron_process_breakdown: electronMetrics,
    runs,
  };
  console.log(JSON.stringify(summary, null, 2));
} finally {
  await app?.close();
  server.close();
  await rm(profile, { recursive: true, force: true, maxRetries: 5 });
  await rm(wavDir, { recursive: true, force: true, maxRetries: 5 });
}
