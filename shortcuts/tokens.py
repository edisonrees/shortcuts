"""Value serialization for shortcut action parameters.

Shortcuts stores an action parameter in one of a handful of shapes:

* a bare plist value (``"hello"``, ``42``, ``True``, a dict, or raw ``bytes``);
* a **token attachment** — a reference to a variable or to another action's
  output, wrapped as ``WFTextTokenAttachment``;
* a **token string** — text with tokens embedded at specific character
  offsets, wrapped as ``WFTextTokenString``;
* a **dictionary field** — an ordered key/value table, wrapped as
  ``WFDictionaryFieldValue``.

This module models those shapes. :func:`serialize` turns any Python value into
the right one, so action helpers can accept plain strings and variables
interchangeably.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from .constants import (
    OBJECT_REPLACEMENT_CHARACTER,
    AggrandizementType,
    ItemType,
    SerializationType,
    TokenType,
)

__all__ = [
    "Token",
    "Variable",
    "OutputRef",
    "SpecialVariable",
    "ShortcutInput",
    "AskEachTime",
    "Clipboard",
    "CurrentDate",
    "Text",
    "DictionaryValue",
    "serialize",
    "utf16_len",
]


def utf16_len(text: str) -> int:
    """Length of *text* in UTF-16 code units.

    Shortcuts records attachment positions as ``NSRange``s, which count UTF-16
    code units — not Python characters. The two differ for anything outside the
    Basic Multilingual Plane, most commonly emoji.
    """
    return len(text.encode("utf-16-le")) // 2


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------


class Token:
    """A reference to a value that only exists while the shortcut runs.

    Subclasses supply :meth:`payload`; this base class adds the aggrandizement
    ("get property of", "coerce to type") machinery that is common to all of
    them, and the two wrappers Shortcuts uses to embed a token in a parameter.
    """

    def __init__(self, aggrandizements: Sequence[Mapping[str, Any]] = ()) -> None:
        self.aggrandizements: list[dict[str, Any]] = [dict(a) for a in aggrandizements]

    # -- subclass hook ------------------------------------------------------

    def payload(self) -> dict[str, Any]:
        """The token's own fields, without aggrandizements."""
        raise NotImplementedError

    def _replace(self, aggrandizements: Sequence[Mapping[str, Any]]) -> "Token":
        """Return a copy of this token carrying *aggrandizements*."""
        raise NotImplementedError

    # -- aggrandizements ----------------------------------------------------

    def _with(self, aggrandizement: Mapping[str, Any]) -> "Token":
        return self._replace([*self.aggrandizements, aggrandizement])

    def property(self, name: str) -> "Token":
        """Get a named property of this value, e.g. ``"File Size"``, ``"Name"``."""
        return self._with(
            {"Type": AggrandizementType.PROPERTY.value, "PropertyName": name}
        )

    def key(self, name: str) -> "Token":
        """Get ``name`` out of this value, treating it as a dictionary."""
        return self._with(
            {
                "Type": AggrandizementType.DICTIONARY_VALUE.value,
                "DictionaryKey": name,
            }
        )

    def coerce(self, content_item_class: str) -> "Token":
        """Coerce this value to another type, e.g. ``"WFStringContentItem"``."""
        return self._with(
            {
                "Type": AggrandizementType.COERCION.value,
                "CoercionItemClass": content_item_class,
            }
        )

    def date_format(
        self, date_format: str = "Custom", format_string: str | None = None
    ) -> "Token":
        """Format this value as a date."""
        aggrandizement: dict[str, Any] = {
            "Type": AggrandizementType.DATE_FORMAT.value,
            "WFDateFormatStyle": date_format,
        }
        if format_string is not None:
            aggrandizement["WFISO8601IncludeTime"] = False
            aggrandizement["WFDateFormat"] = format_string
        return self._with(aggrandizement)

    # -- serialization ------------------------------------------------------

    def token_dict(self) -> dict[str, Any]:
        """The raw token dict, as it appears inside a serialized parameter."""
        token = self.payload()
        if self.aggrandizements:
            token["Aggrandizements"] = [dict(a) for a in self.aggrandizements]
        return token

    def serialize(self) -> dict[str, Any]:
        """Wrap this token as a standalone ``WFTextTokenAttachment`` parameter."""
        return {
            "Value": self.token_dict(),
            "WFSerializationType": SerializationType.TEXT_TOKEN_ATTACHMENT.value,
        }

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return f"<{type(self).__name__} {self.payload()}>"

    __repr__ = __str__


class Variable(Token):
    """A named variable, created by a "Set Variable" action."""

    def __init__(self, name: str, aggrandizements: Sequence[Mapping[str, Any]] = ()):
        super().__init__(aggrandizements)
        self.name = name

    def payload(self) -> dict[str, Any]:
        return {"Type": TokenType.VARIABLE.value, "VariableName": self.name}

    def _replace(self, aggrandizements: Sequence[Mapping[str, Any]]) -> "Variable":
        return Variable(self.name, aggrandizements)


class OutputRef(Token):
    """The output of an earlier action, referenced by that action's UUID.

    ``output_name`` is the label Shortcuts shows for the magic variable (e.g.
    ``"Dictated Text"``, ``"Contents of URL"``). It is cosmetic — the UUID is
    what actually binds the reference — but Shortcuts always writes one, so the
    action helpers supply the correct label for each action.
    """

    def __init__(
        self,
        output_uuid: str,
        output_name: str = "Result",
        aggrandizements: Sequence[Mapping[str, Any]] = (),
    ):
        super().__init__(aggrandizements)
        self.output_uuid = output_uuid
        self.output_name = output_name

    def payload(self) -> dict[str, Any]:
        return {
            "Type": TokenType.ACTION_OUTPUT.value,
            "OutputUUID": self.output_uuid,
            "OutputName": self.output_name,
        }

    def _replace(self, aggrandizements: Sequence[Mapping[str, Any]]) -> "OutputRef":
        return OutputRef(self.output_uuid, self.output_name, aggrandizements)


class SpecialVariable(Token):
    """One of the built-in variables — shortcut input, clipboard, date, ..."""

    def __init__(
        self,
        token_type: TokenType | str,
        aggrandizements: Sequence[Mapping[str, Any]] = (),
    ):
        super().__init__(aggrandizements)
        self.token_type = (
            token_type.value if isinstance(token_type, TokenType) else token_type
        )

    def payload(self) -> dict[str, Any]:
        return {"Type": self.token_type}

    def _replace(
        self, aggrandizements: Sequence[Mapping[str, Any]]
    ) -> "SpecialVariable":
        return SpecialVariable(self.token_type, aggrandizements)


def ShortcutInput() -> SpecialVariable:
    """The input passed into the shortcut."""
    return SpecialVariable(TokenType.EXTENSION_INPUT)


def AskEachTime() -> SpecialVariable:
    """Prompt for this value every time the shortcut runs."""
    return SpecialVariable(TokenType.ASK_EACH_TIME)


def Clipboard() -> SpecialVariable:
    """The current clipboard contents."""
    return SpecialVariable(TokenType.CLIPBOARD)


def CurrentDate() -> SpecialVariable:
    """The current date and time."""
    return SpecialVariable(TokenType.CURRENT_DATE)


# ---------------------------------------------------------------------------
# Text with embedded tokens
# ---------------------------------------------------------------------------


class Text:
    """Text with tokens interpolated into it.

    Build one from alternating strings and tokens::

        Text("Hello, ", name_var, "! You have ", count, " messages.")

    When serialized, each token becomes a single ``OBJECT REPLACEMENT
    CHARACTER`` in the string and an entry in ``attachmentsByRange`` keyed by
    its ``{location, length}`` range. A :class:`Text` with no tokens serializes
    to a plain string, which is what Shortcuts itself writes.
    """

    def __init__(self, *parts: "str | Token | Text | Any") -> None:
        self.parts: list[str | Token] = []
        for part in parts:
            self.append(part)

    def append(self, part: "str | Token | Text | Any") -> "Text":
        """Append a string, a token, or another :class:`Text` to this text."""
        if isinstance(part, Text):
            self.parts.extend(part.parts)
        elif isinstance(part, Token):
            self.parts.append(part)
        elif isinstance(part, str):
            if part:
                self.parts.append(part)
        else:
            self.parts.append(str(part))
        return self

    def __add__(self, other: "str | Token | Text") -> "Text":
        return Text(*self.parts).append(other)

    def __iadd__(self, other: "str | Token | Text") -> "Text":
        return self.append(other)

    @property
    def tokens(self) -> list[Token]:
        return [p for p in self.parts if isinstance(p, Token)]

    def to_string(self) -> str:
        """The literal string, with a placeholder character per token."""
        return "".join(
            OBJECT_REPLACEMENT_CHARACTER if isinstance(p, Token) else p
            for p in self.parts
        )

    def serialize(self) -> "str | dict[str, Any]":
        """Serialize to a plain string, or to a ``WFTextTokenString``."""
        if not self.tokens:
            return self.to_string()

        attachments: dict[str, Any] = {}
        location = 0
        for part in self.parts:
            if isinstance(part, Token):
                attachments[f"{{{location}, 1}}"] = part.token_dict()
                location += 1
            else:
                location += utf16_len(part)

        return {
            "Value": {
                "string": self.to_string(),
                "attachmentsByRange": attachments,
            },
            "WFSerializationType": SerializationType.TEXT_TOKEN_STRING.value,
        }

    # -- parsing ------------------------------------------------------------

    _RANGE_RE = re.compile(r"\{\s*(\d+)\s*,\s*(\d+)\s*\}")

    @classmethod
    def parse(cls, value: Any) -> "Text":
        """Rebuild a :class:`Text` from a serialized parameter value."""
        if isinstance(value, str):
            return cls(value)
        if not isinstance(value, Mapping):
            return cls(str(value))

        inner = value.get("Value", value)
        string = inner.get("string", "")
        attachments = inner.get("attachmentsByRange") or {}

        placed: list[tuple[int, Token]] = []
        for range_key, token in attachments.items():
            match = cls._RANGE_RE.match(range_key)
            if not match:
                continue
            placed.append((int(match.group(1)), parse_token(token)))
        placed.sort(key=lambda item: item[0])

        # Offsets are UTF-16 code units; walk the string in those units too.
        units = string.encode("utf-16-le")
        text = cls()
        cursor = 0
        for location, token in placed:
            if location > cursor:
                text.append(units[cursor * 2 : location * 2].decode("utf-16-le"))
            text.append(token)
            cursor = location + 1
        if cursor * 2 < len(units):
            text.append(units[cursor * 2 :].decode("utf-16-le"))
        return text

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return f"Text({self.to_string()!r})"

    __repr__ = __str__


def parse_token(token: Mapping[str, Any]) -> Token:
    """Rebuild a :class:`Token` from its serialized dict."""
    aggrandizements = token.get("Aggrandizements", ())
    token_type = token.get("Type")
    if token_type == TokenType.VARIABLE.value:
        return Variable(token.get("VariableName", ""), aggrandizements)
    if token_type == TokenType.ACTION_OUTPUT.value:
        return OutputRef(
            token.get("OutputUUID", ""),
            token.get("OutputName", "Result"),
            aggrandizements,
        )
    return SpecialVariable(token_type or "", aggrandizements)


# ---------------------------------------------------------------------------
# Dictionary fields
# ---------------------------------------------------------------------------


class DictionaryValue:
    """An ordered key/value table, as used by HTTP headers, JSON bodies, etc.

    Keys and values may be plain strings or :class:`Text`/:class:`Token`
    objects; nested dicts and lists are supported.
    """

    def __init__(self, items: Mapping[str, Any] | Iterable[tuple[str, Any]] = ()):
        self.items: list[tuple[Any, Any]] = list(
            items.items() if isinstance(items, Mapping) else items
        )

    def set(self, key: Any, value: Any) -> "DictionaryValue":
        self.items.append((key, value))
        return self

    def serialize(self) -> dict[str, Any]:
        return {
            "Value": {
                "WFDictionaryFieldValueItems": [
                    _dictionary_item(key, value) for key, value in self.items
                ]
            },
            "WFSerializationType": SerializationType.DICTIONARY_FIELD_VALUE.value,
        }


def _as_text_token_string(value: Any) -> dict[str, Any]:
    """Serialize *value* as a ``WFTextTokenString``, even when it has no tokens.

    Dictionary keys and values always use the wrapped form, unlike ordinary
    parameters where a bare string is allowed.
    """
    text = value if isinstance(value, Text) else Text(value)
    serialized = text.serialize()
    if isinstance(serialized, str):
        return {
            "Value": {"string": serialized},
            "WFSerializationType": SerializationType.TEXT_TOKEN_STRING.value,
        }
    return serialized


def _dictionary_item(key: Any, value: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"WFKey": _as_text_token_string(key)}

    if isinstance(value, bool):
        item["WFItemType"] = ItemType.BOOLEAN.value
        item["WFValue"] = {
            "Value": value,
            "WFSerializationType": SerializationType.NUMBER_SUBSTITUTABLE_STATE.value,
        }
    elif isinstance(value, (int, float)):
        item["WFItemType"] = ItemType.NUMBER.value
        item["WFValue"] = {
            "Value": _as_text_token_string(str(value)),
            "WFSerializationType": SerializationType.NUMBER_SUBSTITUTABLE_STATE.value,
        }
    elif isinstance(value, Mapping):
        item["WFItemType"] = ItemType.DICTIONARY.value
        item["WFValue"] = {
            "Value": {"Value": DictionaryValue(value).serialize()["Value"]},
            "WFSerializationType": SerializationType.DICTIONARY_FIELD_VALUE.value,
        }
    elif isinstance(value, DictionaryValue):
        item["WFItemType"] = ItemType.DICTIONARY.value
        item["WFValue"] = {
            "Value": {"Value": value.serialize()["Value"]},
            "WFSerializationType": SerializationType.DICTIONARY_FIELD_VALUE.value,
        }
    elif isinstance(value, (list, tuple)):
        item["WFItemType"] = ItemType.ARRAY.value
        item["WFValue"] = [_dictionary_item("", element) for element in value]
    else:
        item["WFItemType"] = ItemType.TEXT.value
        item["WFValue"] = _as_text_token_string(value)

    return item


# ---------------------------------------------------------------------------
# Generic parameter serialization
# ---------------------------------------------------------------------------


def serialize(value: Any) -> Any:
    """Serialize any supported Python value into an action-parameter value.

    ``str``/``int``/``float``/``bool``/``bytes`` pass through unchanged;
    :class:`Token`, :class:`Text` and :class:`DictionaryValue` serialize into
    their wrapped forms; dicts and lists are serialized element-wise.
    """
    if isinstance(value, (Token, Text, DictionaryValue)):
        return value.serialize()
    if isinstance(value, Mapping):
        # A dict that already looks serialized is passed through untouched, so
        # callers can drop in raw plist fragments.
        if "WFSerializationType" in value:
            return dict(value)
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [serialize(v) for v in value]
    return value
