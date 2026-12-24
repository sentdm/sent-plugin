#!/usr/bin/env python3
"""Lint the JSON body sent to ``POST /v3/templates``.

This validator intentionally accepts the Sent v3 request contract, not Meta's
Cloud API ``components[]`` format. Meta payloads are useful reference material,
but must be labelled and converted before they are sent to Sent.

Exit codes:
    0 - valid template payload (warnings may be printed)
    1 - invalid payload or unreadable/malformed input
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


TOP_LEVEL_FIELDS = {
    "name",
    "auto_create_for_sp",
    "category",
    "language",
    "definition",
    "creation_source",
    "submit_for_review",
    "sandbox",
}
CREATE_UNSUPPORTED_FIELDS = {"channels", "body", "header", "buttons", "components"}
VALID_CATEGORIES = {"UTILITY", "MARKETING", "AUTHENTICATION"}
BODY_LIMITS = {"multiChannel": 1024, "sms": 1024, "whatsapp": 1024, "rcs": 3072, "mms": 1600}
VALID_BUTTON_TYPES = {"QUICK_REPLY", "URL", "VOICE_CALL", "PHONE_NUMBER", "COPY_CODE"}
BUTTON_LIMITS = {
    "QUICK_REPLY": 10,
    "URL": 2,
    "VOICE_CALL": 1,
    "PHONE_NUMBER": 1,
    "COPY_CODE": 1,
}
LANGUAGE_RE = re.compile(r"^[a-z]{2}(?:_[A-Z]{2})?$")
PLACEHOLDER_RE = re.compile(r"\{\{(\d+):(variable|link|media)\}\}")
ANY_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}")
PROMO_WARN_PHRASES = (
    "buy now",
    "limited time",
    "special offer",
    "discount",
    "sale",
    "free shipping",
)
PROMO_FAIL_PHRASES = ("click here to purchase",)


class LintResult:
    def __init__(self) -> None:
        self.errors: list[tuple[str, str]] = []
        self.warnings: list[tuple[str, str]] = []

    def error(self, field: str, message: str) -> None:
        self.errors.append((field, message))

    def warn(self, field: str, message: str) -> None:
        self.warnings.append((field, message))

    @property
    def failed(self) -> bool:
        return bool(self.errors)


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _reject_unknown_fields(
    value: dict[str, Any], allowed: set[str], field: str, result: LintResult
) -> None:
    for key in sorted(set(value) - allowed):
        result.error(f"{field}.{key}" if field else key, "field is not part of the Sent v3 request contract")


def _check_variable(
    variable: Any,
    field: str,
    expected_kind: str | None,
    result: LintResult,
) -> int | None:
    if not isinstance(variable, dict):
        result.error(field, "variable must be an object")
        return None
    for key in ("id", "name", "type", "props"):
        if key not in variable:
            result.error(f"{field}.{key}", "missing required variable field")
    variable_id = variable.get("id")
    if not isinstance(variable_id, int) or variable_id < 0:
        result.error(f"{field}.id", "must be a non-negative integer")
        variable_id = None
    if not _nonempty(variable.get("name")):
        result.error(f"{field}.name", "must be a non-empty string")
    kind = variable.get("type")
    if kind not in {"variable", "link", "media"}:
        result.error(f"{field}.type", "must be variable, link, or media")
    elif expected_kind is not None and kind != expected_kind:
        result.error(f"{field}.type", f"placeholder declares {expected_kind!r}, but variable declares {kind!r}")
    props = variable.get("props")
    if not isinstance(props, dict):
        result.error(f"{field}.props", "must be an object")
    elif not _nonempty(props.get("sample")):
        result.error(f"{field}.props.sample", "must be a non-empty review and preview sample")
    return variable_id


def _length(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def _check_mms(content: dict, field: str, result: LintResult) -> None:
    subject = content.get("subject")
    if subject is not None and (not isinstance(subject, str) or _length(subject) > 80):
        result.error(f"{field}.subject", "must be a string of at most 80 characters")
    media = content.get("media")
    if media is None:
        return
    if not isinstance(media, list) or len(media) > 1:
        result.error(f"{field}.media", "expected an array with at most one attachment")
        return
    for item in media:
        if not isinstance(item, dict):
            result.error(f"{field}.media", "expected a media object")
            continue
        _reject_unknown_fields(item, {"url", "mediaType"}, f"{field}.media[0]", result)
        if item.get("mediaType") not in (None, "image", "video", "document", "contact"):
            result.error(f"{field}.media[0].mediaType", "unsupported MMS media type")
        url = item.get("url")
        try:
            parsed = urlsplit(url if isinstance(url, str) else "")
            valid = (parsed.scheme == "https" and parsed.hostname and parsed.username is None
                     and "{{" not in url and not any(c.isspace() for c in url))
            if valid:
                try:
                    ip_address(parsed.hostname)
                except ValueError:
                    pass
                else:
                    valid = False
        except ValueError:
            valid = False
        if not valid:
            result.error(f"{field}.media[0].url", "expected a fixed public HTTPS URL on a hostname")


def _check_content(content: Any, field: str, result: LintResult, channel: str | None = None) -> None:
    if not isinstance(content, dict):
        result.error(field, "must be an object")
        return
    allowed = {"type", "template", "variables"}
    if channel == "mms":
        allowed.update({"subject", "media"})
        _check_mms(content, field, result)
    _reject_unknown_fields(content, allowed, field, result)
    template = content.get("template")
    media_only = channel == "mms" and content.get("media") and template in (None, "")
    if media_only:
        template = ""
    elif not _nonempty(template):
        result.error(f"{field}.template", "must be a non-empty string")
        return
    if channel and _length(template) > BODY_LIMITS[channel]:
        result.error(f"{field}.template", f"body exceeds the {BODY_LIMITS[channel]:,}-character limit ({_length(template)})")
    if channel == "mms" and isinstance(content.get("subject"), str):
        template += "\n" + content["subject"]

    placeholders = [(int(match.group(1)), match.group(2)) for match in PLACEHOLDER_RE.finditer(template)]
    malformed = [match.group(0) for match in ANY_PLACEHOLDER_RE.finditer(template) if not PLACEHOLDER_RE.fullmatch(match.group(0))]
    if malformed:
        result.error(
            f"{field}.template",
            "use Sent placeholders such as '{{0:variable}}'; malformed: " + ", ".join(malformed),
        )

    variables = content.get("variables", [])
    if variables is None:
        variables = []
    if not isinstance(variables, list):
        result.error(f"{field}.variables", "must be an array")
        return

    expected = {variable_id: kind for variable_id, kind in placeholders}
    if len(expected) != len(set(placeholders)):
        result.error(f"{field}.template", "one placeholder id cannot be reused with different types")
    actual_ids: list[int] = []
    for index, variable in enumerate(variables):
        variable_id = variable.get("id") if isinstance(variable, dict) else None
        checked_id = _check_variable(
            variable,
            f"{field}.variables[{index}]",
            expected.get(variable_id) if isinstance(variable_id, int) else None,
            result,
        )
        if checked_id is not None:
            actual_ids.append(checked_id)
    duplicates = [str(key) for key, count in Counter(actual_ids).items() if count > 1]
    if duplicates:
        result.error(f"{field}.variables", "duplicate variable ids: " + ", ".join(duplicates))
    missing = sorted(set(expected) - set(actual_ids))
    extra = sorted(set(actual_ids) - set(expected))
    if missing:
        result.error(f"{field}.variables", f"missing definitions for placeholder ids {missing}")
    if extra:
        result.error(f"{field}.variables", f"variables without matching placeholders: {extra}")


def _check_header_or_footer(value: Any, field: str, limit: int, result: LintResult) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        result.error(field, "must be an object or null")
        return
    _reject_unknown_fields(value, {"type", "template", "variables"}, field, result)
    template = value.get("template")
    if not isinstance(template, str):
        result.error(f"{field}.template", "must be a string")
        return
    if _length(template) > limit:
        result.error(f"{field}.template", f"exceeds the {limit}-character limit")
    if field.endswith("footer") and (ANY_PLACEHOLDER_RE.search(template) or value.get("variables")):
        result.error(field, "footer variables are not supported")
    elif field.endswith("header"):
        _check_content({"template": template, "variables": value.get("variables", [])}, field, result)


def _check_button(button: Any, index: int, result: LintResult) -> str | None:
    field = f"definition.buttons[{index}]"
    if not isinstance(button, dict):
        result.error(field, "button must be an object")
        return None
    _reject_unknown_fields(button, {"id", "type", "props"}, field, result)
    button_type = button.get("type")
    if button_type not in VALID_BUTTON_TYPES:
        result.error(f"{field}.type", f"must be one of {sorted(VALID_BUTTON_TYPES)}")
        return None
    props = button.get("props")
    if not isinstance(props, dict):
        result.error(f"{field}.props", "must be an object")
        return button_type
    text = props.get("text")
    if not _nonempty(text) or len(text) > 25:
        result.error(f"{field}.props.text", "must be 1–25 characters")
    if button_type == "QUICK_REPLY" and not _nonempty(props.get("quickReplyType")):
        result.error(f"{field}.props.quickReplyType", "is required for QUICK_REPLY")
    elif button_type == "URL":
        if not _nonempty(props.get("urlType")):
            result.error(f"{field}.props.urlType", "is required for URL")
        if not _nonempty(props.get("url")):
            result.error(f"{field}.props.url", "is required for URL")
    elif button_type in {"VOICE_CALL", "PHONE_NUMBER"}:
        if not _nonempty(props.get("countryCode")):
            result.error(f"{field}.props.countryCode", f"is required for {button_type}")
        if not _nonempty(props.get("phoneNumber")):
            result.error(f"{field}.props.phoneNumber", f"is required for {button_type}")
    elif button_type == "COPY_CODE" and not _nonempty(props.get("offerCode")):
        result.error(f"{field}.props.offerCode", "is required for COPY_CODE")
    return button_type


def _check_definition(payload: dict[str, Any], result: LintResult) -> None:
    definition = payload.get("definition")
    if not isinstance(definition, dict):
        result.error("definition", "required and must be an object")
        return
    _reject_unknown_fields(
        definition,
        {"header", "body", "footer", "buttons", "definitionVersion", "authenticationConfig"},
        "definition",
        result,
    )
    category = payload.get("category")
    body = definition.get("body")
    if not isinstance(body, dict):
        result.error("definition.body", "required and must be an object")
    else:
        _reject_unknown_fields(body, set(BODY_LIMITS), "definition.body", result)
        base = {key for key in ("multiChannel", "sms", "whatsapp") if body.get(key) is not None}
        if base not in ({"multiChannel"}, {"sms", "whatsapp"}):
            result.error("definition.body", "use multiChannel alone or both sms and whatsapp")
        for channel, content in body.items():
            if channel in BODY_LIMITS and content is not None:
                field = f"definition.body.{channel}"
                _check_content(content, field, result, channel)
                text = content.get("template") if isinstance(content, dict) else None
                if category == "UTILITY" and isinstance(text, str):
                    for phrase in PROMO_FAIL_PHRASES:
                        if phrase in text.lower():
                            result.error(f"{field}.template", f"UTILITY body contains promotional phrase {phrase!r}")
                    for phrase in PROMO_WARN_PHRASES:
                        if phrase in text.lower():
                            result.warn(f"{field}.template", f"Meta may reclassify promotional phrase {phrase!r} as MARKETING")

    _check_header_or_footer(definition.get("header"), "definition.header", 60, result)
    _check_header_or_footer(definition.get("footer"), "definition.footer", 60, result)

    buttons = definition.get("buttons", [])
    if buttons is None:
        buttons = []
    if not isinstance(buttons, list):
        result.error("definition.buttons", "must be an array or null")
        buttons = []
    elif len(buttons) > 10:
        result.error("definition.buttons", f"at most 10 buttons are allowed, got {len(buttons)}")
    counts = Counter(filter(None, (_check_button(button, index, result) for index, button in enumerate(buttons))))
    for button_type, limit in BUTTON_LIMITS.items():
        if counts[button_type] > limit:
            result.error("definition.buttons", f"{button_type} allows at most {limit}, got {counts[button_type]}")

    authentication = definition.get("authenticationConfig")
    if authentication is not None:
        if category != "AUTHENTICATION":
            result.error("definition.authenticationConfig", "is only valid for AUTHENTICATION templates")
        if not isinstance(authentication, dict):
            result.error("definition.authenticationConfig", "must be an object or null")
        else:
            _reject_unknown_fields(
                authentication,
                {"addSecurityRecommendation", "codeExpirationMinutes"},
                "definition.authenticationConfig",
                result,
            )
            recommendation = authentication.get("addSecurityRecommendation")
            if recommendation is not None and not isinstance(recommendation, bool):
                result.error("definition.authenticationConfig.addSecurityRecommendation", "must be boolean")
            expiration = authentication.get("codeExpirationMinutes")
            if expiration is not None and (not isinstance(expiration, int) or not 1 <= expiration <= 90):
                result.error("definition.authenticationConfig.codeExpirationMinutes", "must be an integer from 1 to 90")
    if category == "AUTHENTICATION":
        if authentication is None:
            result.error("definition.authenticationConfig", "is required for AUTHENTICATION templates")
        if any(button_type != "COPY_CODE" for button_type in counts):
            result.error("definition.buttons", "AUTHENTICATION templates may only use COPY_CODE buttons")
        if counts["COPY_CODE"] != 1:
            result.error("definition.buttons", "AUTHENTICATION templates require exactly one COPY_CODE button")


def lint_template(payload: Any) -> LintResult:
    result = LintResult()
    if not isinstance(payload, dict):
        result.error("<root>", "template payload must be a JSON object")
        return result
    if "components" in payload:
        result.error(
            "components",
            "Meta Cloud API components[] is not a Sent payload; convert it to definition before POST /v3/templates",
        )
    for field in sorted(CREATE_UNSUPPORTED_FIELDS & set(payload)):
        result.error(field, "unsupported top-level create field")
    _reject_unknown_fields(payload, TOP_LEVEL_FIELDS, "", result)
    name = payload.get("name")
    if name is not None:
        if not isinstance(name, str) or _length(name.strip()) > 255:
            result.error("name", "must be a string of at most 255 characters after trimming")
        elif name.strip().casefold().startswith("sent_"):
            result.error("name", "the sent_ prefix is reserved")
    category = payload.get("category")
    if category is not None and (not isinstance(category, str) or category not in VALID_CATEGORIES):
        result.error("category", f"must be one of {sorted(VALID_CATEGORIES)} or null")
    language = payload.get("language")
    if language is not None and (not isinstance(language, str) or not LANGUAGE_RE.fullmatch(language)):
        result.error("language", "must look like en or en_US")
    for field in ("auto_create_for_sp", "submit_for_review", "sandbox"):
        if field in payload and not isinstance(payload[field], bool):
            result.error(field, "must be boolean")
    _check_definition(payload, result)

    return result


def _format(prefix: str, entries: list[tuple[str, str]]) -> str:
    return "\n".join(f"{prefix} {field}: {message}" for field, message in entries)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Sent POST /v3/templates request JSON")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.path.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"could not read {args.path}: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"invalid JSON in {args.path}: {exc}", file=sys.stderr)
        return 1
    result = lint_template(payload)
    if result.warnings:
        print(_format("WARN", result.warnings))
    if result.errors:
        print(_format("FAIL", result.errors), file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
