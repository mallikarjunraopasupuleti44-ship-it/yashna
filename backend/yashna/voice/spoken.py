"""Safe, bounded natural English speech formatting for command coordinator outcomes."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from .models import sanitize_transcript_text

_FIRST_SENTENCES_RE = re.compile(r"([^.!?]+[.!?])")


def _clean_host(url: str) -> str:
    if not url:
        return "this page"
    parsed = urlparse(url)
    return parsed.hostname or url[:60]


def _truncate_sentences(text: str, max_chars: int = 320) -> str:
    cleaned = sanitize_transcript_text(text, max_len=max_chars * 2)
    if len(cleaned) <= max_chars:
        return cleaned
    parts = _FIRST_SENTENCES_RE.findall(cleaned)
    out = ""
    for part in parts:
        candidate = f"{out} {part}".strip() if out else part.strip()
        if len(candidate) > max_chars:
            break
        out = candidate
    if out:
        return out
    return cleaned[:max_chars].rsplit(" ", 1)[0].strip() + "."


def format_spoken_command_response(result: dict[str, Any]) -> str:
    """Convert a structured CommandResult snapshot into safe, speakable text."""
    state = str(result.get("state", ""))
    clarification = result.get("clarification")
    if isinstance(clarification, str) and clarification.strip():
        return sanitize_transcript_text(clarification, 280)

    if state == "AWAITING_APPROVAL":
        if isinstance(result.get("message_proposal"), dict):
            return "Please confirm the recipient and message."
        if isinstance(result.get("memory_proposal"), dict):
            mp = result["memory_proposal"]
            op = str(mp.get("operation") or "create")
            summary = sanitize_transcript_text(str(mp.get("summary") or ""), 140)
            if op == "clear":
                return "Please confirm if you want to permanently clear all saved memories."
            if op == "delete":
                return f"Please confirm removing the saved memory: {summary}."
            if op == "update":
                return f"Please confirm updating your saved memory to: {summary}."
            return f"You asked me to remember: {summary}. Please confirm in the panel to save it."
        prop = result.get("proposal")
        if isinstance(prop, dict):
            steps = prop.get("approved_steps")
            label = sanitize_transcript_text(
                str(prop.get("action_label") or "action"), 80
            )
            dest = str(prop.get("destination") or "")
            host = (
                _clean_host(dest)
                if dest.startswith("http")
                else sanitize_transcript_text(dest, 80)
            )
            if isinstance(steps, list) and len(steps) > 1:
                return (
                    f"Ready to perform {len(steps)} actions on {host}. "
                    "Please review and click Approve in the panel to proceed, or Reject to cancel."
                )
            return (
                f"Ready to {label.lower()} targeting {host}. "
                "Please click Approve in the assistant panel to proceed, or Reject to cancel."
            )
        return "Action confirmation required. Click Approve or Reject in the panel."

    if state == "UNCERTAIN":
        if result.get("capability") == "whatsapp.send_message" or isinstance(
            result.get("message_proposal"), dict
        ):
            return "I couldn't verify whether the message was sent. I won't retry automatically."
        err = result.get("error")
        if isinstance(err, dict) and err.get("message"):
            return sanitize_transcript_text(
                f"Outcome uncertain and stopped safely. {err['message']}", 240
            )
        return "Action outcome is uncertain and was stopped safely. Please inspect the page before retrying."

    if state == "CANCELLED":
        return "Okay, the task was cancelled."

    if state == "TIMED_OUT":
        return "That command timed out before completing."

    if state in {"FAILED", "REJECTED"}:
        err = result.get("error")
        if isinstance(err, dict) and err.get("message"):
            return sanitize_transcript_text(str(err["message"]), 240)
        return "I could not complete that request."

    if state == "COMPLETED":
        output = result.get("output")
        if not isinstance(output, dict):
            return "Done."
        item = output
        if isinstance(output.get("step_outputs"), dict) and output["step_outputs"]:
            last_key = list(output["step_outputs"].keys())[-1]
            candidate = output["step_outputs"][last_key]
            if isinstance(candidate, dict):
                item = candidate

        if item.get("action") in {
            "reset",
            "cancel",
            "list_tasks",
            "pause",
            "resume",
            "memory_consent",
        } and item.get("message"):
            return sanitize_transcript_text(str(item["message"]), 200)

        if item.get("source") == "personal_memory":
            op = str(item.get("operation") or "")
            if op == "create":
                return "I've saved your preference."
            if op == "update":
                return "I've updated your saved memory."
            if op == "delete":
                return "I've removed that saved memory."
            if op == "clear":
                return "I've cleared all saved personal memories."
            if "records" in item or "items" in item:
                cnt = int(
                    item.get("total_count")
                    or item.get("total_matches")
                    or len(item.get("records") or item.get("items") or [])
                )
                if cnt == 0:
                    return "I don't have any matching saved memories yet."
                msg = sanitize_transcript_text(str(item.get("summary") or ""), 240)
                return msg or f"Found {cnt} saved memory item{'s' if cnt != 1 else ''}."

        if item.get("verified_recipient_name") and item.get("message_observed"):
            recipient = sanitize_transcript_text(
                str(item["verified_recipient_name"]), 80
            )
            return f"Your message was sent to {recipient}."

        if (
            item.get("page_state")
            in {
                "ready",
                "qr_login_required",
                "expired",
                "layout_changed",
                "not_whatsapp",
            }
            and "elements" not in item
        ):
            pstate = str(item.get("page_state") or "")
            if pstate == "qr_login_required" or item.get("login_state") == "logged_out":
                return "WhatsApp is not logged in. Please sign in."
            if pstate == "expired" or item.get("login_state") == "expired":
                return "WhatsApp session expired. Please reconnect manually."
            if pstate == "ready":
                return "WhatsApp is logged in and ready."
            return "WhatsApp session status checked."

        if "summary" in item and isinstance(item["summary"], str):
            return f"Here is the summary. {_truncate_sentences(item['summary'], 320)}"

        if (
            item.get("verified") is True
            and "elements" not in item
            and "query" not in item
            and "sanitized_final_url" not in item
            and "target_tab_id" not in item
        ):
            act = str(item.get("action") or "action")
            el_name = sanitize_transcript_text(str(item.get("element_name") or ""), 80)
            detail = sanitize_transcript_text(
                str(item.get("observed_detail") or ""), 140
            )
            if detail:
                return detail if detail.endswith(".") else f"{detail}."
            if el_name:
                return f"Completed {act} on {el_name}."
            return f"Completed {act}."

        if "elements" in item and isinstance(item["elements"], list):
            el_cnt = len(item["elements"])
            h_cnt = len(item.get("headings") or [])
            page_state = sanitize_transcript_text(
                str(item.get("page_state") or "page"), 60
            )
            return f"Inspected {page_state}: found {el_cnt} visible controls and {h_cnt} headings."

        if "found" in item and "waited_ms" in item:
            label = sanitize_transcript_text(
                str(item.get("matched_label") or item.get("query") or "condition"), 80
            )
            return f"Verified '{label}' appeared after {int(item.get('waited_ms') or 0)} milliseconds."

        if item.get("verified") is True:
            if "target_tab_id" in item:
                title = sanitize_transcript_text(
                    str(item.get("target_title") or "tab"), 90
                )
                return f"Switched to {title}."
            action = str(item.get("action") or "action")
            title = sanitize_transcript_text(str(item.get("title") or ""), 90)
            host = _clean_host(str(item.get("sanitized_final_url") or ""))
            label = title or host
            if action == "reload":
                return f"Reloaded {label}."
            if action == "go_back":
                return f"Went back to {label}."
            if action == "go_forward":
                return f"Went forward to {label}."
            if action == "open_new":
                return f"Opened {label} in a new tab."
            return f"Opened {label}."

        if "title" in item and "loading" not in item and "text" not in item:
            if item.get("is_blank"):
                return "This tab is currently blank."
            title = sanitize_transcript_text(
                str(item.get("title") or "untitled page"), 140
            )
            return f"The page title is {title}."

        if "sanitized_url" in item and "text" not in item and "loading" not in item:
            if item.get("is_blank"):
                return "This tab is blank."
            return f"The current website is {_clean_host(str(item['sanitized_url']))}."

        if "headings" in item or "links" in item:
            h_cnt = len(item.get("headings") or [])
            l_cnt = len(item.get("links") or [])
            return f"Found {h_cnt} headings and {l_cnt} visible links on this page."

        if "text" in item and isinstance(item["text"], str):
            count = int(item.get("char_count") or len(item["text"]))
            return f"Read {count} characters of visible page text. {_truncate_sentences(item['text'], 220)}"

        if "loading" in item:
            title = sanitize_transcript_text(
                str(item.get("title") or "current tab"), 90
            )
            return (
                f"Tab {title} is {'still loading' if item.get('loading') else 'ready'}."
            )

        return "Done."

    return ""
