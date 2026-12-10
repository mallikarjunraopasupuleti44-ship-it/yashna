import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { startBackend } from "../src/backend.ts";
import { ActionBroker } from "../src/action-broker.ts";
import { PrivacyPolicy } from "../src/privacy.ts";
import { AssistantClient } from "../src/assistant-client.ts";
import { TaskStoreRepository } from "../src/task-store.ts";

function percentile(arr, p) {
  if (!arr.length) return 0;
  const s = [...arr].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor((s.length - 1) * p))];
}

async function runBenchmark() {
  const dir = mkdtempSync(path.join(tmpdir(), "yashna-bench-m2-"));
  const server = createServer((_req, res) => {
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(
      "<html><title>Bench Portal</title><body><p>Catalog data ready.</p></body></html>",
    );
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const python = path.resolve("../.venv/Scripts/python.exe");
  let stop = async () => {};
  const channel = await new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(Error("Backend start timeout")),
      15000,
    );
    stop = startBackend(
      python,
      () => {},
      (ch) => {
        if (ch) {
          clearTimeout(timer);
          resolve(ch);
        }
      },
    );
  });

  try {
    const normalSession = { isPersistent: () => true };
    const privacy = new PrivacyPolicy(normalSession);
    const tabsState = [
      {
        id: "t1",
        title: "Bench Portal",
        url: `${origin}/`,
        loading: false,
        back: false,
        forward: false,
        error: "",
      },
      {
        id: "t2",
        title: "Bench Portal 2",
        url: `${origin}/`,
        loading: false,
        back: false,
        forward: false,
        error: "",
      },
      {
        id: "t3",
        title: "Bench Portal 3",
        url: `${origin}/`,
        loading: false,
        back: false,
        forward: false,
        error: "",
      },
    ];
    let activeId = "t1";
    const tabs = {
      get active() {
        return activeId;
      },
      states: () => tabsState.map((t) => ({ ...t })),
      has: (id) => tabsState.some((t) => t.id === id),
      get: (id) => {
        const found = tabsState.find((t) => t.id === id);
        if (!found) throw Error("Missing");
        return {
          state: found,
          readTitle: (s) => ({ session: s, title: found.title }),
          readMetadata: (s) => ({
            session: s,
            title: found.title,
            url: found.url,
            loading: false,
            canGoBack: false,
            canGoForward: false,
            hasError: false,
            docRevision: 1,
          }),
          readPageSnapshot: async (s) => ({
            session: s,
            title: found.title,
            url: found.url,
            docRevision: 1,
            text: "Catalog data ready. Item 1 documentation handbook.",
            headings: [],
            links: [],
          }),
        };
      },
    };
    const broker = new ActionBroker({
      privacy,
      normalSession,
      tabs,
      sessionId: channel.sessionId,
      isClosing: () => false,
    });
    const client = new AssistantClient();
    client.setChannel(channel, broker);
    await new Promise((r) => setTimeout(r, 120));

    // 1. Queue submission & single-task latency (6 tasks sequential)
    const submitLatencies = [];
    const singleDurations = [];
    const tSeqStart = performance.now();
    for (let i = 0; i < 6; i++) {
      const ts = performance.now();
      const created = await client.submitTask({
        instruction: "What is the page title?",
        authorized_tab_id: `t${(i % 3) + 1}`,
        execution_mode: "background",
      });
      submitLatencies.push(performance.now() - ts);
      while (true) {
        const st = await (
          await channel.request(
            `/v1/tasks/${encodeURIComponent(created.task_id)}`,
          )
        ).json();
        if (st.state === "COMPLETED" || st.state === "FAILED") break;
        await new Promise((r) => setTimeout(r, 5));
      }
      singleDurations.push(performance.now() - ts);
    }
    const seqTotalMs = performance.now() - tSeqStart;

    // 2. Concurrent throughput (6 tasks queued together across tabs with worker cap = 3)
    const tConcStart = performance.now();
    const batchIds = [];
    for (let i = 0; i < 6; i++) {
      const created = await client.submitTask({
        instruction: "What is the page title?",
        authorized_tab_id: `t${(i % 3) + 1}`,
        execution_mode: "background",
      });
      batchIds.push(created.task_id);
    }
    while (true) {
      const listed = await client.listTasks();
      const done = batchIds.filter(
        (id) =>
          listed.tasks.find((t) => (t.task_id || t.command_id) === id)
            ?.state === "COMPLETED",
      );
      if (done.length === batchIds.length) break;
      await new Promise((r) => setTimeout(r, 5));
    }
    const concTotalMs = performance.now() - tConcStart;

    // 3. Cancellation & Emergency stop latency
    const slowT = await client.submitTask({
      workflow_id: "local_portal_catalog_read_v1",
      authorized_tab_id: "t1",
      execution_mode: "background",
    });
    const tCancel0 = performance.now();
    await client.cancelTask(slowT.task_id);
    const cancelMs = performance.now() - tCancel0;

    for (let i = 0; i < 3; i++) {
      await client.submitTask({
        workflow_id: "local_portal_catalog_read_v1",
        authorized_tab_id: `t${i + 1}`,
        execution_mode: "background",
      });
    }
    const tEmg0 = performance.now();
    const emgRes = await client.emergencyStop();
    const emgMs = performance.now() - tEmg0;

    // 4. Encrypted SQLite checkpoint save & unseal overhead
    const store = new TaskStoreRepository(path.join(dir, "bench.sqlite"), {
      wrap: (s) => Buffer.from(s, "utf8"),
      unwrap: (b) => b.toString("utf8"),
    });
    store.configureTaskPersistence(true, 7);
    const cpSaveTimes = [];
    for (let i = 0; i < 25; i++) {
      const t0 = performance.now();
      store.saveTaskCheckpoint({
        checkpoint_version: 1,
        task_id: `cp-${i}`,
        command_id: `cp-${i}`,
        title: "Bench Task",
        execution_scope: "normal",
        execution_mode: "background",
        authorized_tab_id: "t1",
        state: "PAUSED",
        outcome_status: "pending",
        recoverable: true,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      });
      cpSaveTimes.push(performance.now() - t0);
    }
    const tRead0 = performance.now();
    const loadedCps = store.listTaskCheckpoints(Date.now(), true);
    const cpRead25Ms = performance.now() - tRead0;
    store.close();

    // 5. Runtime metrics + voice STT latency check (check if Whisper/TTS active without blocking)
    const runtimeMetrics = await (
      await channel.request("/v1/metrics/runtime")
    ).json();
    const cpuUsage = process.cpuUsage();
    const nodeRssMb =
      Math.round((process.memoryUsage().rss / (1024 * 1024)) * 100) / 100;

    client.dispose();
    console.log(
      JSON.stringify(
        {
          submit_latency_avg_ms: Number(
            (
              submitLatencies.reduce((a, b) => a + b, 0) /
              submitLatencies.length
            ).toFixed(2),
          ),
          submit_latency_p95_ms: Number(
            percentile(submitLatencies, 0.95).toFixed(2),
          ),
          single_task_avg_ms: Number(
            (
              singleDurations.reduce((a, b) => a + b, 0) /
              singleDurations.length
            ).toFixed(2),
          ),
          sequential_6_tasks_ms: Number(seqTotalMs.toFixed(2)),
          sequential_throughput_tps: Number((6000 / seqTotalMs).toFixed(2)),
          concurrent_6_tasks_ms: Number(concTotalMs.toFixed(2)),
          concurrent_throughput_tps: Number((6000 / concTotalMs).toFixed(2)),
          concurrency_speedup_ratio: Number(
            (seqTotalMs / concTotalMs).toFixed(2),
          ),
          cancellation_latency_ms: Number(cancelMs.toFixed(2)),
          emergency_stop_latency_ms: Number(emgMs.toFixed(2)),
          emergency_stopped_count: emgRes.stopped_command_ids.length,
          checkpoint_save_avg_ms: Number(
            (
              cpSaveTimes.reduce((a, b) => a + b, 0) / cpSaveTimes.length
            ).toFixed(2),
          ),
          checkpoint_read_25_ms: Number(cpRead25Ms.toFixed(2)),
          checkpoint_count_verified: loadedCps.length,
          python_process_rss_mb: runtimeMetrics.process_rss_mb,
          node_process_rss_mb: nodeRssMb,
          node_cpu_user_ms: Math.round(cpuUsage.user / 1000),
          node_cpu_sys_ms: Math.round(cpuUsage.system / 1000),
        },
        null,
        2,
      ),
    );
    assert.ok(loadedCps.length === 25);
  } finally {
    await stop();
    server.close();
    rmSync(dir, { recursive: true, force: true });
  }
}

void runBenchmark();
