import { mkdtemp, rm, stat } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { MemoryStoreRepository } from "../src/memory-store.ts";

const protector = {
  wrap: (s) =>
    Buffer.from(`v1:${Buffer.from(s, "utf8").toString("base64")}`, "utf8"),
  unwrap: (b) =>
    Buffer.from(Buffer.from(b).toString("utf8").slice(3), "base64").toString(
      "utf8",
    ),
};

async function benchScale(count) {
  const dir = await mkdtemp(
    path.join(os.tmpdir(), `yashna-mem-bench-${count}-`),
  );
  const dbPath = path.join(dir, "memory.sqlite");
  let store;
  let reopened;
  try {
    store = new MemoryStoreRepository(dbPath, protector);
    store.configureConsent({
      execution_scope: "normal",
      explicit_memory_enabled: true,
    });

    const createdIds = [];
    const tCreate0 = performance.now();
    for (let i = 0; i < count; i++) {
      const r = store.createRecord({
        executionScope: "normal",
        category: i % 4 === 0 ? "site_alias" : "preference",
        key: `preference:topic_${i}`,
        summary: `Remember preference number ${i} for project portal_${i % 50}`,
        value:
          i % 4 === 0 ? `https://127.0.0.1:41234/portal/${i}` : `option_${i}`,
      });
      createdIds.push(r.memory_id);
    }
    const createTotalMs = performance.now() - tCreate0;
    const sampleId = createdIds[1];

    const tUpd0 = performance.now();
    store.updateRecord({
      executionScope: "normal",
      memory_id: sampleId,
      expected_revision: 1,
      summary: `Updated preference for project portal_7`,
      value: "updated_option",
    });
    const updateMs = performance.now() - tUpd0;

    const delId = createdIds[createdIds.length - 1];
    const tDel0 = performance.now();
    store.deleteRecord(delId, { executionScope: "normal" });
    const deleteMs = performance.now() - tDel0;
    store.close();
    store = undefined;

    const dbStat = await stat(dbPath);

    const tReopen0 = performance.now();
    reopened = new MemoryStoreRepository(dbPath, protector);
    const loaded = reopened.listRecords({ executionScope: "normal" });
    const startupRecoveryMs = performance.now() - tReopen0;

    const tSearch0 = performance.now();
    let matches = 0;
    for (let q = 0; q < 10; q++) {
      const needle = "portal_7";
      const res = loaded.filter(
        (r) =>
          r.summary.toLowerCase().includes(needle) ||
          r.value.toLowerCase().includes(needle),
      );
      matches = res.length;
    }
    const searchAvgMs = (performance.now() - tSearch0) / 10;
    reopened.close();
    reopened = undefined;

    const rssMb = process.memoryUsage().rss / (1024 * 1024);
    console.log(
      JSON.stringify({
        scale: count,
        create_total_ms: Number(createTotalMs.toFixed(2)),
        create_per_record_ms: Number((createTotalMs / count).toFixed(3)),
        update_ms: Number(updateMs.toFixed(3)),
        delete_ms: Number(deleteMs.toFixed(3)),
        startup_recovery_ms: Number(startupRecoveryMs.toFixed(2)),
        search_avg_ms: Number(searchAvgMs.toFixed(3)),
        search_matches: matches,
        sqlite_bytes: dbStat.size,
        sqlite_mb: Number((dbStat.size / (1024 * 1024)).toFixed(3)),
        rss_mb: Number(rssMb.toFixed(1)),
      }),
    );
  } catch (err) {
    console.error("BENCH FAILED AT", count, err);
    throw err;
  } finally {
    store?.close();
    reopened?.close();
    await rm(dir, {
      recursive: true,
      force: true,
      maxRetries: 10,
      retryDelay: 50,
    });
  }
}

for (const n of [100, 1000, 10000]) {
  await benchScale(n);
}
