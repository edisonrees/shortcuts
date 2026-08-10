"""A voice assistant, rebuilt from the shortcut this library was derived from.

Dictate a question, send it to the Gemini API, and speak the answer back. This
is the same shape as the sample in ``tests/fixtures`` — retry-on-empty
dictation, a Focus mode while the request is in flight, and a walk down the
response JSON — minus its embedded sound effects.

    python examples/voice_assistant.py

The API key is left empty on purpose and filled in by an import question, so
the shortcut can be shared without leaking a key.
"""

from pathlib import Path

from shortcuts import (
    Color,
    Condition,
    HTTPMethod,
    Icon,
    Shortcut,
    Text,
    Variable,
    WorkflowType,
    glyph,
)

MODEL = "gemini-2.5-flash-lite"
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key="

SYSTEM_PROMPT = (
    "You are a helpful voice assistant. Answer in one or two short sentences, "
    "in plain prose, with no markdown or lists, since your reply is read aloud."
)

shortcut = Shortcut(
    icon=Icon(color=Color.VIOLET, glyph=glyph("robot")),
    types=[WorkflowType.WATCH, WorkflowType.SHOW_IN_SEARCH],
)

# --- 1. Listen, and give the user one retry if nothing was heard ------------
heard = shortcut.dictate()
shortcut.set_variable("question", heard.output("Dictated Text"))

with shortcut.if_(
    heard.output("Dictated Text"), Condition.DOES_NOT_HAVE_ANY_VALUE
) as no_speech:
    shortcut.speak("Sorry, I didn't quite get that. Could you try again?")
    retry = shortcut.dictate()
    shortcut.set_variable("question", retry.output("Dictated Text"))

    with shortcut.if_(
        retry.output("Dictated Text"), Condition.DOES_NOT_HAVE_ANY_VALUE
    ):
        shortcut.exit()

    with no_speech.otherwise():
        pass

# --- 2. Build the request body as text, so the prompt stays readable --------
body = shortcut.text(
    Text(
        '{\n'
        '  "system_instruction": {"parts": [{"text": "' + SYSTEM_PROMPT + '"}]},\n'
        '  "contents": [{"parts": [{"text": "',
        Variable("question"),
        '"}]}]\n'
        '}'
    )
)

# The key is blank here; ask_on_import below prompts for it at install time.
api_key = shortcut.text("")
shortcut.set_variable("key", api_key.output("Text"))
shortcut.ask_on_import(
    api_key,
    "WFTextActionText",
    "Paste your Google Gemini API key. Create one free at aistudio.google.com",
)

# --- 3. Silence notifications while the model is thinking -------------------
focus_on = shortcut.set_focus(
    "com.apple.donotdisturb.mode.default", "Do Not Disturb", enabled=True
)
shortcut.ask_on_import(
    focus_on, "FocusModes", "Which Focus should be on while it's thinking?",
    default_value={
        "Identifier": "com.apple.donotdisturb.mode.default",
        "DisplayString": "Do Not Disturb",
    },
)

response = shortcut.get_contents_of_url(
    Text(ENDPOINT, Variable("key")),
    method=HTTPMethod.POST,
    headers={"Content-Type": "application/json"},
    file=body.output("Text"),
)

shortcut.set_focus(
    "com.apple.donotdisturb.mode.default", "Do Not Disturb", enabled=False
)

# --- 4. Walk down candidates[0].content.parts[0].text ------------------------
parsed = shortcut.get_dictionary_from_input(response.output("Contents of URL"))
candidates = shortcut.get_dictionary_value(parsed.output("Dictionary"), "candidates")
first = shortcut.get_item_from_list(candidates.output("Dictionary Value"))
content = shortcut.get_dictionary_value(first.output("Item from List"), "content")
parts = shortcut.get_dictionary_value(content.output("Dictionary Value"), "parts")
part = shortcut.get_item_from_list(parts.output("Dictionary Value"))
answer = shortcut.get_dictionary_value(part.output("Item from List"), "text")

# --- 5. Speak it, or show the raw response if the walk came up empty --------
with shortcut.if_(
    answer.output("Dictionary Value").property("File Size"),
    Condition.DOES_NOT_HAVE_ANY_VALUE,
) as failed:
    shortcut.speak("Sorry, something went wrong talking to the model.")
    shortcut.set_clipboard(response.output("Contents of URL"))
    shortcut.show_result(response.output("Contents of URL"))

    with failed.otherwise():
        shortcut.speak(answer.output("Dictionary Value"), wait=True)


if __name__ == "__main__":
    path = shortcut.save(Path(__file__).with_name("VoiceAssistant.shortcut"))
    print(f"wrote {path} ({len(shortcut)} actions)\n")
    print(shortcut.describe())
