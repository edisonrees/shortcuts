"""The shortcut document model: actions, metadata, and file I/O."""

from __future__ import annotations

import plistlib
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from . import aea, applearchive
from .actions import ActionsMixin
from .constants import (
    ALL_INPUT_CONTENT_CLASSES,
    DEFAULT_CLIENT_VERSION,
    DEFAULT_ICON_COLOR,
    DEFAULT_ICON_GLYPH,
    DEFAULT_MINIMUM_CLIENT_VERSION,
    Color,
    ControlFlowMode,
    WorkflowType,
)
from .tokens import OutputRef, Text, serialize

__all__ = ["Icon", "Action", "Shortcut", "ImportQuestion", "WFLOW_NAME"]

#: The filename Shortcuts uses inside a signed shortcut's archive.
WFLOW_NAME = "Shortcut.wflow"


def new_uuid() -> str:
    return str(_uuid.uuid4()).upper()


def _to_signed32(value: int) -> int:
    """Shortcuts stores icon colours as signed 32-bit integers."""
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


@dataclass
class Icon:
    """A shortcut's icon: an RGBA-8 colour plus a glyph number."""

    color: int = int(DEFAULT_ICON_COLOR)
    glyph: int = DEFAULT_ICON_GLYPH

    def to_plist(self) -> dict[str, Any]:
        return {
            "WFWorkflowIconStartColor": _to_signed32(int(self.color)),
            "WFWorkflowIconGlyphNumber": int(self.glyph),
        }

    @classmethod
    def from_plist(cls, data: Mapping[str, Any]) -> "Icon":
        return cls(
            color=data.get("WFWorkflowIconStartColor", int(DEFAULT_ICON_COLOR)),
            glyph=data.get("WFWorkflowIconGlyphNumber", DEFAULT_ICON_GLYPH),
        )

    @property
    def color_name(self) -> str:
        """The name of this colour, or its hex value if it is not a standard one."""
        unsigned = int(self.color) & 0xFFFFFFFF
        for color in Color:
            if int(color) == unsigned:
                return color.name
        return f"#{unsigned:08X}"


@dataclass
class ImportQuestion:
    """A question asked once, when the shortcut is first imported.

    The answer is written into ``parameter_key`` of the action at
    ``action_index``, which is why import questions have to be added after the
    actions they point at.
    """

    action_index: int
    parameter_key: str
    text: str
    default_value: Any = ""
    category: str = "Parameter"

    def to_plist(self) -> dict[str, Any]:
        return {
            "ParameterKey": self.parameter_key,
            "Category": self.category,
            "ActionIndex": self.action_index,
            "Text": self.text,
            "DefaultValue": self.default_value,
        }

    @classmethod
    def from_plist(cls, data: Mapping[str, Any]) -> "ImportQuestion":
        return cls(
            action_index=data.get("ActionIndex", 0),
            parameter_key=data.get("ParameterKey", ""),
            text=data.get("Text", ""),
            default_value=data.get("DefaultValue", ""),
            category=data.get("Category", "Parameter"),
        )


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


@dataclass
class Action:
    """One step of a shortcut.

    ``parameters`` holds already-serialized plist values. Use
    :meth:`Shortcut.action` rather than constructing this directly, so that
    Python values get serialized for you.
    """

    identifier: str
    parameters: dict[str, Any] = field(default_factory=dict)

    @property
    def uuid(self) -> str | None:
        return self.parameters.get("UUID")

    def ensure_uuid(self) -> str:
        """Give this action a UUID if it does not have one, and return it."""
        existing = self.parameters.get("UUID")
        if existing:
            return existing
        generated = new_uuid()
        self.parameters["UUID"] = generated
        return generated

    def output(self, name: str = "Result") -> OutputRef:
        """A reference to this action's output, for use in later actions.

        ``name`` is the label Shortcuts shows for the magic variable; it does
        not affect which value is read.
        """
        return OutputRef(self.ensure_uuid(), name)

    def to_plist(self) -> dict[str, Any]:
        return {
            "WFWorkflowActionIdentifier": self.identifier,
            "WFWorkflowActionParameters": self.parameters,
        }

    @classmethod
    def from_plist(cls, data: Mapping[str, Any]) -> "Action":
        return cls(
            identifier=data.get("WFWorkflowActionIdentifier", ""),
            parameters=dict(data.get("WFWorkflowActionParameters", {})),
        )

    def __repr__(self) -> str:  # pragma: no cover - convenience only
        short = self.identifier.replace("is.workflow.actions.", "")
        return f"<Action {short} {sorted(k for k in self.parameters if k != 'UUID')}>"


# ---------------------------------------------------------------------------
# Control flow blocks
# ---------------------------------------------------------------------------


class _Block:
    """Context manager that closes a control-flow group on exit.

    This is the plain form used by ``Repeat`` loops: a start marker and an end
    marker, and nothing in between. :class:`_IfBlock` and :class:`_MenuBlock`
    add the middle markers their statements need.
    """

    def __init__(self, shortcut: "Shortcut", identifier: str, group_id: str) -> None:
        self._shortcut = shortcut
        self._identifier = identifier
        self._group_id = group_id
        self.end_action: Action | None = None

    def __enter__(self) -> "_Block":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            return False
        self.end_action = self._emit(ControlFlowMode.END)
        return False

    def _emit(self, mode: ControlFlowMode, **extra: Any) -> Action:
        parameters: dict[str, Any] = {
            "GroupingIdentifier": self._group_id,
            "WFControlFlowMode": int(mode),
        }
        parameters.update(extra)
        action = Action(self._identifier, parameters)
        self._shortcut.actions.append(action)
        return action

    def otherwise(self) -> "_ElseBlock":
        raise TypeError(f"{self._identifier} blocks have no else branch")

    def output(self, name: str = "Result") -> OutputRef:
        """A reference to the block's output (the end marker's result).

        Only available once the block has closed, since that is the action the
        reference points at.
        """
        if self.end_action is None:
            raise RuntimeError("the block's output is only available after it closes")
        return self.end_action.output(name)


class _ElseBlock:
    """No-op context manager returned by :meth:`_IfBlock.otherwise`."""

    def __enter__(self) -> "_ElseBlock":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _IfBlock(_Block):
    """An ``If`` group: start, else, end — even when the else branch is empty."""

    def __init__(self, shortcut: "Shortcut", identifier: str, group_id: str) -> None:
        super().__init__(shortcut, identifier, group_id)
        self._else_emitted = False

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            return False
        if not self._else_emitted:
            self._emit(ControlFlowMode.ELSE)
        return super().__exit__(exc_type, exc, tb)

    def otherwise(self) -> _ElseBlock:
        """Open the else branch. Use inside the ``with`` block::

            with sc.if_(value, Condition.HAS_ANY_VALUE) as branch:
                sc.speak("yes")
                with branch.otherwise():
                    sc.speak("no")
        """
        if self._else_emitted:
            raise RuntimeError("this block already has an else branch")
        self._else_emitted = True
        self._emit(ControlFlowMode.ELSE)
        return _ElseBlock()


class _MenuBlock(_Block):
    """A "Choose from Menu" group, with one branch marker per menu item."""

    def case(self, title: str) -> _ElseBlock:
        """Start the branch for the menu item titled *title*."""
        self._emit(ControlFlowMode.ELSE, WFMenuItemTitle=title)
        return _ElseBlock()


# ---------------------------------------------------------------------------
# Shortcut
# ---------------------------------------------------------------------------


class Shortcut(ActionsMixin):
    """A shortcut document.

    Build one by appending actions, then write it out::

        sc = Shortcut()
        sc.speak("Hello, world")
        sc.save("Hello.shortcut")

    The saved file is an *unsigned* shortcut: the raw property list. iOS and
    macOS accept those when "Allow Untrusted Shortcuts" is on; ``shortcuts
    sign`` on macOS turns one into a signed shortcut anybody can import.
    """

    def __init__(
        self,
        *,
        icon: Icon | None = None,
        types: Sequence[str] = (),
        input_classes: Sequence[str] | None = None,
        output_classes: Sequence[str] = (),
        client_version: str = DEFAULT_CLIENT_VERSION,
        minimum_client_version: int = DEFAULT_MINIMUM_CLIENT_VERSION,
        has_output_fallback: bool = False,
        has_shortcut_input_variables: bool = False,
        quick_action_surfaces: Sequence[Any] = (),
    ) -> None:
        self.actions: list[Action] = []
        self.icon = icon or Icon()
        self.types: list[str] = [
            t.value if isinstance(t, WorkflowType) else t for t in types
        ]
        self.input_classes: list[str] = list(
            ALL_INPUT_CONTENT_CLASSES if input_classes is None else input_classes
        )
        self.output_classes: list[str] = list(output_classes)
        self.client_version = client_version
        self.minimum_client_version = minimum_client_version
        self.has_output_fallback = has_output_fallback
        self.has_shortcut_input_variables = has_shortcut_input_variables
        self.quick_action_surfaces: list[Any] = list(quick_action_surfaces)
        self.import_questions: list[ImportQuestion] = []
        #: Keys present in a loaded file that this model does not model directly.
        self.extra: dict[str, Any] = {}

    # -- building -----------------------------------------------------------

    def action(self, identifier: str, /, **parameters: Any) -> Action:
        """Append an action and return it.

        Parameter values are serialized automatically, so tokens, :class:`Text`
        and plain Python values can be mixed freely. ``None`` values are
        dropped, which keeps optional keyword arguments tidy::

            sc.action("is.workflow.actions.gettext", WFTextActionText="hi")
        """
        serialized = {
            key: serialize(value)
            for key, value in parameters.items()
            if value is not None
        }
        action = Action(identifier, serialized)
        self.actions.append(action)
        return action

    def add(self, action: Action) -> Action:
        """Append an already-built :class:`Action`."""
        self.actions.append(action)
        return action

    def _open_block(
        self, identifier: str, *, block_class: str = "loop", **parameters: Any
    ) -> _Block:
        """Emit the opening action of a control-flow group and return the block.

        A group is a run of actions sharing one ``GroupingIdentifier``: this
        opening marker, any middle markers (the else branch, or one per menu
        item), and an end marker. The block's context manager writes the rest.

        ``parameters`` must already be serialized.
        """
        group_id = new_uuid()
        opening = dict(parameters)
        opening["GroupingIdentifier"] = group_id
        opening["WFControlFlowMode"] = int(ControlFlowMode.START)
        self.actions.append(Action(identifier, opening))
        factory = {"if": _IfBlock, "menu": _MenuBlock}.get(block_class, _Block)
        return factory(self, identifier, group_id)

    def extend(self, actions: Sequence[Action]) -> None:
        self.actions.extend(actions)

    def ask_on_import(
        self,
        action: Action | int,
        parameter_key: str,
        text: str,
        default_value: Any = "",
    ) -> ImportQuestion:
        """Ask the user for a value when the shortcut is imported.

        *action* may be an :class:`Action` already added to this shortcut, or a
        raw index into :attr:`actions`.
        """
        index = action if isinstance(action, int) else self.actions.index(action)
        question = ImportQuestion(index, parameter_key, text, default_value)
        self.import_questions.append(question)
        return question

    # -- serialization ------------------------------------------------------

    def to_plist(self) -> dict[str, Any]:
        """The shortcut as a property-list dictionary."""
        plist: dict[str, Any] = dict(self.extra)
        plist.update(
            {
                "WFQuickActionSurfaces": list(self.quick_action_surfaces),
                "WFWorkflowActions": [a.to_plist() for a in self.actions],
                "WFWorkflowClientVersion": self.client_version,
                "WFWorkflowHasOutputFallback": self.has_output_fallback,
                "WFWorkflowHasShortcutInputVariables": (
                    self.has_shortcut_input_variables
                ),
                "WFWorkflowIcon": self.icon.to_plist(),
                "WFWorkflowImportQuestions": [
                    q.to_plist() for q in self.import_questions
                ],
                "WFWorkflowInputContentItemClasses": list(self.input_classes),
                "WFWorkflowMinimumClientVersion": self.minimum_client_version,
                "WFWorkflowMinimumClientVersionString": str(
                    self.minimum_client_version
                ),
                "WFWorkflowOutputContentItemClasses": list(self.output_classes),
                "WFWorkflowTypes": list(self.types),
            }
        )
        return plist

    @classmethod
    def from_plist(cls, plist: Mapping[str, Any]) -> "Shortcut":
        """Build a :class:`Shortcut` from a parsed property list."""
        known = {
            "WFQuickActionSurfaces",
            "WFWorkflowActions",
            "WFWorkflowClientVersion",
            "WFWorkflowHasOutputFallback",
            "WFWorkflowHasShortcutInputVariables",
            "WFWorkflowIcon",
            "WFWorkflowImportQuestions",
            "WFWorkflowInputContentItemClasses",
            "WFWorkflowMinimumClientVersion",
            "WFWorkflowMinimumClientVersionString",
            "WFWorkflowOutputContentItemClasses",
            "WFWorkflowTypes",
        }
        shortcut = cls(
            icon=Icon.from_plist(plist.get("WFWorkflowIcon", {})),
            types=plist.get("WFWorkflowTypes", []),
            input_classes=plist.get("WFWorkflowInputContentItemClasses", []),
            output_classes=plist.get("WFWorkflowOutputContentItemClasses", []),
            client_version=plist.get("WFWorkflowClientVersion", DEFAULT_CLIENT_VERSION),
            minimum_client_version=plist.get(
                "WFWorkflowMinimumClientVersion", DEFAULT_MINIMUM_CLIENT_VERSION
            ),
            has_output_fallback=plist.get("WFWorkflowHasOutputFallback", False),
            has_shortcut_input_variables=plist.get(
                "WFWorkflowHasShortcutInputVariables", False
            ),
            quick_action_surfaces=plist.get("WFQuickActionSurfaces", []),
        )
        shortcut.actions = [
            Action.from_plist(a) for a in plist.get("WFWorkflowActions", [])
        ]
        shortcut.import_questions = [
            ImportQuestion.from_plist(q)
            for q in plist.get("WFWorkflowImportQuestions", [])
        ]
        shortcut.extra = {k: v for k, v in plist.items() if k not in known}
        return shortcut

    def dumps(self, *, binary: bool = True) -> bytes:
        """Serialize to property-list bytes.

        Shortcuts writes binary plists; XML is easier to read while debugging
        and is accepted just the same.
        """
        fmt = plistlib.FMT_BINARY if binary else plistlib.FMT_XML
        return plistlib.dumps(self.to_plist(), fmt=fmt, sort_keys=True)

    @classmethod
    def loads(
        cls,
        data: bytes,
        *,
        verify: bool = True,
        signature_pub_raw: bytes | None = None,
    ) -> "Shortcut":
        """Parse a shortcut from bytes.

        Accepts a signed shortcut (an AEA container), a bare Apple Archive, or a
        raw property list — whichever the bytes turn out to be. See
        :func:`~shortcuts.aea.decode` for ``signature_pub_raw``.
        """
        return cls.from_plist(
            plistlib.loads(
                unwrap(data, verify=verify, signature_pub_raw=signature_pub_raw)
            )
        )

    # -- files --------------------------------------------------------------

    def save(
        self,
        path: str | Path,
        *,
        binary: bool = True,
        sign_with: Any = None,
        certificate_chain: Sequence[bytes] = (),
    ) -> Path:
        """Write the shortcut to *path*.

        By default this writes an unsigned shortcut — the property list on its
        own — which is what you want for importing with untrusted shortcuts
        enabled, or for feeding to ``shortcuts sign`` on macOS.

        Pass ``sign_with`` (an ECDSA P-256 private key from ``cryptography``) to
        wrap the plist in an AEA container instead. That container is
        structurally valid and round-trips through :func:`unwrap`, but Apple's
        platforms only trust their own signing service, so they will reject it.
        """
        path = Path(path)
        payload = self.dumps(binary=binary)
        if sign_with is not None:
            payload = wrap_signed(
                payload, signing_key=sign_with, certificate_chain=certificate_chain
            )
        path.write_bytes(payload)
        return path

    @classmethod
    def load(
        cls,
        path: str | Path,
        *,
        verify: bool = True,
        signature_pub_raw: bytes | None = None,
    ) -> "Shortcut":
        """Read a shortcut from *path*, signed or not."""
        return cls.loads(
            Path(path).read_bytes(),
            verify=verify,
            signature_pub_raw=signature_pub_raw,
        )

    # -- inspection ---------------------------------------------------------

    def __len__(self) -> int:
        return len(self.actions)

    def __iter__(self) -> Iterator[Action]:
        return iter(self.actions)

    def __getitem__(self, index: int) -> Action:
        return self.actions[index]

    def __repr__(self) -> str:  # pragma: no cover - convenience only
        return f"<Shortcut {len(self.actions)} actions, icon={self.icon.color_name}>"

    def describe(self) -> str:
        """A short human-readable outline of the shortcut, one line per action."""
        lines = [
            f"{len(self.actions)} actions | icon {self.icon.color_name}"
            f"/glyph {self.icon.glyph} | client {self.client_version}"
            f" | types {self.types or ['(none)']}"
        ]
        depth = 0
        for index, action in enumerate(self.actions):
            mode = action.parameters.get("WFControlFlowMode")
            if mode in (ControlFlowMode.ELSE, ControlFlowMode.END):
                depth = max(0, depth - 1)
            name = action.identifier.replace("is.workflow.actions.", "")
            detail = _summarize(action)
            lines.append(f"{index:3d} {'  ' * depth}{name}{detail}")
            if mode in (ControlFlowMode.START, ControlFlowMode.ELSE):
                depth += 1
        return "\n".join(lines)


def _render_token(token: Mapping[str, Any]) -> str:
    if "VariableName" in token:
        rendered = f"${token['VariableName']}"
    elif "OutputName" in token:
        rendered = f"[{token['OutputName']}]"
    else:
        rendered = f"[{token.get('Type', '?')}]"
    for aggrandizement in token.get("Aggrandizements", ()):
        detail = (
            aggrandizement.get("PropertyName")
            or aggrandizement.get("DictionaryKey")
            or aggrandizement.get("CoercionItemClass")
        )
        if detail:
            rendered += f".{detail}"
    return rendered


def _render_value(value: Any) -> str | None:
    """Render a parameter value as a short string, or ``None`` if it is not text."""
    if isinstance(value, str):
        return value
    if not isinstance(value, Mapping):
        return None

    kind = value.get("WFSerializationType")
    inner = value.get("Value")

    if kind == "WFTextTokenAttachment" and isinstance(inner, Mapping):
        return _render_token(inner)
    if kind == "WFTextTokenString" and isinstance(inner, Mapping):
        # Substitute each attachment back in, so the text reads the way it does
        # in the Shortcuts editor.
        text = Text.parse(value)
        return "".join(
            _render_token(p.token_dict()) if not isinstance(p, str) else p
            for p in text.parts
        )
    # A conditional's input has one extra level of wrapping.
    if value.get("Type") == "Variable" and isinstance(value.get("Variable"), Mapping):
        return _render_value(value["Variable"])
    return None


def _summarize(action: Action) -> str:
    """A one-line summary of an action's most interesting parameter."""
    mode = action.parameters.get("WFControlFlowMode")
    if mode is not None:
        label = f" [{ControlFlowMode(mode).name.lower()}]"
        title = action.parameters.get("WFMenuItemTitle")
        return f"{label} {title!r}" if title else label

    for key in (
        "WFTextActionText",
        "WFVariableName",
        "WFDictionaryKey",
        "WFText",
        "WFURL",
        "Text",
        "WFInput",
    ):
        if key not in action.parameters:
            continue
        rendered = _render_value(action.parameters[key])
        if rendered is None:
            continue
        flat = rendered.replace("\n", "\\n")
        return f"  {key}={flat[:56]!r}" + ("…" if len(flat) > 56 else "")
    return ""


# ---------------------------------------------------------------------------
# Container helpers
# ---------------------------------------------------------------------------


def unwrap(
    data: bytes, *, verify: bool = True, signature_pub_raw: bytes | None = None
) -> bytes:
    """Return the ``Shortcut.wflow`` property list from whatever *data* is.

    Handles a signed shortcut (AEA container wrapping an Apple Archive), a bare
    Apple Archive, and a plain property list.
    """
    if aea.is_aea(data):
        data = aea.decode(data, verify=verify, signature_pub_raw=signature_pub_raw)
    if data[:4] == applearchive.MAGIC:
        wflow = applearchive.extract_file(data, WFLOW_NAME)
        if wflow is None:
            raise ValueError(f"archive does not contain {WFLOW_NAME}")
        return wflow
    return data


def self_signed_certificate(key: Any, common_name: str = "python-shortcuts") -> bytes:
    """A throwaway DER certificate for *key*, valid for a year.

    A profile-0 container needs the signer's public key to be recoverable, and
    the only place it lives is the certificate chain in the auth data. Use this
    to make a self-signed container that can be read back. It is not, and cannot
    be, trusted by Apple's platforms — see :meth:`Shortcut.save`.
    """
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID

    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.DER)


def wrap_signed(
    plist_data: bytes,
    *,
    signing_key: Any = None,
    certificate_chain: Sequence[bytes] = (),
    compression: aea.Compression = aea.Compression.NONE,
) -> bytes:
    """Wrap a shortcut property list in an Apple Archive inside an AEA container.

    See :meth:`Shortcut.save` for why the result will not be trusted by Apple's
    platforms.
    """
    archive = applearchive.single_file(WFLOW_NAME, plist_data)
    auth_data = b""
    if certificate_chain:
        auth_data = plistlib.dumps(
            {"SigningCertificateChain": [bytes(c) for c in certificate_chain]},
            fmt=plistlib.FMT_BINARY,
        )
    return aea.encode(
        archive,
        auth_data=auth_data,
        signing_key=signing_key,
        compression=compression,
    )
