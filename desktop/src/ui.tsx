import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type {
  Snapshot,
  Action,
  TabCommand,
  TabState,
  AssistantCommandResult,
  LocalModelStatus,
} from "./contract";
const isPrivate = document.body.classList.contains("private");
const TERMINAL_STATES = new Set([
  "COMPLETED",
  "FAILED",
  "REJECTED",
  "TIMED_OUT",
  "CANCELLED",
]);
function Shell() {
  const [state, set] = useState<Snapshot>({
    tabs: [],
    active: "",
    backend: "Starting",
  });
  const [shellError, report] = useState("");
  useEffect(() => {
    let received = false;
    const off = window.yashna.listen((snapshot) => {
      received = true;
      set(snapshot);
    });
    window.yashna
      .state()
      .then((snapshot) => {
        if (!received) set(snapshot);
      })
      .catch(() => report("Browser controls unavailable."));
    return off;
  }, []);
  function command(name: TabCommand, id?: string) {
    report("");
    window.yashna
      .tab(name, id)
      .catch(() => report("Tab is no longer available."));
  }
  const active = state.tabs.find((tab) => tab.id === state.active);
  const index = state.tabs.findIndex((tab) => tab.id === state.active);
  return (
    <>
      <header>
        <strong>{isPrivate ? "YASHNA · Private" : "YASHNA"}</strong>
        <button
          onClick={() =>
            window.yashna
              .openPrivate()
              .catch(() => report("Private window unavailable."))
          }
        >
          New private window
        </button>
        <button
          onClick={() =>
            window.yashna
              .showDownloads()
              .catch(() => report("Downloads unavailable."))
          }
        >
          Downloads
        </button>
        {!isPrivate && (
          <button
            onClick={() =>
              window.yashna
                .showLibrary()
                .catch(() => report("Library unavailable."))
            }
          >
            History &amp; bookmarks
          </button>
        )}
        {state.workspaceIssue && (
          <span>Saved workspace unavailable · see Startup settings</span>
        )}
        {state.storageProblem && <span>Browser storage unavailable</span>}
        {!isPrivate && <span role="status">Backend · {state.backend}</span>}
      </header>
      <nav aria-label="Browser tabs">
        <div className="strip">
          {state.tabs.map((tab) => (
            <button
              key={tab.id}
              aria-pressed={tab.id === state.active}
              title={tab.title || tab.url || "Blank tab"}
              onClick={() => command("select", tab.id)}
            >
              {tab.loading ? "… " : ""}
              {tab.title || tab.url || "Blank tab"}
            </button>
          ))}
        </div>
        <button aria-label="New tab" onClick={() => command("create")}>
          +
        </button>
        <button
          aria-label="Move tab left"
          disabled={index <= 0}
          onClick={() => command("left", state.active)}
        >
          ‹
        </button>
        <button
          aria-label="Move tab right"
          disabled={index < 0 || index === state.tabs.length - 1}
          onClick={() => command("right", state.active)}
        >
          ›
        </button>
        <button
          aria-label="Close tab"
          disabled={!active}
          onClick={() => command("close", state.active)}
        >
          ×
        </button>
      </nav>
      {active ? (
        <Toolbar
          key={active.id}
          state={active}
          backend={state.backend}
          assistantReady={Boolean(state.assistantReady)}
          localModel={state.localModel}
          assistant={state.assistant ?? null}
          shellError={shellError}
        />
      ) : (
        <p role="alert">{shellError}</p>
      )}
    </>
  );
}
function Toolbar({
  state,
  backend,
  assistantReady,
  localModel,
  assistant,
  shellError,
}: {
  state: TabState;
  backend: string;
  assistantReady: boolean;
  localModel?: LocalModelStatus;
  assistant: AssistantCommandResult | null;
  shellError: string;
}) {
  const [address, edit] = useState(""),
    [issue, fail] = useState("");
  useEffect(() => {
    edit(state.url === "about:blank" ? "" : state.url);
  }, [state.url]);
  function act(name: Action) {
    fail("");
    window.yashna
      .action(state.id, name)
      .catch(() => fail("Browser action failed."));
  }
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          fail("");
          window.yashna
            .navigate(state.id, address)
            .catch(() =>
              fail("Unable to open this address. Use HTTP or HTTPS."),
            );
        }}
      >
        <button
          type="button"
          aria-label="Back"
          disabled={!state.back}
          onClick={() => act("back")}
        >
          ←
        </button>
        <button
          type="button"
          aria-label="Forward"
          disabled={!state.forward}
          onClick={() => act("forward")}
        >
          →
        </button>
        <button type="button" aria-label="Reload" onClick={() => act("reload")}>
          ↻
        </button>
        <input
          autoFocus
          aria-label="Address"
          placeholder="Enter a website address"
          value={address}
          onChange={(e) => edit(e.target.value)}
        />
        <button>Go</button>
      </form>
      <aside>
        {isPrivate ? (
          <>
            <h2>Private browsing</h2>
            <p>
              Tabs share logins only inside this window. Closing it clears this
              session. Saved files remain on your device. Websites and network
              operators can still see your activity.
            </p>
          </>
        ) : (
          <AssistantSidebar
            tabId={state.id}
            backend={backend}
            assistantReady={assistantReady}
            localModel={localModel}
            assistant={assistant}
          />
        )}
        <p role="alert">{state.error || issue || shellError}</p>
      </aside>
    </>
  );
}
function AssistantSidebar({
  tabId,
  backend,
  assistantReady,
  localModel,
  assistant,
}: {
  tabId: string;
  backend: string;
  assistantReady: boolean;
  localModel?: LocalModelStatus;
  assistant: AssistantCommandResult | null;
}) {
  const [instruction, setInstruction] = useState("");
  const [localResult, setLocalResult] = useState<AssistantCommandResult | null>(
    null,
  );
  const [assistantError, setAssistantError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [decidingProposalId, setDecidingProposalId] = useState<string | null>(
    null,
  );

  const displayed = assistant ?? localResult;
  const isRunning =
    submitting || (displayed ? !TERMINAL_STATES.has(displayed.state) : false);
  const awaitingApproval =
    displayed?.state === "AWAITING_APPROVAL" && Boolean(displayed.proposal);
  const deciding = Boolean(
    displayed?.proposal?.proposal_id &&
    decidingProposalId === displayed.proposal.proposal_id,
  );

  async function runCommand(e: React.FormEvent) {
    e.preventDefault();
    if (!instruction.trim() || !window.yashna.runAssistant) return;
    setAssistantError("");
    setSubmitting(true);
    try {
      const res = await window.yashna.runAssistant(instruction, tabId);
      setLocalResult(res);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Assistant command failed.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function approveActive() {
    if (
      !displayed?.command_id ||
      !displayed.proposal?.proposal_id ||
      !window.yashna.approveAssistant
    )
      return;
    const pid = displayed.proposal.proposal_id;
    setAssistantError("");
    setDecidingProposalId(pid);
    try {
      const res = await window.yashna.approveAssistant(
        displayed.command_id,
        pid,
      );
      setLocalResult(res);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to approve action.",
      );
    } finally {
      setDecidingProposalId((cur) => (cur === pid ? null : cur));
    }
  }

  async function rejectActive() {
    if (
      !displayed?.command_id ||
      !displayed.proposal?.proposal_id ||
      !window.yashna.rejectAssistant
    )
      return;
    const pid = displayed.proposal.proposal_id;
    setAssistantError("");
    setDecidingProposalId(pid);
    try {
      const res = await window.yashna.rejectAssistant(
        displayed.command_id,
        pid,
      );
      setLocalResult(res);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to reject action.",
      );
    } finally {
      setDecidingProposalId((cur) => (cur === pid ? null : cur));
    }
  }

  async function cancelActive() {
    if (!displayed?.command_id || !window.yashna.cancelAssistant) return;
    setAssistantError("");
    try {
      const res = await window.yashna.cancelAssistant(displayed.command_id);
      setLocalResult(res);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to cancel command.",
      );
    }
  }

  async function resetConversation() {
    if (!window.yashna.resetAssistant) return;
    setAssistantError("");
    try {
      await window.yashna.resetAssistant();
      setInstruction("");
      setLocalResult(null);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to reset conversation.",
      );
    }
  }

  const out =
    displayed?.output && typeof displayed.output === "object"
      ? (displayed.output as Record<string, unknown>)
      : null;

  const usesModel =
    displayed?.intent_source === "local_model" ||
    out?.summary_source === "local_model" ||
    Boolean(displayed?.model_name);

  return (
    <section aria-label="Assistant">
      <h2>Assistant</h2>
      <p className="assistant-status">
        {assistantReady
          ? localModel?.enabled
            ? `Authenticated channel ready · Local AI (${localModel.modelName || localModel.provider})`
            : "Authenticated channel ready · Deterministic mode"
          : backend === "Online"
            ? "Connecting channel…"
            : `Backend ${backend.toLowerCase()}`}
      </p>
      <form className="assistant-form" onSubmit={runCommand}>
        <input
          aria-label="Assistant command"
          placeholder="Ask or command e.g. Open example.org"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
        />
        <div className="assistant-actions">
          <button
            type="submit"
            disabled={!assistantReady || isRunning || !instruction.trim()}
          >
            Run
          </button>
          {isRunning && displayed?.command_id && (
            <button type="button" onClick={cancelActive}>
              Cancel
            </button>
          )}
          {!isRunning && window.yashna.resetAssistant && (
            <button type="button" onClick={resetConversation}>
              Reset
            </button>
          )}
        </div>
      </form>
      {assistantError && (
        <p className="assistant-error" data-assistant-error="true">
          {assistantError}
        </p>
      )}
      {displayed && (
        <div className="assistant-result" aria-live="polite">
          <p className="assistant-meta">
            State: <strong>{displayed.state}</strong>
            {displayed.capability ? ` · ${displayed.capability}` : ""}
            {typeof displayed.duration_ms === "number"
              ? ` · ${displayed.duration_ms} ms`
              : ""}
          </p>
          {displayed.intent_source && (
            <p className="assistant-source">
              {usesModel
                ? `Source: Local model (${displayed.model_name || String(out?.model_name || "ollama")})`
                : "Source: Deterministic fast path"}
            </p>
          )}
          {displayed.interpretation && (
            <p className="assistant-interpretation">
              Plan: {displayed.interpretation}
            </p>
          )}
          {awaitingApproval && displayed.proposal && (
            <div className="assistant-proposal" aria-label="Action proposal">
              <h3>Confirm browser action</h3>
              <p>
                <strong>Action:</strong> {displayed.proposal.action_label} (
                {displayed.proposal.capability})
              </p>
              <p>
                <strong>Target tab:</strong>{" "}
                {displayed.proposal.target_tab_title ||
                  displayed.proposal.target_tab_id}
              </p>
              <p>
                <strong>Destination:</strong> {displayed.proposal.destination}
              </p>
              <p>
                <strong>Expected effect:</strong>{" "}
                {displayed.proposal.expected_effect}
              </p>
              <p className="assistant-proposal-meta">
                Single-use · rev {displayed.proposal.document_revision}
              </p>
              <div className="assistant-actions">
                <button
                  type="button"
                  disabled={deciding}
                  onClick={approveActive}
                >
                  Approve
                </button>
                <button
                  type="button"
                  disabled={deciding}
                  onClick={rejectActive}
                >
                  Reject
                </button>
              </div>
            </div>
          )}
          {Array.isArray(displayed.steps) && displayed.steps.length > 0 && (
            <ul className="assistant-steps" aria-label="Plan steps">
              {displayed.steps.map((step) => (
                <li key={step.step_id}>
                  <span>{step.step_id}</span> · <span>{step.capability}</span> ·{" "}
                  <strong>{step.state}</strong>
                  {typeof step.duration_ms === "number"
                    ? ` (${step.duration_ms} ms)`
                    : ""}
                </li>
              ))}
            </ul>
          )}
          {out && <AssistantOutputView output={out} />}
          {displayed.error && (
            <p className="assistant-error" data-assistant-error="true">
              {displayed.error.message}
            </p>
          )}
          {displayed.clarification && (
            <p className="assistant-clarification">
              Clarification: {displayed.clarification}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
function AssistantOutputView({ output }: { output: Record<string, unknown> }) {
  const stepOutputs =
    output.step_outputs && typeof output.step_outputs === "object"
      ? Object.values(
          output.step_outputs as Record<string, Record<string, unknown>>,
        )
      : [output];

  return (
    <div className="assistant-output">
      {stepOutputs.map((item, idx) => {
        if (!item || typeof item !== "object") return null;
        return (
          <div key={idx} className="assistant-output-block">
            {"action" in item &&
              item.action === "reset" &&
              "message" in item && (
                <p>
                  Session: <span>{String(item.message ?? "")}</span>
                </p>
              )}
            {"verified" in item && "sanitized_final_url" in item && (
              <div>
                <p>
                  Verified ({String(item.action ?? "action")}):{" "}
                  <span>
                    {String(item.sanitized_final_url || "(Blank page)")}
                  </span>
                </p>
                <p>
                  Title (untrusted):{" "}
                  <span>{String(item.title || "(Untitled)")}</span>
                </p>
                {Boolean(item.redirected) && (
                  <p>
                    Note: Destination redirected to a verified HTTP(S) page.
                  </p>
                )}
              </div>
            )}
            {"verified" in item && "target_tab_id" in item && (
              <div>
                <p>
                  Switched to tab:{" "}
                  <span>
                    {String(item.target_title || item.target_tab_id || "")}
                  </span>
                </p>
                <p>
                  URL (untrusted):{" "}
                  <span>{String(item.sanitized_url || "(Blank tab)")}</span>
                </p>
              </div>
            )}
            {"title" in item &&
              !("summary" in item) &&
              !("loading" in item) &&
              !("text" in item) &&
              !("verified" in item) && (
                <p>
                  Page title (untrusted):{" "}
                  <span>
                    {item.is_blank
                      ? "(Blank page — no title)"
                      : String(item.title ?? "")}
                  </span>
                </p>
              )}
            {"sanitized_url" in item &&
              !("text" in item) &&
              !("summary" in item) &&
              !("loading" in item) &&
              !("verified" in item) && (
                <p>
                  URL (untrusted):{" "}
                  <span>
                    {item.is_blank
                      ? "(Blank tab)"
                      : String(item.sanitized_url ?? "")}
                  </span>
                </p>
              )}
            {"text" in item && (
              <p>
                Visible text ({String(item.char_count ?? 0)} chars, untrusted):{" "}
                <span>{String(item.text || "(Empty page)")}</span>
              </p>
            )}
            {"loading" in item && (
              <p>
                Metadata (untrusted):{" "}
                <span>
                  {String(item.title || "(Untitled)")} ·{" "}
                  {String(item.sanitized_url || "(Blank)")} ·{" "}
                  {item.loading ? "loading" : "idle"} · back:{" "}
                  {item.can_go_back ? "yes" : "no"} · forward:{" "}
                  {item.can_go_forward ? "yes" : "no"}
                </span>
              </p>
            )}
            {"headings" in item && Array.isArray(item.headings) && (
              <div>
                <p>Headings ({item.headings.length}, untrusted):</p>
                <ul>
                  {(item.headings as { level?: number; text?: string }[])
                    .slice(0, 8)
                    .map((h, i) => (
                      <li key={i}>
                        H{h.level}: {h.text}
                      </li>
                    ))}
                </ul>
              </div>
            )}
            {"links" in item && Array.isArray(item.links) && (
              <div>
                <p>Links ({item.links.length}, untrusted):</p>
                <ul>
                  {(item.links as { text?: string; sanitized_url?: string }[])
                    .slice(0, 8)
                    .map((l, i) => (
                      <li key={i}>
                        {l.text || "(Link)"} → {l.sanitized_url}
                      </li>
                    ))}
                </ul>
              </div>
            )}
            {"summary" in item && (
              <div>
                <p>
                  Summary ({String(item.summary_source || "deterministic")},
                  untrusted): <span>{String(item.summary ?? "")}</span>
                </p>
                {Array.isArray(item.key_points) &&
                  item.key_points.length > 0 && (
                    <ul>
                      {(item.key_points as string[]).map((pt, i) => (
                        <li key={i}>{pt}</li>
                      ))}
                    </ul>
                  )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<Shell />);
