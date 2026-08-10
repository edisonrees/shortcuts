"""Read and write Apple Shortcuts (``.shortcut``) files.

Create a shortcut::

    from shortcuts import Shortcut, Condition

    sc = Shortcut()
    name = sc.ask("What is your name?")
    sc.speak(Text("Hello, ", name.output("Provided Input"), "!"))
    sc.save("Greet.shortcut")

Take one apart::

    sc = Shortcut.load("Siri.shortcut")
    print(sc.describe())

See ``docs/FILE_FORMAT.md`` for how the file format works.
"""

from .aea import (
    AEAError,
    ChecksumValidationError,
    MACValidationError,
    MissingDependencyError,
    SignatureValidationError,
    UnsupportedProfileError,
)
from .constants import (
    ALL_INPUT_CONTENT_CLASSES,
    ActionID,
    BodyType,
    Color,
    Condition,
    ControlFlowMode,
    HTTPMethod,
    ItemType,
    SerializationType,
    TokenType,
    WorkflowType,
)
from .glyphs import GLYPHS, glyph
from .shortcut import (
    Action,
    Icon,
    ImportQuestion,
    Shortcut,
    new_uuid,
    self_signed_certificate,
    unwrap,
    wrap_signed,
)
from .tokens import (
    AskEachTime,
    Clipboard,
    CurrentDate,
    DictionaryValue,
    OutputRef,
    ShortcutInput,
    SpecialVariable,
    Text,
    Token,
    Variable,
)

__version__ = "1.0.0"

__all__ = [
    "Action",
    "ActionID",
    "AEAError",
    "ALL_INPUT_CONTENT_CLASSES",
    "AskEachTime",
    "BodyType",
    "ChecksumValidationError",
    "Clipboard",
    "Color",
    "Condition",
    "ControlFlowMode",
    "CurrentDate",
    "DictionaryValue",
    "GLYPHS",
    "HTTPMethod",
    "Icon",
    "ImportQuestion",
    "ItemType",
    "MACValidationError",
    "MissingDependencyError",
    "OutputRef",
    "SerializationType",
    "Shortcut",
    "ShortcutInput",
    "SignatureValidationError",
    "SpecialVariable",
    "Text",
    "Token",
    "TokenType",
    "UnsupportedProfileError",
    "Variable",
    "WorkflowType",
    "__version__",
    "glyph",
    "new_uuid",
    "self_signed_certificate",
    "unwrap",
    "wrap_signed",
]
