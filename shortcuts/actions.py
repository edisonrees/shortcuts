"""Helper methods for the actions people reach for most often.

These are conveniences on top of :meth:`Shortcut.action`, which can build *any*
action given its identifier and parameters. Each helper knows two things that
are otherwise easy to get wrong: the action's identifier, and the label
Shortcuts uses for its output (``"Dictated Text"``, ``"Contents of URL"``, ...).

The output labels and parameter names below were read out of real shortcuts —
see ``docs/FILE_FORMAT.md``. If you need an action that is not here, use
``sc.action("is.workflow.actions.whatever", SomeParameter=...)``; nothing in
this library requires an action to be known ahead of time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping, Sequence

from .constants import ActionID, BodyType, Condition, HTTPMethod, UNARY_CONDITIONS
from .tokens import DictionaryValue, serialize

if TYPE_CHECKING:  # pragma: no cover
    from .shortcut import Action, _Block, _IfBlock, _MenuBlock

__all__ = ["ActionsMixin"]


class ActionsMixin:
    """Mixed into :class:`~shortcuts.shortcut.Shortcut`."""

    # -- text and variables -------------------------------------------------

    def text(self, value: Any = "") -> "Action":
        """Text. Output: ``Text``."""
        return self.action(ActionID.TEXT.value, WFTextActionText=value)

    def comment(self, value: str) -> "Action":
        """Comment — a note in the editor; does nothing at run time."""
        return self.action(ActionID.COMMENT.value, WFCommentActionText=value)

    def set_variable(self, name: str, value: Any) -> "Action":
        """Set Variable."""
        return self.action(
            ActionID.SET_VARIABLE.value, WFInput=value, WFVariableName=name
        )

    def append_variable(self, name: str, value: Any) -> "Action":
        """Add to Variable."""
        return self.action(
            ActionID.APPEND_VARIABLE.value, WFInput=value, WFVariableName=name
        )

    def get_variable(self, name: str) -> "Action":
        """Get Variable. Output: ``Variable``."""
        from .tokens import Variable

        return self.action(ActionID.GET_VARIABLE.value, WFVariable=Variable(name))

    def number(self, value: Any) -> "Action":
        """Number. Output: ``Number``."""
        return self.action(ActionID.NUMBER.value, WFNumberActionNumber=value)

    # -- output and interaction --------------------------------------------

    def show_result(self, value: Any) -> "Action":
        """Show Result."""
        return self.action(ActionID.SHOW_RESULT.value, Text=value)

    def show_alert(
        self, message: Any, title: Any = None, *, show_cancel: bool = True
    ) -> "Action":
        """Show Alert."""
        return self.action(
            ActionID.SHOW_ALERT.value,
            WFAlertActionMessage=message,
            WFAlertActionTitle=title,
            WFAlertActionCancelButtonShown=show_cancel,
        )

    def ask(
        self, prompt: Any, *, input_type: str = "Text", default: Any = None
    ) -> "Action":
        """Ask for Input. Output: ``Provided Input``."""
        return self.action(
            ActionID.ASK_FOR_INPUT.value,
            WFAskActionPrompt=prompt,
            WFInputType=input_type,
            WFAskActionDefaultAnswer=default,
        )

    def notification(
        self, body: Any, title: Any = None, *, play_sound: bool = True
    ) -> "Action":
        """Show Notification."""
        return self.action(
            ActionID.NOTIFICATION.value,
            WFNotificationActionBody=body,
            WFNotificationActionTitle=title,
            WFNotificationActionSound=play_sound,
        )

    def speak(
        self,
        value: Any,
        *,
        voice: str | None = None,
        rate: float | None = None,
        pitch: float | None = None,
        language: str | None = None,
        wait: bool | None = None,
    ) -> "Action":
        """Speak Text."""
        return self.action(
            ActionID.SPEAK_TEXT.value,
            WFText=value,
            WFSpeakTextVoice=voice,
            WFSpeakTextRate=rate,
            WFSpeakTextPitch=pitch,
            WFSpeakTextLanguage=language,
            WFSpeakTextWait=wait,
        )

    def dictate(self, *, language: str | None = None, stop_listening: str | None = None) -> "Action":
        """Dictate Text. Output: ``Dictated Text``."""
        return self.action(
            ActionID.DICTATE_TEXT.value,
            WFSpeechLanguage=language,
            WFDictateTextStopListening=stop_listening,
        )

    def play_sound(self, value: Any = None) -> "Action":
        """Play Sound."""
        return self.action(ActionID.PLAY_SOUND.value, WFInput=value)

    def delay(self, seconds: float | None = None) -> "Action":
        """Wait."""
        return self.action(ActionID.DELAY.value, WFDelayTime=seconds)

    def exit(self) -> "Action":
        """Stop This Shortcut."""
        return self.action(ActionID.EXIT.value)

    def nothing(self) -> "Action":
        """Do Nothing."""
        return self.action(ActionID.NOTHING.value)

    # -- clipboard ----------------------------------------------------------

    def get_clipboard(self) -> "Action":
        """Get Clipboard. Output: ``Clipboard``."""
        return self.action(ActionID.GET_CLIPBOARD.value)

    def set_clipboard(self, value: Any) -> "Action":
        """Copy to Clipboard."""
        return self.action(ActionID.SET_CLIPBOARD.value, WFInput=value)

    # -- encoding -----------------------------------------------------------

    def base64_encode(self, value: Any, *, line_breaks: str | None = None) -> "Action":
        """Base64 Encode. Output: ``Base64 Encoded``."""
        return self.action(
            ActionID.BASE64_ENCODE.value,
            WFInput=value,
            WFEncodeMode="Encode",
            WFBase64LineBreakMode=line_breaks,
        )

    def base64_decode(self, value: Any) -> "Action":
        """Base64 Decode. Output: ``Base64 Encoded`` (Shortcuts reuses the label)."""
        return self.action(
            ActionID.BASE64_ENCODE.value, WFInput=value, WFEncodeMode="Decode"
        )

    # -- web ----------------------------------------------------------------

    def url(self, value: Any) -> "Action":
        """URL. Output: ``URL``."""
        return self.action(ActionID.URL.value, WFURLActionURL=value)

    def get_contents_of_url(
        self,
        url: Any,
        *,
        method: HTTPMethod | str = HTTPMethod.GET,
        headers: Mapping[str, Any] | DictionaryValue | None = None,
        json: Mapping[str, Any] | DictionaryValue | None = None,
        form: Mapping[str, Any] | DictionaryValue | None = None,
        file: Any = None,
        show_headers: bool = False,
    ) -> "Action":
        """Get Contents of URL. Output: ``Contents of URL``.

        Give at most one body: ``json``, ``form``, or ``file`` (a token holding
        the raw request body, which is how you send hand-built JSON).
        """
        provided = [name for name, v in
                    (("json", json), ("form", form), ("file", file)) if v is not None]
        if len(provided) > 1:
            raise ValueError(f"give only one request body, got {provided}")

        parameters: dict[str, Any] = {
            "WFURL": url,
            "WFHTTPMethod": method.value if isinstance(method, HTTPMethod) else method,
            "ShowHeaders": show_headers,
        }
        if headers is not None:
            parameters["WFHTTPHeaders"] = _as_dictionary(headers)
        if json is not None:
            parameters["WFHTTPBodyType"] = BodyType.JSON.value
            parameters["WFJSONValues"] = _as_dictionary(json)
        elif form is not None:
            parameters["WFHTTPBodyType"] = BodyType.FORM.value
            parameters["WFFormValues"] = _as_dictionary(form)
        elif file is not None:
            parameters["WFHTTPBodyType"] = BodyType.FILE.value
            parameters["WFRequestVariable"] = file
        return self.action(ActionID.GET_CONTENTS_OF_URL.value, **parameters)

    def open_url(self, url: Any) -> "Action":
        """Open URLs."""
        return self.action(ActionID.OPEN_URL.value, WFInput=url)

    # -- dictionaries and lists --------------------------------------------

    def dictionary(self, items: Mapping[str, Any] | DictionaryValue) -> "Action":
        """Dictionary. Output: ``Dictionary``."""
        return self.action(
            ActionID.DICTIONARY.value, WFItems=_as_dictionary(items)
        )

    def get_dictionary_from_input(self, value: Any) -> "Action":
        """Get Dictionary from Input. Output: ``Dictionary``."""
        return self.action(ActionID.GET_DICTIONARY_FROM_INPUT.value, WFInput=value)

    def get_dictionary_value(self, value: Any, key: Any) -> "Action":
        """Get Dictionary Value. Output: ``Dictionary Value``."""
        return self.action(
            ActionID.GET_DICTIONARY_VALUE.value, WFInput=value, WFDictionaryKey=key
        )

    def set_dictionary_value(self, dictionary: Any, key: Any, value: Any) -> "Action":
        """Set Dictionary Value. Output: ``Dictionary``."""
        return self.action(
            ActionID.SET_DICTIONARY_VALUE.value,
            WFDictionary=dictionary,
            WFDictionaryKey=key,
            WFDictionaryValue=value,
        )

    def get_item_from_list(
        self, value: Any, *, index: int | None = None, item_specifier: str | None = None
    ) -> "Action":
        """Get Item from List. Output: ``Item from List``.

        With no arguments this takes the first item, which is what Shortcuts
        does by default.
        """
        parameters: dict[str, Any] = {"WFInput": value}
        if item_specifier is not None:
            parameters["WFItemSpecifier"] = item_specifier
        if index is not None:
            parameters["WFItemSpecifier"] = "Item At Index"
            parameters["WFItemIndex"] = index
        return self.action(ActionID.GET_ITEM_FROM_LIST.value, **parameters)

    def list(self, *items: Any) -> "Action":
        """List. Output: ``List``."""
        return self.action(ActionID.LIST.value, WFItems=[serialize(i) for i in items])

    def count(self, value: Any, *, what: str = "Items") -> "Action":
        """Count. Output: ``Count``."""
        return self.action(ActionID.COUNT.value, Input=value, WFCountType=what)

    # -- text manipulation --------------------------------------------------

    def combine_text(self, value: Any, *, separator: str = "\n") -> "Action":
        """Combine Text. Output: ``Combined Text``."""
        custom = separator not in ("\n", " ", "")
        return self.action(
            ActionID.COMBINE_TEXT.value,
            text=value,
            WFTextSeparator="Custom" if custom else {"\n": "New Lines", " ": "Spaces", "": "Nothing"}[separator],
            WFTextCustomSeparator=separator if custom else None,
        )

    def split_text(self, value: Any, *, separator: str = "\n") -> "Action":
        """Split Text. Output: ``Split Text``."""
        custom = separator not in ("\n", " ", "")
        return self.action(
            ActionID.SPLIT_TEXT.value,
            text=value,
            WFTextSeparator="Custom" if custom else {"\n": "New Lines", " ": "Spaces", "": "Every Character"}[separator],
            WFTextCustomSeparator=separator if custom else None,
        )

    def replace_text(
        self, value: Any, find: Any, replace: Any, *, regex: bool = False,
        case_sensitive: bool = True,
    ) -> "Action":
        """Replace Text. Output: ``Updated Text``."""
        return self.action(
            ActionID.REPLACE_TEXT.value,
            WFInput=value,
            WFReplaceTextFind=find,
            WFReplaceTextReplace=replace,
            WFReplaceTextRegularExpression=regex,
            WFReplaceTextCaseSensitive=case_sensitive,
        )

    def match_text(self, value: Any, pattern: Any, *, case_sensitive: bool = True) -> "Action":
        """Match Text. Output: ``Matches``."""
        return self.action(
            ActionID.MATCH_TEXT.value,
            text=value,
            WFMatchTextPattern=pattern,
            WFMatchTextCaseSensitive=case_sensitive,
        )

    # -- system -------------------------------------------------------------

    def set_focus(
        self, identifier: str, display_name: str, *, enabled: bool = True
    ) -> "Action":
        """Set Focus.

        ``identifier`` is a Focus mode id such as
        ``com.apple.donotdisturb.mode.default``. Focus modes are per-device, so
        pair this with :meth:`~shortcuts.shortcut.Shortcut.ask_on_import` to let
        whoever installs the shortcut pick their own.
        """
        return self.action(
            ActionID.SET_FOCUS.value,
            Enabled=1 if enabled else 0,
            FocusModes={"Identifier": identifier, "DisplayString": display_name},
        )

    def run_shortcut(self, name: str, *, input: Any = None, show: bool = False) -> "Action":
        """Run Shortcut. Output: ``Shortcut Result``."""
        return self.action(
            ActionID.RUN_SHORTCUT.value,
            WFWorkflowName=name,
            WFInput=input,
            WFShowWorkflow=show,
        )

    # -- control flow -------------------------------------------------------

    def if_(
        self,
        value: Any,
        condition: Condition | int = Condition.HAS_ANY_VALUE,
        operand: Any = None,
    ) -> "_IfBlock":
        """Open an ``If`` block.

        Use it as a context manager; the else and end markers are written for
        you when the block closes::

            with sc.if_(answer, Condition.CONTAINS, "yes") as branch:
                sc.speak("Great")
                with branch.otherwise():
                    sc.speak("Fine")

        Args:
            value: What to test — a token, text, or literal.
            condition: A :class:`~shortcuts.constants.Condition`.
            operand: The value compared against. Required for every condition
                except the unary ones (has/does not have any value, is today).
        """
        condition = Condition(condition)
        if operand is None and condition not in UNARY_CONDITIONS:
            raise ValueError(f"{condition.name} needs an operand to compare against")

        parameters: dict[str, Any] = {
            # A conditional's input carries an extra wrapper that other actions
            # do not use.
            "WFInput": {"Type": "Variable", "Variable": serialize(value)},
            "WFCondition": int(condition),
        }
        if operand is not None:
            if isinstance(operand, (int, float)) and not isinstance(operand, bool):
                parameters["WFNumberValue"] = operand
            else:
                parameters["WFConditionalActionString"] = serialize(operand)

        return self._open_block(
            ActionID.CONDITIONAL.value, block_class="if", **parameters
        )

    def repeat(self, count: int) -> "_Block":
        """Open a ``Repeat`` block that runs *count* times."""
        return self._open_block(ActionID.REPEAT_COUNT.value, WFRepeatCount=count)

    def repeat_each(self, value: Any) -> "_Block":
        """Open a ``Repeat with Each`` block over the items of *value*."""
        return self._open_block(ActionID.REPEAT_EACH.value, WFInput=serialize(value))

    def menu(self, prompt: Any, items: Sequence[str]) -> "_MenuBlock":
        """Open a ``Choose from Menu`` block::

            with sc.menu("Pick one", ["Coffee", "Tea"]) as m:
                with m.case("Coffee"):
                    sc.speak("Brewing")
                with m.case("Tea"):
                    sc.speak("Steeping")

        The menu items must be listed up front, and each :meth:`case` must use
        one of those titles.
        """
        return self._open_block(
            ActionID.CHOOSE_FROM_MENU.value,
            WFMenuPrompt=serialize(prompt),
            WFMenuItems=list(items),
            block_class="menu",
        )


def _as_dictionary(value: Mapping[str, Any] | DictionaryValue) -> DictionaryValue:
    return value if isinstance(value, DictionaryValue) else DictionaryValue(value)
