"""Constants used throughout the Shortcuts (``.shortcut``) file format.

Values here were recovered by taking apart a real, Apple-signed ``.shortcut``
file (see ``docs/FILE_FORMAT.md``) and cross-checked against the public
references listed in the README.
"""

from __future__ import annotations

import enum

# ---------------------------------------------------------------------------
# Client versions
# ---------------------------------------------------------------------------

#: ``WFWorkflowClientVersion`` values, keyed by the iOS version that wrote them.
CLIENT_VERSIONS = {
    "26.4": "4528.0.4.2",
    "26": "4033.0.4.3",
    "18.4": "3218.0.4.100",
    "18": "3036.0.4.2",
    "17": "2106.0.3",
    "16": "900",
    "15": "800",
    "14": "700",
    "13": "600",
    "12": "500",
}

#: Client version written by the sample shortcut this library was built from.
DEFAULT_CLIENT_VERSION = "5025.0.25.103"

#: ``WFWorkflowMinimumClientVersion``. 900 corresponds to iOS 16 and is a safe
#: floor for anything that does not use newer-only actions.
DEFAULT_MINIMUM_CLIENT_VERSION = 900


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------


class Color(enum.IntEnum):
    """``WFWorkflowIconStartColor`` values.

    The number is an RGBA-8 colour: ``4282601983`` is ``0xFF4351FF``. Shortcuts
    stores it as a *signed* 32-bit integer, which :class:`~shortcuts.shortcut.Icon`
    handles for you.

    Note: published references disagree on which of ``GRAY``/``TAUPE`` is which.
    The value here named ``GRAY`` (``0xB4B2A9FF``) is the one Shortcuts uses by
    default.
    """

    RED = 4282601983
    DARK_ORANGE = 4251333119
    ORANGE = 4271458815
    YELLOW = 4274264319
    GREEN = 4292093695
    TEAL = 431817727
    LIGHT_BLUE = 1440408063
    BLUE = 463140863
    DARK_BLUE = 946986751
    VIOLET = 2071128575
    PURPLE = 3679049983
    PINK = 3980825855
    DARK_GRAY = 255
    GRAY = 3031607807
    TAUPE = 2846468607


#: Default icon colour used by Shortcuts for a brand new shortcut.
DEFAULT_ICON_COLOR = Color.GRAY

#: Default ``WFWorkflowIconGlyphNumber`` (the Shortcuts logo).
DEFAULT_ICON_GLYPH = 61440


# ---------------------------------------------------------------------------
# Control flow
# ---------------------------------------------------------------------------


class ControlFlowMode(enum.IntEnum):
    """``WFControlFlowMode`` — which part of a control-flow group an action is.

    A group is three actions sharing one ``GroupingIdentifier``:
    ``START`` ... ``ELSE`` ... ``END``. Shortcuts emits the ``ELSE`` marker even
    when the else branch is empty.
    """

    START = 0
    ELSE = 1
    END = 2


class Condition(enum.IntEnum):
    """``WFCondition`` — the comparison an ``if`` action performs."""

    LESS_THAN = 0
    LESS_THAN_OR_EQUAL = 1
    GREATER_THAN = 2
    GREATER_THAN_OR_EQUAL = 3
    IS = 4
    IS_NOT = 5
    BEGINS_WITH = 8
    ENDS_WITH = 9
    CONTAINS = 99
    HAS_ANY_VALUE = 100
    DOES_NOT_HAVE_ANY_VALUE = 101
    DOES_NOT_CONTAIN = 999
    IS_TODAY = 1002
    IS_BETWEEN = 1003


#: Conditions that take no right-hand operand.
UNARY_CONDITIONS = frozenset(
    {
        Condition.HAS_ANY_VALUE,
        Condition.DOES_NOT_HAVE_ANY_VALUE,
        Condition.IS_TODAY,
    }
)


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


class SerializationType(str, enum.Enum):
    """``WFSerializationType`` discriminators."""

    TEXT_TOKEN_STRING = "WFTextTokenString"
    TEXT_TOKEN_ATTACHMENT = "WFTextTokenAttachment"
    DICTIONARY_FIELD_VALUE = "WFDictionaryFieldValue"
    NUMBER_SUBSTITUTABLE_STATE = "WFNumberSubstitutableState"
    ARRAY_PARAMETER_STATE = "WFArrayParameterState"


class ItemType(enum.IntEnum):
    """``WFItemType`` — the value type of one entry in a dictionary field."""

    TEXT = 0
    DICTIONARY = 1
    ARRAY = 2
    NUMBER = 3
    BOOLEAN = 4


class TokenType(str, enum.Enum):
    """The ``Type`` field of a token (a variable reference)."""

    VARIABLE = "Variable"
    ACTION_OUTPUT = "ActionOutput"
    #: The shortcut's input.
    EXTENSION_INPUT = "ExtensionInput"
    ASK_EACH_TIME = "Ask"
    CLIPBOARD = "Clipboard"
    CURRENT_DATE = "CurrentDate"
    DEVICE_DETAILS = "DeviceDetails"
    SHORTCUT_INPUT = "Input"


class AggrandizementType(str, enum.Enum):
    """``Type`` of an entry in a token's ``Aggrandizements`` list.

    Aggrandizements are the "get a property of / coerce" modifiers you apply to
    a variable in the Shortcuts UI.
    """

    PROPERTY = "WFPropertyVariableAggrandizement"
    COERCION = "WFCoercionVariableAggrandizement"
    DICTIONARY_VALUE = "WFDictionaryValueVariableAggrandizement"
    DATE_FORMAT = "WFDateFormatVariableAggrandizement"


#: The Unicode ``OBJECT REPLACEMENT CHARACTER``. One of these stands in for each
#: inline token inside a ``WFTextTokenString``.
OBJECT_REPLACEMENT_CHARACTER = "￼"


# ---------------------------------------------------------------------------
# Workflow metadata
# ---------------------------------------------------------------------------


class WorkflowType(str, enum.Enum):
    """Entries of ``WFWorkflowTypes`` — where the shortcut is offered."""

    MENU_BAR = "MenuBar"
    QUICK_ACTIONS = "QuickActions"
    ACTION_EXTENSION = "ActionExtension"
    NOTIFICATION_CENTER_WIDGET = "NCWidget"
    SLEEP = "Sleep"
    WATCH_KIT = "WatchKit"
    WATCH = "Watch"
    SHOW_IN_SEARCH = "WFWorkflowTypeShowInSearch"
    RECEIVES_ON_SCREEN_CONTENT = "ReceivesOnScreenContent"


#: Every ``WFWorkflowInputContentItemClasses`` entry Shortcuts writes when a
#: shortcut accepts "any" input.
ALL_INPUT_CONTENT_CLASSES = [
    "WFAppContentItem",
    "WFAppStoreAppContentItem",
    "WFArticleContentItem",
    "WFContactContentItem",
    "WFDateContentItem",
    "WFEmailAddressContentItem",
    "WFFolderContentItem",
    "WFGenericFileContentItem",
    "WFImageContentItem",
    "WFiTunesProductContentItem",
    "WFLocationContentItem",
    "WFDCMapsLinkContentItem",
    "WFAVAssetContentItem",
    "WFPDFContentItem",
    "WFPhoneNumberContentItem",
    "WFRichTextContentItem",
    "WFSafariWebPageContentItem",
    "WFStringContentItem",
    "WFURLContentItem",
]


class HTTPMethod(str, enum.Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


class BodyType(str, enum.Enum):
    """``WFHTTPBodyType`` for ``is.workflow.actions.downloadurl``."""

    JSON = "JSON"
    FORM = "Form"
    FILE = "File"


# ---------------------------------------------------------------------------
# Action identifiers seen in the wild
# ---------------------------------------------------------------------------

#: A small, hand-checked subset. Any identifier string works with
#: :meth:`~shortcuts.shortcut.Shortcut.action`; these are just the common ones.
class ActionID(str, enum.Enum):
    TEXT = "is.workflow.actions.gettext"
    COMMENT = "is.workflow.actions.comment"
    SET_VARIABLE = "is.workflow.actions.setvariable"
    APPEND_VARIABLE = "is.workflow.actions.appendvariable"
    GET_VARIABLE = "is.workflow.actions.getvariable"
    CONDITIONAL = "is.workflow.actions.conditional"
    REPEAT_COUNT = "is.workflow.actions.repeat.count"
    REPEAT_EACH = "is.workflow.actions.repeat.each"
    CHOOSE_FROM_MENU = "is.workflow.actions.choosefrommenu"
    EXIT = "is.workflow.actions.exit"
    NOTHING = "is.workflow.actions.nothing"
    DELAY = "is.workflow.actions.delay"
    SHOW_RESULT = "is.workflow.actions.showresult"
    SHOW_ALERT = "is.workflow.actions.alert"
    ASK_FOR_INPUT = "is.workflow.actions.ask"
    NOTIFICATION = "is.workflow.actions.notification"
    SPEAK_TEXT = "is.workflow.actions.speaktext"
    DICTATE_TEXT = "is.workflow.actions.dictatetext"
    PLAY_SOUND = "is.workflow.actions.playsound"
    GET_CLIPBOARD = "is.workflow.actions.getclipboard"
    SET_CLIPBOARD = "is.workflow.actions.setclipboard"
    BASE64_ENCODE = "is.workflow.actions.base64encode"
    URL = "is.workflow.actions.url"
    GET_CONTENTS_OF_URL = "is.workflow.actions.downloadurl"
    GET_DICTIONARY_FROM_INPUT = "is.workflow.actions.detect.dictionary"
    GET_DICTIONARY_VALUE = "is.workflow.actions.getvalueforkey"
    SET_DICTIONARY_VALUE = "is.workflow.actions.setvalueforkey"
    DICTIONARY = "is.workflow.actions.dictionary"
    GET_ITEM_FROM_LIST = "is.workflow.actions.getitemfromlist"
    LIST = "is.workflow.actions.list"
    COUNT = "is.workflow.actions.count"
    FILTER_FILES = "is.workflow.actions.filter.files"
    OPEN_URL = "is.workflow.actions.openurl"
    RUN_SHORTCUT = "is.workflow.actions.runworkflow"
    SET_FOCUS = "is.workflow.actions.dnd.set"
    OPEN_APP = "is.workflow.actions.openapp"
    COPY_TO_CLIPBOARD = "is.workflow.actions.setclipboard"
    MATH = "is.workflow.actions.math"
    NUMBER = "is.workflow.actions.number"
    REPLACE_TEXT = "is.workflow.actions.text.replace"
    SPLIT_TEXT = "is.workflow.actions.text.split"
    COMBINE_TEXT = "is.workflow.actions.text.combine"
    MATCH_TEXT = "is.workflow.actions.text.match"
