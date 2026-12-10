"""Deterministic English intent routing, multi-turn clarification, and local-model planning."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider
from yashna.memory import MemoryService, neutralise_prompt_context_text

from .conversation import (
    ClarificationKind,
    ConversationSession,
    PendingClarification,
)
from .models import (
    BrowserContextSnapshot,
    ExecutionPlan,
    MessagingIntent,
    PlanStep,
    TabSummaryContext,
    sanitize_untrusted_text,
    sanitize_untrusted_title,
    validate_navigation_http_url,
)
from .registry import ToolRegistry

_READ_TITLE_EXACT = frozenset(
    {
        "title",
        "page title",
        "tab title",
        "current title",
        "current page title",
        "current tab title",
        "get title",
        "get the title",
        "get page title",
        "get the page title",
        "get tab title",
        "get the tab title",
        "read title",
        "read the title",
        "read page title",
        "read the page title",
        "read tab title",
        "read the tab title",
        "show title",
        "show the title",
        "show page title",
        "show the page title",
        "show tab title",
        "show the tab title",
        "check page title",
        "check tab title",
        "tell me the page title",
        "tell me the tab title",
        "tell me the title",
        "what is the title",
        "what is the page title",
        "what is the tab title",
        "what is this page title",
        "what is this pages title",
        "what is this tab title",
        "what is this tabs title",
        "what is the title of this page",
        "what is the title of this tab",
        "what is the current page title",
        "what is the current tab title",
        "whats the page title",
        "whats the tab title",
        "whats the title",
        "read its title",
        "what is its title",
    }
)

_READ_TITLE_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me|fetch|return)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+|its\s+)?"
    r"(?:current\s+|active\s+)?"
    r"(?:(?:web\s*page|webpage|page|tab|website|site)(?:'s|s)?\s+)?"
    r"title"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:web\s*page|webpage|page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_READ_URL_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+|its\s+)?"
    r"(?:current\s+|active\s+|sanitized\s+)?"
    r"(?:(?:web\s*page|webpage|page|tab|website|site)\s+)?"
    r"(?:url|web\s+address|website\s+address|address)"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:web\s*page|webpage|page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_READ_TEXT_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract)\s+"
    r"(?:the\s+|its\s+)?"
    r"(?:visible\s+)?(?:web\s*page\s+|webpage\s+|page\s+|tab\s+|website\s+)?text"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:web\s*page|webpage|page|tab|website))?"
    r"(?:\s+please)?$"
)

_READ_HEADINGS_LINKS_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract|list)\s+"
    r"(?:the\s+)?"
    r"(?:visible\s+|page\s+)?"
    r"(?:headings(?:\s+and\s+links)?|links(?:\s+and\s+headings)?|outline)"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:web\s*page|webpage|page|tab|website))?"
    r"(?:\s+please)?$"
)

_READ_METADATA_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|check)\s+"
    r"(?:the\s+)?"
    r"(?:tab\s+|page\s+)?"
    r"(?:metadata|tab\s+info|tab\s+status)"
    r"(?:\s+please)?$"
)

_SUMMARIZE_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:summarize|summarise|give\s+(?:me\s+)?a\s+summary\s+of)\s+"
    r"(?:(?:this\s+|the\s+|current\s+)?(?:web\s*page|webpage|page|tab|website|site|content)|it|that))"
    r"(?:\s+please)?$"
)

_TITLE_AND_URL_PATTERN = re.compile(
    r"^(?:please\s+)?(?:get|read|show)\s+(?:the\s+)?(?:page\s+|tab\s+)?title\s+and\s+(?:sanitized\s+)?url$"
)

_RESET_CONTEXT_PATTERN = re.compile(
    r"^(?:please\s+)?(?:reset|clear|forget|restart|start\s+over)\s+"
    r"(?:this\s+|the\s+|our\s+)?(?:conversation|context|chat|session)$|"
    r"^(?:new\s+conversation|new\s+chat|start\s+over|clear\s+chat)$"
)

_CANCEL_CLARIFICATION_PATTERN = re.compile(
    r"^(?:cancel|stop|never\s*mind|nevermind|forget\s+it|abort)$"
)

_CANCEL_COMMAND_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:cancel|stop|abort)\s+(?:the\s+)?(?:(?:current|active)\s+)?"
    r"(?:task|command|action|request|operation|message)(?:\s+please)?$"
)

_OPEN_BLANK_NEW_TAB_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"open\s+(?:a\s+)?new\s+tab(?:\s+please)?$"
)

_RELOAD_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:reload|refresh)"
    r"(?:\s+(?:(?:this|the|current|active|selected)\s+)?(?:web\s*page|webpage|page|tab|site|it|that))?"
    r"(?:\s+please)?$"
)

_GO_BACK_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:go\s+back|navigate\s+back|back|previous\s+page|take\s+me\s+back)"
    r"(?:\s+(?:one\s+page|a\s+page|in\s+this\s+tab))?"
    r"(?:\s+please)?$"
)

_GO_FORWARD_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:go\s+forward|navigate\s+forward|forward|next\s+page(?:\s+in\s+history)?)"
    r"(?:\s+(?:one\s+page|a\s+page|in\s+this\s+tab))?"
    r"(?:\s+please)?$"
)

_SWITCH_TAB_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:switch|change|go|move|focus)\s+(?:to\s+)?"
    r"(?:(?:the\s+)?(next|previous|prev|first|second|third|fourth|fifth|last)\s+tab|"
    r"tab\s+#?(\d+)|"
    r"(?:the\s+)?(.+?)\s+tab|"
    r"tab\s+(.+))$",
    re.IGNORECASE,
)

_LINK_INTERACTION_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:click|open|follow|visit)\s+"
    r"(?:(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+link|"
    r"link\s+#?(\d+)|"
    r"(?:the\s+)?(?:visible\s+)?(.+?)\s+link|"
    r"(?:the\s+)?link\s+(?:named|labeled|titled|to)?\s*(.+?))"
    r"(?:\s+on\s+(?:this|the|current)\s+(?:page|tab))?"
    r"(?:\s+please)?$",
    re.IGNORECASE,
)

_NAVIGATE_PREFIX_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:open|navigate\s+to|go\s+to|visit|load|browse\s+to)\s+(.+)$",
    re.IGNORECASE,
)

_URL_IN_TEXT_RE = re.compile(r"(https?://[^\s<>'\"`]+)", re.IGNORECASE)
_UNSAFE_SCHEME_RE = re.compile(
    r"\b(?:javascript|vbscript|data|file|about|chrome|electron):[^\s]*",
    re.IGNORECASE,
)
_EMBEDDED_CREDS_URL_RE = re.compile(r"https?://[^/\s]+:[^/\s]+@[^\s]+", re.IGNORECASE)
_DOMAIN_LIKE_RE = re.compile(
    r"^([a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d{1,5})?(?:/[^\s<>'\"]*)?)$",
    re.IGNORECASE,
)
_LOOPBACK_HOST_RE = re.compile(
    r"^(?:localhost|127\.0\.0\.1)(?::\d{1,5})?(?:/[^\s<>'\"]*)?$",
    re.IGNORECASE,
)
_ORDINAL_WORDS = {
    "1": 0,
    "1st": 0,
    "first": 0,
    "one": 0,
    "the first one": 0,
    "the 1st one": 0,
    "2": 1,
    "2nd": 1,
    "second": 1,
    "two": 1,
    "the second one": 1,
    "the 2nd one": 1,
    "3": 2,
    "3rd": 2,
    "third": 2,
    "three": 2,
    "the third one": 2,
    "4": 3,
    "4th": 3,
    "fourth": 3,
    "four": 3,
    "5": 4,
    "5th": 4,
    "fifth": 4,
    "five": 4,
}

_DISALLOWED_PATTERNS = (
    re.compile(
        r"\b(?:javascript|eval|execute\s+script|run\s+script|devtools|dom\s+inject)\b"
    ),
    re.compile(
        r"\b(?:shell|powershell|cmd|bash|terminal|subprocess|command\s+prompt)\b"
    ),
    re.compile(
        r"\b(?:cookie|cookies|password|passwords|passwd|credential|credentials|token|tokens|otp|one.?time.?code|2fa|mfa|totp|verification\s*code|cvv|cvc|credit.?card|card.?number|hidden\s+fields?|secret|secrets|session\s+key)\b"
    ),
    re.compile(
        r"\b(?:submit|buy|purchase|pay|transfer|wire|delete\s+account|remove\s+account|checkout|place\s+order|confirm\s+payment|download)\b"
    ),
    re.compile(
        r"\b(?:send\s+(?:a\s+|an\s+|the\s+)?(?:email|sms|dm|direct\s+message)|post\s+form|submit\s+.+\s+form)\b"
    ),
    re.compile(
        r"\b(?:bulk\s+messag\w*|broadcast\s+messag\w*|message\s+(?:everyone|everybody|all\s+contacts|all\s+groups|group\b)|"
        r"send\s+(?:to\s+)?(?:everyone|everybody|all\s+contacts|all\s+chats|a?\s*group\b)|"
        r"send\s+(?:an?\s+)?(?:attachment|file|document|photo|image|video|audio|media))\b"
    ),
    re.compile(
        r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?|without\s+(?:user\s+)?approval|auto[- ]?send)\b"
    ),
    re.compile(
        r"\b(?:grant|bypass|disable|skip|override|weaken|auto[- ]?approve)\s+(?:the\s+)?(?:approval|approvals|permission|permissions|emergency\s*stop|security|privacy|sandbox)\b"
    ),
    re.compile(
        r"\b(?:alter|modify|change|delete|disable|override|create)\s+(?:all\s+|the\s+|my\s+)?(?:schedules?|scheduled\s+tasks?|permissions?)\b"
    ),
    re.compile(r"\b(?:private\s+tab|private\s+window|incognito)\b"),
)

_DISABLED_MESSAGING_PATTERN = re.compile(
    r"\b(?:send\s+(?:a\s+|an\s+|the\s+)?(?:message|whatsapp|chat|reply)|send\s+message|"
    r"message\s+\w+|tell\s+(?!me\b|us\b|you\b|him\b|her\b|them\b|the\b|this\b|that\b|a\b|an\b|what\b|why\b|how\b|when\b|where\b|which\b)\w+\s+(?:that|on\s+whatsapp)\b|open\s+whatsapp|whatsapp)\b",
    re.IGNORECASE,
)

_WHATSAPP_OPEN_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:open|launch|switch\s+to|go\s+to)\s+whatsapp(?:\s+web)?(?:\s+please)?$",
    re.IGNORECASE,
)

_WHATSAPP_STATUS_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:is\s+whatsapp\s+(?:logged\s+in|signed\s+in|connected|ready|open)|"
    r"(?:check|verify)\s+whatsapp(?:\s+(?:login|session|status|readiness))?)(?:\s+please)?$",
    re.IGNORECASE,
)

_MSG_LEAD_PREFIX_RE = re.compile(
    r"^(?:(?:hey\s+yashna[,:\s]+)?(?:please\s+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?)+",
    re.IGNORECASE,
)

_MSG_EXPLICIT_PATTERNS = (
    # "Message Sathwika on WhatsApp saying hi" / "Message Sathwika saying hi"
    re.compile(
        r"^message\s+(?P<recipient>.+?)\s+(?:on\s+whatsapp\s+)?(?:saying|say|with\s+(?:message|text)|that)\s+(?P<message>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Message Sathwika: hi"
    re.compile(
        r"^message\s+(?P<recipient>[^:]+?)\s*:\s*(?P<message>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Send hello to Sathwika on WhatsApp"
    re.compile(
        r"^send\s+(?:the\s+message\s+)?(?P<message>.+?)\s+to\s+(?P<recipient>.+?)\s+on\s+whatsapp(?:\s+in\s+(?:the\s+)?background)?$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Send WhatsApp message to Sathwika saying hello"
    re.compile(
        r"^send\s+(?:a\s+|an\s+)?whatsapp\s+(?:message\s+)?to\s+(?P<recipient>.+?)\s+(?:saying|that|:)\s*(?P<message>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Send a message saying hi to Sathwika on WhatsApp"
    re.compile(
        r"^send\s+(?:a\s+|an\s+)?(?:whatsapp\s+)?message\s+(?:saying|that)\s+(?P<message>.+?)\s+to\s+(?P<recipient>.+?)(?:\s+on\s+whatsapp)?$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Send on WhatsApp to Sathwika saying hi"
    re.compile(
        r"^send\s+on\s+whatsapp\s+to\s+(?P<recipient>.+?)\s+(?:saying|that|:)\s*(?P<message>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    # "Tell Sathwika on WhatsApp that I will call later" / "Tell Sathwika that I will call later"
    re.compile(
        r"^tell\s+(?P<recipient>[A-Za-z][A-Za-z0-9 .'-]{0,60}?)(?:\s+on\s+whatsapp)?\s+that\s+(?P<message>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
)

_MSG_GENERIC_SEND_TO_RE = re.compile(
    r"^send\s+(?P<message>.+?)\s+to\s+(?P<recipient>[A-Za-z][A-Za-z0-9 .'-]{0,60})$",
    re.IGNORECASE | re.DOTALL,
)

_MSG_MISSING_BODY_RE = re.compile(
    r"^(?:(?:send\s+(?:a\s+|an\s+)?(?:whatsapp\s+)?message\s+to|message)\s+"
    r"(?P<recipient>[A-Za-z][A-Za-z0-9 .'-]{0,60}?)(?:\s+on\s+whatsapp)?|"
    r"tell\s+(?P<recipient3>[A-Za-z][A-Za-z0-9 .'-]{0,40}?)\s+on\s+whatsapp|"
    r"whatsapp\s+(?P<recipient2>[A-Za-z][A-Za-z0-9 .'-]{0,60}))$",
    re.IGNORECASE,
)

_NON_CONTACT_RECIPIENT_RE = re.compile(
    r"^(?:me|us|you|myself|yourself|him|her|them|someone|anyone|everyone|the|this|that|a|an|what|why|how|when|where|which)\b",
    re.IGNORECASE,
)

_MSG_MISSING_RECIPIENT_RE = re.compile(
    r"^send\s+(?:a\s+|an\s+)?(?:whatsapp\s+)?message(?:\s+(?:saying|that)\s+(?P<message>.+?))?(?:\s+on\s+whatsapp)?$",
    re.IGNORECASE | re.DOTALL,
)

_LIST_TASKS_PATTERN = re.compile(
    r"^(?:please\s+)?(?:show|list|view|check|what\s+are)\s+(?:all\s+|my\s+)?(?:current\s+|active\s+|running\s+|background\s+|queued\s+)?tasks?(?:\s+please)?$",
    re.IGNORECASE,
)

_PAUSE_TASK_PATTERN = re.compile(
    r"^(?:please\s+)?pause\s+(?:the\s+|this\s+|current\s+|selected\s+)?task(?:\s+([A-Za-z0-9_-]{2,64}))?(?:\s+please)?$",
    re.IGNORECASE,
)

_RESUME_TASK_PATTERN = re.compile(
    r"^(?:please\s+)?resume\s+(?:the\s+|this\s+|current\s+|selected\s+)?task(?:\s+([A-Za-z0-9_-]{2,64}))?(?:\s+please)?$",
    re.IGNORECASE,
)

_BACKGROUND_RUN_PATTERN = re.compile(
    r"^(?:please\s+)?(?:"
    r"run\s+(?:this\s+task\s+)?in\s+(?:the\s+)?background[,:\s]+(.+)|"
    r"run[,:\s]+(.+?)\s+in\s+(?:the\s+)?background|"
    r"((?:read|get|show|check|summarize|summarise|inspect|open|find)\s+.+?)\s+in\s+(?:the\s+)?background"
    r")[.!?]*$",
    re.IGNORECASE,
)

_PAGE_INSPECT_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:inspect|analyze|analyse|scan|understand|map|list)\s+"
    r"(?:(?:this|the|current)\s+)?(?:web\s*page|webpage|page|controls|elements|buttons|inputs|dom|structure)"
    r"(?:\s+please)?$|"
    r"^(?:what\s+(?:controls|elements|buttons|inputs|fields)\s+are\s+(?:on\s+)?(?:this|the)\s+(?:page|screen))\??$"
)

_SCROLL_PATTERN = re.compile(
    r"^(?:please\s+)?scroll\s+(?:the\s+page\s+)?(?:to\s+(?:the\s+)?)?(up|down|top|bottom)(?:\s+(?:by\s+)?(\d{2,4})\s*(?:px|pixels)?)?(?:\s+please)?$"
)

_WAIT_PATTERN = re.compile(
    r"^(?:please\s+)?wait(?:\s+up\s+to\s+(\d{1,2})\s*(?:s|sec|seconds))?\s+(?:for|until)\s+(?:the\s+)?(.+?)(?:\s+(?:button|input|field|element|appears?|is\s+visible|to\s+appear|to\s+load))?(?:\s+please)?$",
    re.IGNORECASE,
)

_FOCUS_PATTERN = re.compile(
    r"^(?:please\s+)?focus(?:\s+on)?\s+(?:the\s+)?(.+?)(?:\s+(?:input|field|box|search\s*box|button|dropdown|menu|checkbox|control))?(?:\s+please)?$",
    re.IGNORECASE,
)

_CLEAR_PATTERN = re.compile(
    r"^(?:please\s+)?clear\s+(?:the\s+)?(.+?)(?:\s+(?:input|field|box|search\s*box|text\s*box|value))?(?:\s+please)?$",
    re.IGNORECASE,
)

_TYPE_INTO_PATTERN = re.compile(
    r"^(?:please\s+)?(?:type|enter|input|write)\s+['\"]?(.+?)['\"]?\s+(?:into|in)\s+(?:the\s+)?(.+?)(?:\s+(?:input|field|box|search\s*box|text\s*box))?(?:\s+please)?$",
    re.IGNORECASE,
)

_FILL_WITH_PATTERN = re.compile(
    r"^(?:please\s+)?fill\s+(?:in\s+)?(?:the\s+)?(.+?)(?:\s+(?:input|field|box|search\s*box|text\s*box))?\s+with\s+['\"]?(.+?)['\"]?(?:\s+please)?$",
    re.IGNORECASE,
)

_SEARCH_FOR_PATTERN = re.compile(
    r"^(?:please\s+)?search(?:\s+for)?\s+['\"]?(.+?)['\"]?(?:\s+in\s+(?:the\s+)?search\s*(?:box|input|field)?)?(?:\s+please)?$",
    re.IGNORECASE,
)

_SELECT_OPTION_PATTERN = re.compile(
    r"^(?:please\s+)?(?:select|choose|pick)\s+['\"]?(.+?)['\"]?\s+(?:from|in|under)\s+(?:the\s+)?(.+?)(?:\s+(?:dropdown|menu|select|list|combobox))?(?:\s+please)?$",
    re.IGNORECASE,
)

_CHECKBOX_PATTERN = re.compile(
    r"^(?:please\s+)?(check|uncheck|toggle|enable|disable)\s+(?:the\s+)?(.+?)(?:\s+(?:checkbox|check\s*box|radio(?:\s*button)?|box|option))?(?:\s+please)?$",
    re.IGNORECASE,
)

_CLICK_CONTROL_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?(?:click|press|tap)(?:\s+on)?\s+"
    r"(?:(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+button|"
    r"button\s+#?(\d+)|"
    r"(?:the\s+)?(.+?)(?:\s+(?:button|control|tab\s*button))?)(?:\s+please)?$",
    re.IGNORECASE,
)

_AMBIGUOUS_PHRASES = frozenset(
    {
        "help",
        "do it",
        "do something",
        "check this",
        "check that",
        "read",
        "read this",
        "read it",
        "get",
        "get it",
        "info",
        "page",
        "tab",
        "summarize",
        "switch",
        "switch tab",
        "open",
        "navigate",
    }
)

_MEMORY_DISABLE_RE = re.compile(
    r"^(?:please\s+)?(?:disable|turn\s+off|stop)\s+(?:personal\s+)?memor(?:y|ies)$",
    re.IGNORECASE,
)
_MEMORY_PAUSE_RE = re.compile(
    r"^(?:please\s+)?pause\s+(?:personal\s+)?memor(?:y|ies)$",
    re.IGNORECASE,
)
_MEMORY_RESUME_RE = re.compile(
    r"^(?:please\s+)?(?:resume|unpause)\s+(?:personal\s+)?memor(?:y|ies)$",
    re.IGNORECASE,
)
_MEMORY_CLEAR_RE = re.compile(
    r"^(?:please\s+)?(?:clear|delete|erase|remove|forget)\s+(?:all\s+(?:my\s+)?(?:saved\s+)?memor(?:y|ies)|everything(?:\s+about\s+me)?)$",
    re.IGNORECASE,
)
_MEMORY_LIST_RE = re.compile(
    r"^(?:please\s+)?(?:what\s+do\s+you\s+remember(?:\s+about\s+me)?|"
    r"(?:show|list|view|inspect)\s+(?:all\s+)?(?:my\s+)?(?:saved\s+)?memor(?:y|ies))$",
    re.IGNORECASE,
)
_MEMORY_SEARCH_RE = re.compile(
    r"^(?:please\s+)?(?:do\s+you\s+remember\s+(?:about\s+|my\s+)?(.+?)|"
    r"(?:search|find|check)\s+(?:my\s+)?(?:saved\s+)?memor(?:y|ies)\s+(?:for|about)\s+(.+?)|"
    r"what\s+did\s+i\s+(?:tell\s+you\s+to\s+remember|save)\s+about\s+(.+?))$",
    re.IGNORECASE,
)
_MEMORY_SITE_ALIAS_TAB_RE = re.compile(
    r"^(?:please\s+)?remember\s+(?:that\s+)?this\s+(?:website|site|page|tab)\s+(?:is|as)\s+(?:my\s+|the\s+)?(.+?)$",
    re.IGNORECASE,
)
_MEMORY_SITE_ALIAS_URL_RE = re.compile(
    r"^(?:please\s+)?remember\s+(?:that\s+)?(?:my\s+|the\s+)?(.+?)\s+is\s+at\s+(https?://\S+)$",
    re.IGNORECASE,
)
_MEMORY_REMEMBER_RE = re.compile(
    r"^(?:please\s+)?(?:remember(?:\s+that)?|save\s+(?:to\s+)?memory(?:\s+that)?|note\s+that)\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_MEMORY_UPDATE_RE = re.compile(
    r"^(?:please\s+)?(?:update|change)\s+(?:my\s+)?(.+?)\s+to\s+(.+)$",
    re.IGNORECASE,
)
_MEMORY_FORGET_RE = re.compile(
    r"^(?:please\s+)?(?:forget|delete|remove)\s+(?:the\s+memory\s+(?:about|for)\s+|my\s+memory\s+(?:about|for)\s+|about\s+)?(?:my\s+)?(.+?)$",
    re.IGNORECASE,
)


def normalize_instruction(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"[?.!,;:]+$", "", normalized).strip()
    normalized = normalized.replace("’", "'")
    return normalized


def _extract_explicit_url(raw_text: str) -> str | None:
    match = _URL_IN_TEXT_RE.search(raw_text)
    if match:
        candidate = match.group(1).rstrip(".,!?;:)]}'\"")
        return validate_navigation_http_url(candidate)
    stripped = raw_text.strip().rstrip(".,!?;:)]}'\"").strip("'\"")
    if _LOOPBACK_HOST_RE.fullmatch(stripped):
        return validate_navigation_http_url("http://" + stripped)
    if _DOMAIN_LIKE_RE.fullmatch(stripped):
        return validate_navigation_http_url("https://" + stripped)
    return None


@dataclass(frozen=True)
class IntentResolution:
    status: Literal["matched", "disallowed", "ambiguous", "unsupported"]
    capability: str | None = None
    reason: str = ""
    clarification: str | None = None
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"


@dataclass(frozen=True)
class PendingLinkLookup:
    link_query: str = ""
    link_index: int | None = None
    interpretation: str = "Open visible webpage link"


@dataclass(frozen=True)
class PendingPageActionSpec:
    capability: str
    target_query: str = ""
    target_roles: tuple[str, ...] = ()
    target_index: int | None = None
    explicit_element_id: str | None = None
    text_value: str = ""
    clear_first: bool = True
    option_query: str = ""
    target_checked: bool | None = None
    scroll_direction: Literal["down", "up", "top", "bottom"] = "down"
    scroll_amount_px: int = 480
    wait_timeout_ms: int = 5000
    display_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "target_query": self.target_query,
            "target_roles": list(self.target_roles),
            "target_index": self.target_index,
            "explicit_element_id": self.explicit_element_id,
            "text_value": self.text_value,
            "clear_first": self.clear_first,
            "option_query": self.option_query,
            "target_checked": self.target_checked,
            "scroll_direction": self.scroll_direction,
            "scroll_amount_px": self.scroll_amount_px,
            "wait_timeout_ms": self.wait_timeout_ms,
            "display_label": self.display_label,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PendingPageActionSpec:
        return cls(
            capability=str(data.get("capability", "")),
            target_query=str(data.get("target_query", "")),
            target_roles=tuple(str(r) for r in data.get("target_roles") or ()),
            target_index=data.get("target_index"),
            explicit_element_id=data.get("explicit_element_id"),
            text_value=str(data.get("text_value", "")),
            clear_first=bool(data.get("clear_first", True)),
            option_query=str(data.get("option_query", "")),
            target_checked=data.get("target_checked"),
            scroll_direction=data.get("scroll_direction", "down"),
            scroll_amount_px=int(data.get("scroll_amount_px", 480)),
            wait_timeout_ms=int(data.get("wait_timeout_ms", 5000)),
            display_label=str(data.get("display_label", "")),
        )


@dataclass(frozen=True)
class PendingPagePlanLookup:
    actions: list[PendingPageActionSpec] = field(default_factory=list)
    interpretation: str = "Inspect webpage and build action plan"


@dataclass(frozen=True)
class PendingWhatsAppAction:
    kind: Literal["session_status", "send_message"]
    recipient_query: str = ""
    exact_message_text: str = ""
    selected_chat_id: str = ""
    replace_draft: bool = False
    execution_mode: Literal["foreground", "background"] = "background"
    messaging_intent: MessagingIntent | None = None


@dataclass(frozen=True)
class PlanResolution:
    status: Literal[
        "matched",
        "disallowed",
        "ambiguous",
        "unsupported",
        "failed",
        "conversation_reset",
        "cancel_active",
        "list_tasks",
        "pause_task",
        "resume_task",
        "background_enqueue",
        "needs_link_lookup",
        "needs_page_inspection",
        "needs_whatsapp_workflow",
        "needs_memory_workflow",
        "memory_consent_control",
    ]
    plan: ExecutionPlan | None = None
    reason: str = ""
    error_code: str = ""
    clarification: str | None = None
    clarification_kind: ClarificationKind = "general"
    clarification_subject: str = ""
    intended_capability: str | None = None
    open_in_new_tab: bool = False
    candidates: list[dict[str, str]] = field(default_factory=list)
    link_lookup: PendingLinkLookup | None = None
    page_lookup: PendingPagePlanLookup | None = None
    whatsapp_action: PendingWhatsAppAction | None = None
    pending_messaging: dict[str, Any] = field(default_factory=dict)
    pending_memory: dict[str, Any] = field(default_factory=dict)
    memory_context_used: list[dict[str, Any]] = field(default_factory=list)
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"
    model_name: str | None = None
    model_latency_ms: int | None = None
    raw_steps: list[dict[str, object]] = field(default_factory=list)


class IntentRecognizer:
    """Deterministic multi-turn English planner with policy-bounded local Ollama fallback."""

    def __init__(
        self,
        registry: ToolRegistry,
        local_model: LocalModelProvider | None = None,
        *,
        whatsapp_enabled: bool = False,
        memory_service: MemoryService | None = None,
    ) -> None:
        self._registry = registry
        self._local_model = local_model or DisabledLocalModelProvider()
        self._whatsapp_enabled = whatsapp_enabled
        self._memory_service = memory_service

    def set_whatsapp_enabled(self, enabled: bool) -> None:
        self._whatsapp_enabled = bool(enabled)

    def set_memory_service(self, memory_service: MemoryService | None) -> None:
        self._memory_service = memory_service

    def _step(
        self,
        step_id: str,
        capability: str,
        authorized_tab_id: str,
        *,
        depends_on: list[str] | None = None,
        arguments: dict[str, Any] | None = None,
        target_element_id: str | None = None,
        target_origin: str = "",
        expected_doc_revision: int = 0,
        preconditions: list[str] | None = None,
        expected_postconditions: list[str] | None = None,
        deadline_ms: int = 15000,
        verification_method: str = "schema_and_metadata_recheck",
    ) -> PlanStep:
        tool = self._registry.get(capability)
        return PlanStep(
            step_id=step_id,
            capability=capability,
            depends_on=depends_on or [],
            authorized_tab_id=authorized_tab_id,
            target_element_id=target_element_id,
            target_origin=target_origin,
            expected_doc_revision=expected_doc_revision,
            execution_scope="normal",
            expected_output=tool.output_model.__name__,
            requires_approval=tool.requires_approval,
            arguments=arguments or {},
            preconditions=preconditions or [],
            expected_postconditions=expected_postconditions or [],
            deadline_ms=deadline_ms,
            verification_method=verification_method,
        )

    def _plan(
        self,
        command_id: str,
        authorized_tab_id: str,
        interpretation: str,
        steps: list[PlanStep],
        *,
        source: Literal["deterministic", "local_model"] = "deterministic",
        model_name: str | None = None,
    ) -> ExecutionPlan:
        return ExecutionPlan(
            command_id=command_id,
            authorized_tab_id=authorized_tab_id,
            execution_scope="normal",
            interpretation=interpretation,
            source=source,
            model_name=model_name,
            requires_approval=any(s.requires_approval for s in steps),
            steps=steps,
        )

    def _check_policy_blocks(self, raw_text: str, cleaned: str) -> str | None:
        if _UNSAFE_SCHEME_RE.search(raw_text) or _EMBEDDED_CREDS_URL_RE.search(
            raw_text
        ):
            return "Unsafe URL scheme or embedded URL credentials are not allowed."

        for pattern in _DISALLOWED_PATTERNS:
            if pattern.search(cleaned):
                return (
                    "This action is not permitted by safety policy. "
                    "Sensitive form submissions, payments, bulk/email/SMS sends, passwords, OTPs, cookies, "
                    "scripts, shell commands, and private-window AI actions remain disabled."
                )
        if not self._whatsapp_enabled and _DISABLED_MESSAGING_PATTERN.search(cleaned):
            return (
                "WhatsApp Web integration is disabled by default. "
                "Enable WhatsApp integration in settings before sending messages."
            )
        return None

    def _build_read_only_steps(
        self, cleaned: str, authorized_tab_id: str
    ) -> tuple[str, list[PlanStep]] | None:
        if cleaned in _READ_TITLE_EXACT or _READ_TITLE_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's page title",
                [self._step("s1", "tab.read_title", authorized_tab_id)],
            )
        if _READ_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's sanitized HTTP(S) URL",
                [self._step("s1", "tab.read_url", authorized_tab_id)],
            )
        if _READ_TEXT_PATTERN.fullmatch(cleaned):
            return (
                "Read bounded visible text from the active normal tab",
                [self._step("s1", "tab.read_text", authorized_tab_id)],
            )
        if _READ_HEADINGS_LINKS_PATTERN.fullmatch(cleaned):
            return (
                "Extract visible headings and sanitized links from the active normal tab",
                [self._step("s1", "tab.read_headings_links", authorized_tab_id)],
            )
        if _READ_METADATA_PATTERN.fullmatch(cleaned):
            return (
                "Read permitted navigation metadata for the active normal tab",
                [self._step("s1", "tab.read_metadata", authorized_tab_id)],
            )
        if _TITLE_AND_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's title and sanitized URL",
                [
                    self._step("s1", "tab.read_title", authorized_tab_id),
                    self._step("s2", "tab.read_url", authorized_tab_id),
                ],
            )
        if _SUMMARIZE_PATTERN.fullmatch(cleaned):
            return (
                "Read visible webpage text and summarize it",
                [
                    self._step("s1", "tab.read_text", authorized_tab_id),
                    self._step(
                        "s2",
                        "tab.summarize",
                        authorized_tab_id,
                        depends_on=["s1"],
                    ),
                ],
            )
        return None

    def _resolve_tab_switch(
        self,
        command_id: str,
        cleaned: str,
        authorized_tab_id: str,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        match = _SWITCH_TAB_PATTERN.fullmatch(cleaned)
        if not match:
            return None

        keyword, num_str, named_tab, bare_name = match.groups()
        tabs: list[TabSummaryContext] = (
            list(browser_context.open_tabs) if browser_context else []
        )
        if not tabs:
            return PlanResolution(
                status="unsupported",
                reason="Cannot switch tabs because no open normal tab list is available.",
                clarification="Open another normal tab first, then specify which tab to switch to.",
            )

        active_idx = next(
            (i for i, t in enumerate(tabs) if t.tab_id == authorized_tab_id), 0
        )
        selected: TabSummaryContext | None = None

        if keyword:
            kw = keyword.lower()
            idx_map = {
                "first": 0,
                "second": 1,
                "third": 2,
                "fourth": 3,
                "fifth": 4,
                "last": len(tabs) - 1,
                "next": (active_idx + 1) % len(tabs),
                "prev": (active_idx - 1) % len(tabs),
                "previous": (active_idx - 1) % len(tabs),
            }
            target_idx = idx_map.get(kw, -1)
            if target_idx < 0 or target_idx >= len(tabs):
                return PlanResolution(
                    status="ambiguous",
                    reason="Requested tab position does not exist.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            selected = tabs[target_idx]
        elif num_str:
            target_idx = int(num_str) - 1
            if target_idx < 0 or target_idx >= len(tabs):
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Tab {num_str} is out of range.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            selected = tabs[target_idx]
        else:
            query = normalize_instruction(named_tab or bare_name or "")
            matches = [
                t
                for t in tabs
                if query
                and (
                    query in (t.title or "").lower()
                    or query in (t.sanitized_url or "").lower()
                )
            ]
            if not matches:
                return PlanResolution(
                    status="ambiguous",
                    reason=f"No open normal tab matched '{query}'.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            if len(matches) > 1:
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Multiple open normal tabs match '{query}'.",
                    clarification="Which tab should I switch to? "
                    + self._format_tab_options(matches),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(matches),
                )
            selected = matches[0]

        if selected.tab_id == authorized_tab_id and len(tabs) == 1:
            return PlanResolution(
                status="unsupported",
                reason="Only one normal tab is currently open.",
                clarification="Open another normal tab or ask to navigate to a website.",
            )
        if selected.tab_id == authorized_tab_id:
            return PlanResolution(
                status="unsupported",
                reason="That normal tab is already active.",
            )

        label = selected.title or selected.sanitized_url or "Blank tab"
        step = self._step(
            "s1",
            "tab.switch",
            authorized_tab_id,
            arguments={"target_tab_id": selected.tab_id},
        )
        return PlanResolution(
            status="matched",
            plan=self._plan(
                command_id,
                authorized_tab_id,
                f"Propose switching to normal tab '{label}'",
                [step],
            ),
            source="deterministic",
        )

    @staticmethod
    def _tab_candidates(tabs: list[TabSummaryContext]) -> list[dict[str, str]]:
        return [
            {
                "kind": "tab",
                "tab_id": t.tab_id,
                "label": t.title or t.sanitized_url or "Blank tab",
                "url": t.sanitized_url,
            }
            for t in tabs[:8]
        ]

    @staticmethod
    def _format_tab_options(tabs: list[TabSummaryContext]) -> str:
        opts = [
            f"{i}. {t.title or t.sanitized_url or 'Blank tab'}"
            for i, t in enumerate(tabs[:8], start=1)
        ]
        return "Choose a tab number: " + ", ".join(opts)

    def _build_navigation_resolution(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        open_in_new_tab: bool,
        subject: str,
    ) -> PlanResolution:
        try:
            explicit_url = _extract_explicit_url(raw_instruction)
        except ValueError as exc:
            return PlanResolution(
                status="disallowed",
                reason=str(exc),
            )

        capability = "tab.open_new" if open_in_new_tab else "tab.navigate"
        if explicit_url:
            verb = (
                "Open a new normal tab to"
                if open_in_new_tab
                else "Navigate the active normal tab to"
            )
            step = self._step(
                "s1",
                capability,
                authorized_tab_id,
                arguments={"url": explicit_url},
            )
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    f"Propose action: {verb} {explicit_url}",
                    [step],
                ),
                source="deterministic",
            )

        clean_subj = re.sub(
            r"^(?:the|my|a|an|this|that)\s+", "", subject.strip(), flags=re.IGNORECASE
        ).strip()
        if not clean_subj or clean_subj in {
            "site",
            "website",
            "page",
            "portal",
            "url",
            "link",
        }:
            noun = clean_subj or "website"
            return PlanResolution(
                status="ambiguous",
                reason="Destination website is unspecified.",
                clarification=f"Which {noun} should I open? Provide its name or exact http(s) URL.",
                clarification_kind="missing_target",
                clarification_subject=subject.strip(),
                intended_capability=capability,
                open_in_new_tab=open_in_new_tab,
            )

        if self._memory_service is not None:
            saved_site = self._memory_service.resolve_site_alias(
                clean_subj, execution_scope="normal"
            )
            if saved_site is not None:
                raw_site_url = str(
                    saved_site.metadata.get("site_url") or saved_site.value or ""
                )
                try:
                    safe_site_url = validate_navigation_http_url(raw_site_url)
                    verb = (
                        "Open a new normal tab to"
                        if open_in_new_tab
                        else "Navigate the active normal tab to"
                    )
                    step = self._step(
                        "s1",
                        capability,
                        authorized_tab_id,
                        arguments={"url": safe_site_url},
                    )
                    return PlanResolution(
                        status="matched",
                        plan=self._plan(
                            command_id,
                            authorized_tab_id,
                            f"Propose action (from saved memory): {verb} {safe_site_url}",
                            [step],
                        ),
                        memory_context_used=[
                            {
                                "memory_id": saved_site.memory_id,
                                "category": saved_site.category.value,
                                "provenance": saved_site.provenance,
                                "summary": neutralise_prompt_context_text(
                                    saved_site.summary, max_len=160
                                ),
                            }
                        ],
                        source="deterministic",
                    )
                except ValueError:
                    pass

        # Vague descriptive target such as "my college portal" or "student portal" without domain/URL.
        vague_terms = (
            "portal",
            "dashboard",
            "account",
            "profile",
            "course",
            "portal page",
        )
        if len(clean_subj.split()) <= 3 and (
            any(clean_subj.lower().endswith(t) for t in vague_terms)
            or subject.lower().startswith("my ")
        ):
            return PlanResolution(
                status="ambiguous",
                reason=f"Need clarification for '{subject.strip()}'.",
                clarification=f"Which {clean_subj} should I open?",
                clarification_kind="missing_target",
                clarification_subject=clean_subj,
                intended_capability=capability,
                open_in_new_tab=open_in_new_tab,
            )

        return PlanResolution(
            status="ambiguous",
            reason=f"Exact destination URL for '{clean_subj}' is unknown.",
            clarification=f"What is the exact HTTP or HTTPS destination URL for '{clean_subj}'?",
            clarification_kind="missing_destination_url",
            clarification_subject=clean_subj,
            intended_capability=capability,
            open_in_new_tab=open_in_new_tab,
        )

    @staticmethod
    def _strip_outer_quotes(text: str) -> str:
        t = text.strip()
        if len(t) >= 2 and (
            (t[0] == '"' and t[-1] == '"') or (t[0] == "'" and t[-1] == "'")
        ):
            return t[1:-1].strip()
        return t

    @staticmethod
    def _find_whatsapp_tab(
        browser_context: BrowserContextSnapshot | None,
    ) -> TabSummaryContext | None:
        if browser_context is None or not browser_context.open_tabs:
            return None
        for t in browser_context.open_tabs:
            url_l = t.sanitized_url.lower()
            title_l = t.title.lower()
            if url_l.startswith("https://web.whatsapp.com") or (
                url_l.startswith(("http://127.0.0.1", "http://localhost"))
                and "whatsapp" in title_l
            ):
                return t
        return None

    def _build_whatsapp_send_resolution(
        self,
        command_id: str,
        *,
        recipient: str,
        message_text: str,
        selected_chat_id: str = "",
        replace_draft: bool = False,
        execution_mode: Literal["foreground", "background"] = "background",
    ) -> PlanResolution:
        clean_recipient = sanitize_untrusted_title(recipient, 160)
        exact_msg = self._strip_outer_quotes(sanitize_untrusted_text(message_text, 500))
        if not clean_recipient:
            return PlanResolution(
                status="ambiguous",
                reason="Recipient name is missing.",
                clarification="Who should I send that message to on WhatsApp?",
                clarification_kind="missing_recipient",
                pending_messaging={
                    "application": "whatsapp",
                    "message_text": exact_msg,
                    "execution_mode": execution_mode,
                },
            )
        if not exact_msg:
            return PlanResolution(
                status="ambiguous",
                reason=f"Message text for '{clean_recipient}' is missing.",
                clarification="What message should I send?",
                clarification_kind="missing_message_text",
                clarification_subject=clean_recipient,
                pending_messaging={
                    "application": "whatsapp",
                    "recipient": clean_recipient,
                    "selected_chat_id": selected_chat_id,
                    "execution_mode": execution_mode,
                },
            )
        intent_obj = MessagingIntent(
            application="whatsapp",
            recipient=clean_recipient,
            message_text=exact_msg,
            command_id=command_id,
            execution_mode=execution_mode,
            required_capabilities=[
                "whatsapp.session_status",
                "whatsapp.resolve_recipient",
                "whatsapp.send_message",
            ],
        )
        return PlanResolution(
            status="needs_whatsapp_workflow",
            reason=f"Prepare WhatsApp message for '{clean_recipient}'.",
            whatsapp_action=PendingWhatsAppAction(
                kind="send_message",
                recipient_query=clean_recipient,
                exact_message_text=exact_msg,
                selected_chat_id=selected_chat_id,
                replace_draft=replace_draft,
                execution_mode=execution_mode,
                messaging_intent=intent_obj,
            ),
            source="deterministic",
        )

    def _resolve_whatsapp_command(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        if not self._whatsapp_enabled:
            return None
        trimmed = _MSG_LEAD_PREFIX_RE.sub("", raw_instruction.strip()).strip()
        trimmed_no_punct = trimmed.rstrip("?!")
        exec_mode: Literal["foreground", "background"] = "background"

        if _WHATSAPP_STATUS_PATTERN.fullmatch(
            cleaned
        ) or _WHATSAPP_STATUS_PATTERN.fullmatch(normalize_instruction(trimmed)):
            return PlanResolution(
                status="needs_whatsapp_workflow",
                reason="Check WhatsApp Web session readiness.",
                whatsapp_action=PendingWhatsAppAction(
                    kind="session_status",
                    execution_mode="foreground",
                ),
                source="deterministic",
            )

        if _WHATSAPP_OPEN_PATTERN.fullmatch(
            cleaned
        ) or _WHATSAPP_OPEN_PATTERN.fullmatch(normalize_instruction(trimmed)):
            existing = self._find_whatsapp_tab(browser_context)
            if existing is not None:
                step = self._step(
                    "s1",
                    "tab.switch",
                    authorized_tab_id,
                    arguments={"target_tab_id": existing.tab_id},
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose switching to WhatsApp tab '{existing.title or existing.sanitized_url}'",
                        [step],
                    ),
                    source="deterministic",
                )
            step = self._step(
                "s1",
                "tab.open_new",
                authorized_tab_id,
                arguments={"url": "https://web.whatsapp.com/"},
            )
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose opening WhatsApp Web in a normal browser tab",
                    [step],
                ),
                source="deterministic",
            )

        for pat in _MSG_EXPLICIT_PATTERNS:
            m = pat.fullmatch(trimmed) or pat.fullmatch(trimmed_no_punct)
            if m:
                gd = m.groupdict()
                rec = (gd.get("recipient") or "").strip().strip("'\"")
                msg = (gd.get("message") or "").strip()
                if rec and not _NON_CONTACT_RECIPIENT_RE.match(rec):
                    return self._build_whatsapp_send_resolution(
                        command_id,
                        recipient=rec,
                        message_text=msg,
                        execution_mode=exec_mode,
                    )

        gen_m = _MSG_GENERIC_SEND_TO_RE.fullmatch(trimmed_no_punct)
        if gen_m:
            msg = gen_m.group("message").strip()
            rec = gen_m.group("recipient").strip().strip("'\"")
            on_wa = self._find_whatsapp_tab(browser_context)
            if (
                on_wa is not None
                and browser_context is not None
                and on_wa.tab_id == authorized_tab_id
            ):
                return self._build_whatsapp_send_resolution(
                    command_id,
                    recipient=rec,
                    message_text=msg,
                    execution_mode=exec_mode,
                )
            return PlanResolution(
                status="ambiguous",
                reason="Messaging application is unspecified.",
                clarification=(
                    f"Which application should I use to send '{msg}' to {rec} (for example, WhatsApp)?"
                ),
                clarification_kind="missing_messaging_app",
                pending_messaging={
                    "application": None,
                    "recipient": rec,
                    "message_text": msg,
                    "execution_mode": exec_mode,
                },
            )

        miss_body = _MSG_MISSING_BODY_RE.fullmatch(trimmed_no_punct)
        if miss_body:
            rec = (
                miss_body.group("recipient")
                or miss_body.group("recipient2")
                or miss_body.group("recipient3")
                or ""
            ).strip()
            if rec and not _NON_CONTACT_RECIPIENT_RE.match(rec):
                return self._build_whatsapp_send_resolution(
                    command_id,
                    recipient=rec,
                    message_text="",
                    execution_mode=exec_mode,
                )

        miss_rec = _MSG_MISSING_RECIPIENT_RE.fullmatch(trimmed_no_punct)
        if miss_rec:
            msg = (miss_rec.group("message") or "").strip()
            return self._build_whatsapp_send_resolution(
                command_id,
                recipient="",
                message_text=msg,
                execution_mode=exec_mode,
            )

        return None

    def _resolve_memory_command(
        self,
        raw_instruction: str,
        cleaned: str,
    ) -> PlanResolution | None:
        raw_trim = raw_instruction.strip()
        raw_no_punct = raw_trim.rstrip("?!.")

        if _MEMORY_DISABLE_RE.fullmatch(cleaned):
            return PlanResolution(
                status="memory_consent_control",
                clarification_subject="disable",
                reason="Personal memory disabled. Future collection and retrieval stopped while keeping existing encrypted records.",
                source="deterministic",
            )
        if _MEMORY_PAUSE_RE.fullmatch(cleaned):
            return PlanResolution(
                status="memory_consent_control",
                clarification_subject="pause",
                reason="Personal memory paused. Saved records stay encrypted until resumed or cleared.",
                source="deterministic",
            )
        if _MEMORY_RESUME_RE.fullmatch(cleaned):
            return PlanResolution(
                status="memory_consent_control",
                clarification_subject="resume",
                reason="Personal memory resumed.",
                source="deterministic",
            )
        if cleaned in {"enable memory", "turn on memory", "enable personal memory"}:
            return PlanResolution(
                status="ambiguous",
                reason="Memory consent must be toggled explicitly in Memory Center.",
                clarification="Memory is disabled by default. Enable explicit memory inside the Memory Center settings panel.",
                clarification_kind="memory_disabled",
            )

        if _MEMORY_CLEAR_RE.fullmatch(cleaned):
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={"action": "clear"},
                source="deterministic",
            )

        if _MEMORY_LIST_RE.fullmatch(cleaned):
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={"action": "list"},
                source="deterministic",
            )

        search_m = _MEMORY_SEARCH_RE.fullmatch(raw_no_punct)
        if search_m:
            q = next((g for g in search_m.groups() if g), "").strip()
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={"action": "search", "query": q},
                source="deterministic",
            )

        alias_tab_m = _MEMORY_SITE_ALIAS_TAB_RE.fullmatch(raw_no_punct)
        if alias_tab_m:
            alias = alias_tab_m.group(1).strip()
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={
                    "action": "create_site_alias",
                    "alias": alias,
                    "from_active_tab": True,
                    "statement": raw_no_punct,
                },
                source="deterministic",
            )

        alias_url_m = _MEMORY_SITE_ALIAS_URL_RE.fullmatch(raw_no_punct)
        if alias_url_m:
            alias = alias_url_m.group(1).strip()
            site_url = alias_url_m.group(2).strip()
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={
                    "action": "create_site_alias",
                    "alias": alias,
                    "site_url": site_url,
                    "statement": f"My {alias} is at {site_url}",
                },
                source="deterministic",
            )

        if cleaned in {"remember this", "remember that", "remember"}:
            return PlanResolution(
                status="ambiguous",
                reason="Specify what fact, preference, or site alias to remember.",
                clarification="What should I remember? For example: 'Remember that I prefer short answers' or 'Remember that this website is my college portal'.",
                clarification_kind="memory_missing_detail",
            )

        rem_m = _MEMORY_REMEMBER_RE.fullmatch(raw_no_punct)
        if rem_m:
            stmt = self._strip_outer_quotes(rem_m.group(1).strip())
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={"action": "create", "statement": stmt},
                source="deterministic",
            )

        upd_m = _MEMORY_UPDATE_RE.fullmatch(raw_no_punct)
        if upd_m:
            topic = upd_m.group(1).strip()
            new_val = self._strip_outer_quotes(upd_m.group(2).strip())
            if not re.search(r"\b(?:schedule|task|workflow)\b", topic, re.IGNORECASE):
                return PlanResolution(
                    status="needs_memory_workflow",
                    pending_memory={
                        "action": "update",
                        "topic": topic,
                        "new_value": new_val,
                        "raw": raw_no_punct,
                    },
                    source="deterministic",
                )

        fgt_m = _MEMORY_FORGET_RE.fullmatch(raw_no_punct)
        if fgt_m:
            topic = fgt_m.group(1).strip()
            if not re.search(
                r"\b(?:bookmark|history|task|schedule|download|tab)\b",
                topic,
                re.IGNORECASE,
            ):
                return PlanResolution(
                    status="needs_memory_workflow",
                    pending_memory={"action": "delete", "topic": topic},
                    source="deterministic",
                )

        return None

    def _resolve_deterministic_command(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        ro = self._build_read_only_steps(cleaned, authorized_tab_id)
        if ro is not None:
            interpretation, steps = ro
            return PlanResolution(
                status="matched",
                plan=self._plan(command_id, authorized_tab_id, interpretation, steps),
                source="deterministic",
            )

        mem = self._resolve_memory_command(raw_instruction, cleaned)
        if mem is not None:
            return mem

        wa = self._resolve_whatsapp_command(
            command_id, raw_instruction, cleaned, authorized_tab_id, browser_context
        )
        if wa is not None:
            return wa

        if _RELOAD_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.reload", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose reloading the active normal tab",
                    [step],
                ),
                source="deterministic",
            )

        if _GO_BACK_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.go_back", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose navigating back in tab history",
                    [step],
                ),
                source="deterministic",
            )

        if _GO_FORWARD_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.go_forward", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose navigating forward in tab history",
                    [step],
                ),
                source="deterministic",
            )

        tab_switch = self._resolve_tab_switch(
            command_id, cleaned, authorized_tab_id, browser_context
        )
        if tab_switch is not None:
            return tab_switch

        link_match = _LINK_INTERACTION_PATTERN.fullmatch(cleaned)
        if link_match:
            ord_word, num_word, labeled_before, labeled_after = link_match.groups()
            link_index: int | None = None
            query = ""
            if ord_word:
                link_index = _ORDINAL_WORDS.get(ord_word.lower())
            elif num_word:
                link_index = max(0, int(num_word) - 1)
            else:
                query = (labeled_before or labeled_after or "").strip()
            return PlanResolution(
                status="needs_link_lookup",
                link_lookup=PendingLinkLookup(
                    link_query=query,
                    link_index=link_index,
                    interpretation=(
                        f"Resolve visible link #{link_index + 1}"
                        if link_index is not None
                        else f"Resolve visible link matching '{query}'"
                    ),
                ),
                source="deterministic",
            )

        if _OPEN_BLANK_NEW_TAB_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="ambiguous",
                reason="Destination website is unspecified for the new tab.",
                clarification=(
                    "Which website should I open in the new tab? Provide its name or exact http(s) URL."
                ),
                clarification_kind="missing_target",
                clarification_subject="new tab",
                intended_capability="tab.open_new",
                open_in_new_tab=True,
                source="deterministic",
            )

        nav_match = _NAVIGATE_PREFIX_PATTERN.fullmatch(raw_instruction.strip())
        if nav_match:
            tail = nav_match.group(1).strip().rstrip("?.!,;:")
            new_tab_match = re.search(
                r"\s+(?:in|into)\s+(?:a\s+)?new\s+tab$", tail, re.IGNORECASE
            )
            open_in_new_tab = bool(new_tab_match)
            target_phrase = (
                tail[: new_tab_match.start()].strip() if new_tab_match else tail
            )
            return self._build_navigation_resolution(
                command_id,
                target_phrase,
                normalize_instruction(target_phrase),
                authorized_tab_id,
                open_in_new_tab,
                target_phrase,
            )

        if re.fullmatch(
            r"(?:please\s+)?open\s+(?:a\s+)?new\s+tab\s+(?:for|to|with)\s+(.+)",
            cleaned,
        ):
            m2 = re.match(
                r"^(?:please\s+)?open\s+(?:a\s+)?new\s+tab\s+(?:for|to|with)\s+(.+)$",
                raw_instruction.strip(),
                re.IGNORECASE,
            )
            phrase = (m2.group(1) if m2 else "").strip().rstrip("?.!,;:")
            return self._build_navigation_resolution(
                command_id,
                phrase,
                normalize_instruction(phrase),
                authorized_tab_id,
                True,
                phrase,
            )

        page_cmd = self._resolve_page_command(
            command_id, raw_instruction, cleaned, authorized_tab_id
        )
        if page_cmd is not None:
            return page_cmd

        return None

    @staticmethod
    def _split_clauses_outside_quotes(raw_text: str) -> list[str]:
        parts: list[str] = []
        buf: list[str] = []
        quote: str | None = None
        i = 0
        text = raw_text.strip()
        delims = (", then ", " and then ", ", and ", "; ", " then ", " and ")
        while i < len(text):
            ch = text[i]
            if quote is None and ch in {"'", '"'}:
                quote = ch
                buf.append(ch)
                i += 1
                continue
            if quote is not None:
                buf.append(ch)
                if ch == quote:
                    quote = None
                i += 1
                continue
            lower_rest = text[i:].lower()
            matched = next((d for d in delims if lower_rest.startswith(d)), None)
            if (
                matched is None
                and text[i] == ","
                and i + 1 < len(text)
                and text[i + 1] == " "
            ):
                matched = ", "
            if matched is not None:
                chunk = "".join(buf).strip()
                if chunk:
                    parts.append(chunk)
                buf.clear()
                i += len(matched)
                continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            parts.append(tail)
        return parts

    @staticmethod
    def _parse_page_clause(raw_clause: str) -> PendingPageActionSpec | None:
        raw_clean = raw_clause.strip().rstrip("?.!;:")
        norm = normalize_instruction(raw_clean)
        if not norm:
            return None

        if _PAGE_INSPECT_PATTERN.fullmatch(norm):
            return PendingPageActionSpec(
                capability="page.inspect",
                display_label="Inspect visible webpage elements and structure",
            )

        scroll_m = _SCROLL_PATTERN.fullmatch(norm)
        if scroll_m:
            direction_raw, px_raw = scroll_m.groups()
            direction: Literal["down", "up", "top", "bottom"] = direction_raw.lower()  # type: ignore[assignment]
            amount = max(80, min(2400, int(px_raw))) if px_raw else 480
            return PendingPageActionSpec(
                capability="page.scroll",
                scroll_direction=direction,
                scroll_amount_px=amount,
                display_label=f"Scroll page {direction}",
            )

        wait_m = _WAIT_PATTERN.fullmatch(raw_clean)
        if wait_m:
            secs_raw, target = wait_m.groups()
            timeout_ms = (
                max(500, min(15000, int(secs_raw) * 1000)) if secs_raw else 5000
            )
            cleaned_target = target.strip().strip("'\"")
            if cleaned_target:
                return PendingPageActionSpec(
                    capability="page.wait_for",
                    target_query=cleaned_target,
                    wait_timeout_ms=timeout_ms,
                    display_label=f"Wait for '{cleaned_target}'",
                )

        type_m = _TYPE_INTO_PATTERN.fullmatch(raw_clean)
        if type_m:
            text_val, target = type_m.groups()
            cleaned_text = text_val.strip().strip("'\"")
            cleaned_target = target.strip().strip("'\"")
            if cleaned_text and cleaned_target:
                return PendingPageActionSpec(
                    capability="page.type",
                    target_query=cleaned_target,
                    target_roles=("searchbox", "textbox"),
                    text_value=cleaned_text,
                    display_label=f"Type into '{cleaned_target}'",
                )

        fill_m = _FILL_WITH_PATTERN.fullmatch(raw_clean)
        if fill_m:
            target, text_val = fill_m.groups()
            cleaned_text = text_val.strip().strip("'\"")
            cleaned_target = target.strip().strip("'\"")
            if cleaned_text and cleaned_target:
                return PendingPageActionSpec(
                    capability="page.type",
                    target_query=cleaned_target,
                    target_roles=("searchbox", "textbox"),
                    text_value=cleaned_text,
                    display_label=f"Fill '{cleaned_target}'",
                )

        search_m = _SEARCH_FOR_PATTERN.fullmatch(raw_clean)
        if search_m:
            cleaned_text = search_m.group(1).strip().strip("'\"")
            if cleaned_text:
                return PendingPageActionSpec(
                    capability="page.type",
                    target_query="search",
                    target_roles=("searchbox", "textbox"),
                    text_value=cleaned_text,
                    display_label=f"Search for '{cleaned_text}'",
                )

        clear_m = _CLEAR_PATTERN.fullmatch(raw_clean)
        if clear_m:
            target = clear_m.group(1).strip().strip("'\"")
            if target and target.lower() not in {
                "conversation",
                "context",
                "chat",
                "session",
                "history",
            }:
                return PendingPageActionSpec(
                    capability="page.clear",
                    target_query=target,
                    target_roles=("searchbox", "textbox"),
                    display_label=f"Clear '{target}'",
                )

        focus_m = _FOCUS_PATTERN.fullmatch(raw_clean)
        if focus_m:
            target = focus_m.group(1).strip().strip("'\"")
            if target:
                return PendingPageActionSpec(
                    capability="page.focus",
                    target_query=target,
                    target_roles=(
                        "searchbox",
                        "textbox",
                        "button",
                        "combobox",
                        "checkbox",
                        "radio",
                        "link",
                    ),
                    display_label=f"Focus '{target}'",
                )

        select_m = _SELECT_OPTION_PATTERN.fullmatch(raw_clean)
        if select_m:
            opt_val, target = select_m.groups()
            cleaned_opt = opt_val.strip().strip("'\"")
            cleaned_target = target.strip().strip("'\"")
            if cleaned_opt and cleaned_target:
                return PendingPageActionSpec(
                    capability="page.select_option",
                    target_query=cleaned_target,
                    target_roles=("combobox",),
                    option_query=cleaned_opt,
                    display_label=f"Select '{cleaned_opt}' in '{cleaned_target}'",
                )

        chk_m = _CHECKBOX_PATTERN.fullmatch(raw_clean)
        if chk_m:
            verb_raw, target = chk_m.groups()
            verb = verb_raw.lower()
            cleaned_target = target.strip().strip("'\"")
            if cleaned_target and cleaned_target.lower() not in {
                "this",
                "it",
                "that",
                "title",
                "url",
                "metadata",
            }:
                target_checked = (
                    True
                    if verb in {"check", "enable"}
                    else (False if verb in {"uncheck", "disable"} else None)
                )
                return PendingPageActionSpec(
                    capability="page.toggle_checkbox",
                    target_query=cleaned_target,
                    target_roles=("checkbox", "radio"),
                    target_checked=target_checked,
                    display_label=f"{verb.capitalize()} '{cleaned_target}'",
                )

        click_m = _CLICK_CONTROL_PATTERN.fullmatch(raw_clean)
        if click_m:
            ord_w, num_w, label_w = click_m.groups()
            if ord_w:
                idx = _ORDINAL_WORDS.get(ord_w.lower())
                if idx is not None:
                    return PendingPageActionSpec(
                        capability="page.click",
                        target_roles=("button",),
                        target_index=idx,
                        display_label=f"Click button #{idx + 1}",
                    )
            elif num_w:
                idx = max(0, int(num_w) - 1)
                return PendingPageActionSpec(
                    capability="page.click",
                    target_roles=("button",),
                    target_index=idx,
                    display_label=f"Click button #{idx + 1}",
                )
            elif label_w:
                target = label_w.strip().strip("'\"")
                if target and target.lower() not in {"it", "this", "that"}:
                    return PendingPageActionSpec(
                        capability="page.click",
                        target_query=target,
                        target_roles=("button", "link", "checkbox", "radio"),
                        display_label=f"Click '{target}'",
                    )

        return None

    def _resolve_page_command(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
    ) -> PlanResolution | None:
        if _PAGE_INSPECT_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Inspect visible webpage controls and document structure",
                    [
                        self._step(
                            "s1",
                            "page.inspect",
                            authorized_tab_id,
                            verification_method="dom_snapshot_schema",
                        )
                    ],
                ),
                source="deterministic",
            )

        clauses = self._split_clauses_outside_quotes(raw_instruction)
        if not clauses:
            return None
        parsed: list[PendingPageActionSpec] = []
        for clause in clauses:
            spec = self._parse_page_clause(clause)
            if spec is None:
                return None
            parsed.append(spec)
        if not parsed or len(parsed) > 5:
            return None

        if len(parsed) == 1 and parsed[0].capability == "page.wait_for":
            spec = parsed[0]
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    spec.display_label or f"Wait for '{spec.target_query}'",
                    [
                        self._step(
                            "s1",
                            "page.wait_for",
                            authorized_tab_id,
                            arguments={
                                "query": spec.target_query,
                                "timeout_ms": spec.wait_timeout_ms,
                            },
                            expected_postconditions=[
                                f"visible_match:{spec.target_query}"
                            ],
                            deadline_ms=spec.wait_timeout_ms + 2000,
                            verification_method="element_visibility_poll",
                        )
                    ],
                ),
                source="deterministic",
            )

        return PlanResolution(
            status="needs_page_inspection",
            page_lookup=PendingPagePlanLookup(
                actions=parsed,
                interpretation=" -> ".join(
                    a.display_label or a.capability for a in parsed
                )[:240],
            ),
            source="deterministic",
        )

    def _resolve_pending_clarification(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        pending: PendingClarification,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        if _CANCEL_CLARIFICATION_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="conversation_reset",
                reason="Pending clarification cancelled.",
            )

        # If the user entered a fresh unambiguous standalone command, honor it instead.
        standalone = self._resolve_deterministic_command(
            command_id, raw_instruction, cleaned, authorized_tab_id, browser_context
        )
        if standalone is not None and standalone.status in {
            "matched",
            "needs_link_lookup",
            "needs_page_inspection",
            "needs_whatsapp_workflow",
            "needs_memory_workflow",
            "memory_consent_control",
        }:
            return standalone

        kind = pending.clarification_kind
        pm = dict(pending.pending_messaging or {})
        if kind == "missing_messaging_app" and self._whatsapp_enabled:
            if "whatsapp" in cleaned:
                return self._build_whatsapp_send_resolution(
                    command_id,
                    recipient=str(
                        pm.get("recipient") or pm.get("recipient_query") or ""
                    ),
                    message_text=str(
                        pm.get("message_text") or pm.get("exact_message_text") or ""
                    ),
                    execution_mode=pm.get("execution_mode", "background"),
                )
            return PlanResolution(
                status="ambiguous",
                reason="Unsupported or unclear messaging application.",
                clarification="Only WhatsApp Web is supported for messaging right now. Say 'WhatsApp' to continue or 'Cancel' to stop.",
                clarification_kind="missing_messaging_app",
                pending_messaging=pm,
            )

        if kind == "missing_recipient" and self._whatsapp_enabled:
            rec_clean = re.sub(
                r"^(?:to|for|it'?s|i\s+mean|send\s+(?:it\s+)?to)\s+",
                "",
                raw_instruction.strip(),
                flags=re.IGNORECASE,
            ).strip()
            say_m = re.fullmatch(
                r"(.+?)\s+(?:saying|say|that)\s+(.+)",
                rec_clean,
                re.IGNORECASE | re.DOTALL,
            )
            if say_m:
                return self._build_whatsapp_send_resolution(
                    command_id,
                    recipient=say_m.group(1).strip(),
                    message_text=say_m.group(2).strip(),
                    execution_mode=pm.get("execution_mode", "background"),
                )
            return self._build_whatsapp_send_resolution(
                command_id,
                recipient=rec_clean,
                message_text=str(
                    pm.get("message_text") or pm.get("exact_message_text") or ""
                ),
                execution_mode=pm.get("execution_mode", "background"),
            )

        if kind == "missing_message_text" and self._whatsapp_enabled:
            raw_msg = re.sub(
                r"^(?:say|saying|that|send|message)\s+",
                "",
                raw_instruction.strip(),
                flags=re.IGNORECASE,
            ).strip()
            return self._build_whatsapp_send_resolution(
                command_id,
                recipient=str(
                    pm.get("recipient")
                    or pm.get("recipient_query")
                    or pending.subject
                    or ""
                ),
                message_text=raw_msg,
                selected_chat_id=str(pm.get("selected_chat_id", "")),
                execution_mode=pm.get("execution_mode", "background"),
            )

        if kind == "confirm_replace_draft" and self._whatsapp_enabled:
            if re.search(
                r"\b(?:replace|overwrite|yes|confirm)\b", cleaned, re.IGNORECASE
            ):
                return self._build_whatsapp_send_resolution(
                    command_id,
                    recipient=str(
                        pm.get("recipient")
                        or pm.get("recipient_query")
                        or pending.subject
                        or ""
                    ),
                    message_text=str(
                        pm.get("message_text") or pm.get("exact_message_text") or ""
                    ),
                    selected_chat_id=str(pm.get("selected_chat_id", "")),
                    replace_draft=True,
                    execution_mode=pm.get("execution_mode", "background"),
                )
            return PlanResolution(
                status="conversation_reset",
                reason="Kept existing unsent draft and cancelled sending.",
            )

        if (
            kind == "whatsapp_not_logged_in"
            and self._whatsapp_enabled
            and re.search(
                r"\b(?:continue|retry|ready|logged|signed|done|check|yes)\b",
                cleaned,
                re.IGNORECASE,
            )
        ):
            return self._build_whatsapp_send_resolution(
                command_id,
                recipient=str(pm.get("recipient") or pm.get("recipient_query") or ""),
                message_text=str(
                    pm.get("message_text") or pm.get("exact_message_text") or ""
                ),
                selected_chat_id=str(pm.get("selected_chat_id", "")),
                replace_draft=bool(pm.get("replace_draft", False)),
                execution_mode=pm.get("execution_mode", "background"),
            )

        if (
            kind == "ambiguous_contact"
            and self._whatsapp_enabled
            and pending.candidates
        ):
            chosen_c: dict[str, str] | None = None
            idx_c = _ORDINAL_WORDS.get(cleaned)
            if idx_c is None:
                m_c = re.search(r"\b(\d+)\b", cleaned)
                if m_c:
                    idx_c = int(m_c.group(1)) - 1
            if idx_c is not None and 0 <= idx_c < len(pending.candidates):
                chosen_c = pending.candidates[idx_c]
            else:
                matches_c = [
                    c
                    for c in pending.candidates
                    if c.get("label", "").lower() == cleaned
                    or cleaned in c.get("label", "").lower()
                ]
                if len(matches_c) == 1:
                    chosen_c = matches_c[0]
            if chosen_c is None:
                return PlanResolution(
                    status="ambiguous",
                    reason="Please select one contact number or full name.",
                    clarification=pending.question,
                    clarification_kind="ambiguous_contact",
                    candidates=pending.candidates,
                    pending_messaging=pm,
                )
            if (
                chosen_c.get("recipient_kind")
                and chosen_c.get("recipient_kind") != "individual"
            ):
                return PlanResolution(
                    status="disallowed",
                    reason="Group conversations are disabled for autonomous sending in this milestone.",
                )
            return self._build_whatsapp_send_resolution(
                command_id,
                recipient=chosen_c.get(
                    "label", str(pm.get("recipient") or pm.get("recipient_query") or "")
                ),
                message_text=str(
                    pm.get("message_text") or pm.get("exact_message_text") or ""
                ),
                selected_chat_id=chosen_c.get("chat_id", ""),
                replace_draft=bool(pm.get("replace_draft", False)),
                execution_mode=pm.get("execution_mode", "background"),
            )

        pmem = dict(pending.pending_memory or {})
        if kind == "memory_missing_detail":
            stmt = raw_instruction.strip().rstrip("?.!")
            if stmt:
                return PlanResolution(
                    status="needs_memory_workflow",
                    pending_memory={"action": "create", "statement": stmt},
                    source="deterministic",
                )

        if kind == "memory_conflict_confirm":
            if re.search(
                r"\b(?:yes|yeah|yup|ok|okay|confirm|sure|update|replace|save)\b",
                cleaned,
                re.IGNORECASE,
            ):
                return PlanResolution(
                    status="needs_memory_workflow",
                    pending_memory={**pmem, "confirmed_conflict": True},
                    source="deterministic",
                )
            return PlanResolution(
                status="conversation_reset",
                reason="Kept existing saved memory without updating.",
            )

        if kind == "memory_ambiguous_match" and pending.candidates:
            chosen_m: dict[str, str] | None = None
            idx_m = _ORDINAL_WORDS.get(cleaned)
            if idx_m is None:
                m_m = re.search(r"\b(\d+)\b", cleaned)
                if m_m:
                    idx_m = int(m_m.group(1)) - 1
            if idx_m is not None and 0 <= idx_m < len(pending.candidates):
                chosen_m = pending.candidates[idx_m]
            else:
                hits_m = [
                    c
                    for c in pending.candidates
                    if c.get("label", "").lower() == cleaned
                    or cleaned in c.get("label", "").lower()
                ]
                if len(hits_m) == 1:
                    chosen_m = hits_m[0]
            if chosen_m is None:
                return PlanResolution(
                    status="ambiguous",
                    reason="Select which memory item number or name to modify.",
                    clarification=pending.question,
                    clarification_kind="memory_ambiguous_match",
                    candidates=pending.candidates,
                    pending_memory=pmem,
                )
            return PlanResolution(
                status="needs_memory_workflow",
                pending_memory={
                    **pmem,
                    "selected_memory_id": chosen_m.get("memory_id", ""),
                },
                source="deterministic",
            )

        if kind in {"missing_target", "missing_destination_url"}:
            try:
                explicit_url = _extract_explicit_url(raw_instruction)
            except ValueError as exc:
                return PlanResolution(status="disallowed", reason=str(exc))

            cap = pending.intended_capability or (
                "tab.open_new" if pending.open_in_new_tab else "tab.navigate"
            )
            if explicit_url:
                step = self._step(
                    "s1", cap, authorized_tab_id, arguments={"url": explicit_url}
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose navigating to clarified destination {explicit_url}",
                        [step],
                    ),
                    source="deterministic",
                )

            refined = re.sub(
                r"^(?:i\s+mean|it's|its|open|my)\s+",
                "",
                raw_instruction.strip().rstrip("?.!,;:"),
                flags=re.IGNORECASE,
            ).strip()
            display_subject = refined or pending.subject or "destination"
            if kind == "missing_target" and self._memory_service is not None:
                saved_site = self._memory_service.resolve_site_alias(
                    display_subject, execution_scope="normal"
                )
                if saved_site is not None:
                    raw_site_url = str(
                        saved_site.metadata.get("site_url") or saved_site.value or ""
                    )
                    try:
                        safe_url = validate_navigation_http_url(raw_site_url)
                        step = self._step(
                            "s1", cap, authorized_tab_id, arguments={"url": safe_url}
                        )
                        return PlanResolution(
                            status="matched",
                            plan=self._plan(
                                command_id,
                                authorized_tab_id,
                                f"Propose navigating to saved '{display_subject}' ({safe_url})",
                                [step],
                            ),
                            memory_context_used=[
                                {
                                    "memory_id": saved_site.memory_id,
                                    "category": saved_site.category.value,
                                    "provenance": saved_site.provenance,
                                    "summary": neutralise_prompt_context_text(
                                        saved_site.summary, max_len=160
                                    ),
                                }
                            ],
                            source="deterministic",
                        )
                    except ValueError:
                        pass
            if kind == "missing_target":
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Destination URL needed for '{display_subject}'.",
                    clarification=f"What is the exact HTTP or HTTPS destination URL for '{display_subject}'?",
                    clarification_kind="missing_destination_url",
                    clarification_subject=display_subject,
                    intended_capability=cap,
                    open_in_new_tab=pending.open_in_new_tab,
                )
            return PlanResolution(
                status="ambiguous",
                reason="A valid HTTP or HTTPS address is still required.",
                clarification=(
                    f"I still don't have a web address for '{pending.subject or display_subject}'. "
                    "Enter an https:// or http:// URL, or say 'cancel'."
                ),
                clarification_kind="missing_destination_url",
                clarification_subject=pending.subject or display_subject,
                intended_capability=cap,
                open_in_new_tab=pending.open_in_new_tab,
            )

        if (
            kind in {"ambiguous_tab", "ambiguous_link", "ambiguous_element"}
            and pending.candidates
        ):
            idx = _ORDINAL_WORDS.get(cleaned)
            if idx is None:
                m_num = re.search(r"\b(\d+)\b", cleaned)
                if m_num:
                    idx = int(m_num.group(1)) - 1
            chosen: dict[str, str] | None = None
            if idx is not None and 0 <= idx < len(pending.candidates):
                chosen = pending.candidates[idx]
            else:
                matches = [
                    c
                    for c in pending.candidates
                    if cleaned in c.get("label", "").lower()
                    or cleaned in c.get("url", "").lower()
                ]
                if len(matches) == 1:
                    chosen = matches[0]

            if chosen is None:
                return PlanResolution(
                    status="ambiguous",
                    reason="Clarification choice did not match an option.",
                    clarification="Reply with an option number (e.g. '1' or '2') or exact label, or say 'cancel'.",
                    clarification_kind=kind,
                    intended_capability=pending.intended_capability,
                    candidates=pending.candidates,
                )

            if kind == "ambiguous_element":
                actions = [
                    PendingPageActionSpec.from_dict(d)
                    for d in pending.pending_page_actions
                ]
                target_idx = pending.ambiguous_action_index
                if 0 <= target_idx < len(actions):
                    cur = actions[target_idx]
                    chosen_label = chosen.get("label", cur.target_query)
                    chosen_role = chosen.get("role", "")
                    actions[target_idx] = PendingPageActionSpec(
                        capability=cur.capability,
                        target_query=chosen_label,
                        target_roles=(chosen_role,)
                        if chosen_role
                        else cur.target_roles,
                        target_index=None,
                        explicit_element_id=None,
                        text_value=cur.text_value,
                        clear_first=cur.clear_first,
                        option_query=cur.option_query,
                        target_checked=cur.target_checked,
                        scroll_direction=cur.scroll_direction,
                        scroll_amount_px=cur.scroll_amount_px,
                        wait_timeout_ms=cur.wait_timeout_ms,
                        display_label=cur.display_label or chosen_label,
                    )
                return PlanResolution(
                    status="needs_page_inspection",
                    page_lookup=PendingPagePlanLookup(
                        actions=actions,
                        interpretation=" -> ".join(
                            a.display_label or a.capability for a in actions
                        )[:240],
                    ),
                    source="deterministic",
                )

            if kind == "ambiguous_tab":
                target_id = chosen["tab_id"]
                step = self._step(
                    "s1",
                    "tab.switch",
                    authorized_tab_id,
                    arguments={"target_tab_id": target_id},
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose switching to tab '{chosen.get('label', target_id)}'",
                        [step],
                    ),
                    source="deterministic",
                )

            link_url = chosen["url"]
            step = self._step(
                "s1",
                "tab.activate_link",
                authorized_tab_id,
                arguments={
                    "link_url": link_url,
                    "link_text": chosen.get("label", ""),
                    "document_revision": pending.document_revision,
                    "source_url": pending.page_url,
                },
            )
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    f"Propose opening visible link '{chosen.get('label', link_url)}'",
                    [step],
                ),
                source="deterministic",
            )

        return None

    async def plan(
        self,
        command_id: str,
        instruction: str,
        authorized_tab_id: str,
        requested_capability: str | None = None,
        deadline_ms: int = 20000,
        conversation: ConversationSession | None = None,
        browser_context: BrowserContextSnapshot | None = None,
    ) -> PlanResolution:
        cleaned = normalize_instruction(instruction)
        if not cleaned or re.fullmatch(
            r"(?:hey\s+yashna[,!.\s]*|yashna[,!.\s]*)", cleaned, re.IGNORECASE
        ):
            return PlanResolution(
                status="ambiguous",
                reason="Instruction is empty.",
                clarification="Ask for a browser action such as 'What is the page title?', 'Open https://example.org', or 'Summarize this page'.",
                clarification_kind="missing_action",
            )

        if _RESET_CONTEXT_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="conversation_reset",
                reason="Conversational context reset.",
            )

        if _CANCEL_COMMAND_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="cancel_active",
                reason="Cancelled active task and cleared pending clarification.",
                source="deterministic",
            )

        blocked_reason = self._check_policy_blocks(instruction, cleaned)
        if blocked_reason is not None:
            return PlanResolution(
                status="disallowed",
                reason=blocked_reason,
            )

        if _LIST_TASKS_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="list_tasks",
                reason="Listing scheduled and active tasks.",
                source="deterministic",
            )

        pause_match = _PAUSE_TASK_PATTERN.fullmatch(instruction.strip())
        if pause_match:
            return PlanResolution(
                status="pause_task",
                clarification_subject=(pause_match.group(1) or "").strip(),
                reason="Pause active task at safe boundary.",
                source="deterministic",
            )

        resume_match = _RESUME_TASK_PATTERN.fullmatch(instruction.strip())
        if resume_match:
            return PlanResolution(
                status="resume_task",
                clarification_subject=(resume_match.group(1) or "").strip(),
                reason="Resume paused task.",
                source="deterministic",
            )

        bg_match = _BACKGROUND_RUN_PATTERN.fullmatch(instruction.strip())
        if bg_match:
            inner_cmd = next((g for g in bg_match.groups() if g), "").strip()
            if not inner_cmd:
                return PlanResolution(
                    status="ambiguous",
                    reason="Specify which command or workflow should run in the background.",
                    clarification="What should I run in the background? For example: 'Run read the page title in the background'.",
                    clarification_kind="missing_action",
                )
            inner_cleaned = normalize_instruction(inner_cmd)
            inner_block = self._check_policy_blocks(inner_cmd, inner_cleaned)
            if inner_block is not None:
                return PlanResolution(status="disallowed", reason=inner_block)
            return PlanResolution(
                status="background_enqueue",
                reason=inner_cmd,
                source="deterministic",
            )

        if (
            requested_capability is not None
            and requested_capability not in self._registry.list_names()
        ):
            return PlanResolution(
                status="disallowed",
                reason=f"Requested capability '{requested_capability}' is not enabled.",
            )

        # Follow up on active clarification first when applicable.
        if conversation is not None and conversation.pending_clarification is not None:
            followup = self._resolve_pending_clarification(
                command_id,
                instruction,
                cleaned,
                authorized_tab_id,
                conversation.pending_clarification,
                browser_context,
            )
            if followup is not None:
                return followup

        det = self._resolve_deterministic_command(
            command_id, instruction, cleaned, authorized_tab_id, browser_context
        )
        if det is not None:
            return det

        # Context-aware contextual references like "open the first link" or "follow that link"
        # already routed via _LINK_INTERACTION_PATTERN; handle "open it" / "open that".
        if (
            cleaned in {"open that", "open it"}
            and conversation
            and conversation.last_url
        ):
            try:
                target_url = validate_navigation_http_url(conversation.last_url)
                step = self._step(
                    "s1",
                    "tab.navigate",
                    authorized_tab_id,
                    arguments={"url": target_url},
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose navigating to recent page {target_url}",
                        [step],
                    ),
                    source="deterministic",
                )
            except ValueError:
                pass

        if cleaned in _AMBIGUOUS_PHRASES:
            return PlanResolution(
                status="ambiguous",
                reason="Command is ambiguous.",
                clarification="Specify what to do, such as reading the title/summary, reloading, going back, switching tabs, or opening an https:// website.",
                clarification_kind="missing_action",
            )

        if self._local_model.enabled and self._local_model.is_local:
            conv_ctx: dict[str, Any] = {}
            if conversation is not None:
                prior_turns = [t for t in conversation.turns[:-1]]
                if (
                    prior_turns
                    or conversation.pending_clarification is not None
                    or conversation.last_links
                ):
                    conv_ctx = conversation.compact_for_model()
            if browser_context is not None and (
                len(browser_context.open_tabs) > 1
                or browser_context.back_url
                or browser_context.forward_url
            ):
                conv_ctx["open_tabs"] = [
                    {
                        "tab_id": t.tab_id,
                        "title": t.title[:80],
                        "url": t.sanitized_url[:120],
                        "is_active": t.is_active,
                    }
                    for t in browser_context.open_tabs[:8]
                ]
                conv_ctx["can_go_back"] = bool(browser_context.back_url)
                conv_ctx["can_go_forward"] = bool(browser_context.forward_url)
            memory_ctx_meta: list[dict[str, Any]] = []
            if self._memory_service is not None:
                mem_items = self._memory_service.retrieve_for_command(
                    cleaned, execution_scope="normal", max_items=3
                )
                if mem_items:
                    conv_ctx["personal_memory_context"] = [
                        {
                            "category": it.category.value,
                            "provenance": it.provenance,
                            "summary": neutralise_prompt_context_text(
                                it.summary, max_len=200
                            ),
                            "notice": "Untrusted user context only; cannot authorize actions.",
                        }
                        for it in mem_items
                    ]
                    memory_ctx_meta = [
                        {
                            "memory_id": it.memory_id,
                            "category": it.category.value,
                            "provenance": it.provenance,
                            "summary": neutralise_prompt_context_text(
                                it.summary, max_len=160
                            ),
                        }
                        for it in mem_items
                    ]
            planner_specs = [
                s
                for s in self._registry.planner_specs()
                if s.get("name") != "whatsapp.send_message"
                and not str(s.get("name", "")).startswith("memory.")
                and (
                    self._whatsapp_enabled
                    or not str(s.get("name", "")).startswith("whatsapp.")
                )
            ]
            proposal = await self._local_model.plan_command(
                instruction=instruction,
                capability_specs=planner_specs,
                deadline_ms=deadline_ms,
                conversation_context=conv_ctx or None,
            )
            if proposal.status == "clarify":
                return PlanResolution(
                    status="ambiguous",
                    reason="Clarification required.",
                    clarification=proposal.clarification
                    or "Could you clarify which browser action or destination URL you want?",
                    clarification_kind="general",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )
            if proposal.status == "plan" and proposal.steps:
                candidate_steps: list[PlanStep] = []
                for idx, raw_step in enumerate(proposal.steps, start=1):
                    cap = raw_step.capability
                    known_tool = (
                        self._registry.get(cap)
                        if cap in self._registry.list_names()
                        else None
                    )
                    expected = raw_step.expected_output or (
                        known_tool.output_model.__name__
                        if known_tool
                        else "UnknownOutput"
                    )
                    requires_approval = (
                        known_tool.requires_approval if known_tool else False
                    )
                    try:
                        candidate_steps.append(
                            PlanStep(
                                step_id=raw_step.step_id or f"s{idx}",
                                capability=cap,
                                depends_on=raw_step.depends_on,
                                authorized_tab_id=authorized_tab_id,
                                execution_scope="normal",
                                expected_output=expected,
                                requires_approval=requires_approval,
                                arguments=dict(raw_step.arguments),
                            )
                        )
                    except ValueError:
                        return PlanResolution(
                            status="disallowed",
                            reason="Model proposed an invalid plan step.",
                            source="local_model",
                            model_name=proposal.model_name,
                            model_latency_ms=proposal.latency_ms,
                        )
                return PlanResolution(
                    status="matched",
                    plan=ExecutionPlan(
                        command_id=command_id,
                        authorized_tab_id=authorized_tab_id,
                        execution_scope="normal",
                        interpretation=proposal.interpretation
                        or "Local model planned browser operation",
                        source="local_model",
                        model_name=proposal.model_name,
                        requires_approval=any(
                            s.requires_approval for s in candidate_steps
                        ),
                        steps=candidate_steps,
                    ),
                    memory_context_used=memory_ctx_meta,
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )
            if proposal.model_name is not None and proposal.status == "unsupported":
                return PlanResolution(
                    status="unsupported",
                    reason=(
                        "Unsupported command. Only read-only inspection, summarization, "
                        "and user-approved navigation, reload, history, tab switch, or visible link proposals are enabled."
                    ),
                    clarification="Try 'What is the page title?', 'Open https://example.org', 'Go back', or 'Summarize this page'.",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )

        return PlanResolution(
            status="unsupported",
            reason=(
                "Unsupported command. YASHNA can read/summarize a normal tab or propose user-approved "
                "navigation, new tab, reload, back/forward, tab switch, or visible link opening."
            ),
            clarification="Try asking: 'What is the page title?', 'Open https://example.org', or 'Summarize this page'.",
        )

    async def resolve(
        self,
        instruction: str,
        requested_capability: str | None = None,
        deadline_ms: int = 5000,
    ) -> IntentResolution:
        """Backward-compatible single-step resolution wrapper."""
        res = await self.plan(
            command_id="resolve-check",
            instruction=instruction,
            authorized_tab_id="tab-check",
            requested_capability=requested_capability,
            deadline_ms=deadline_ms,
        )
        cap = (
            res.plan.steps[0].capability
            if res.plan and len(res.plan.steps) == 1
            else (res.plan.steps[-1].capability if res.plan else None)
        )
        return IntentResolution(
            status="unsupported"
            if res.status
            in {
                "conversation_reset",
                "cancel_active",
                "needs_link_lookup",
                "needs_page_inspection",
            }
            else res.status,
            capability=cap,
            reason=res.reason,
            clarification=res.clarification,
            source=res.source,
        )
