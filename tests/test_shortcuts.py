"""Tests for reading and writing ``.shortcut`` files.

Run with ``python -m pytest tests`` or ``python tests/test_shortcuts.py``.

The tests that need the real Apple-signed sample are skipped when
``tests/fixtures/Siri.shortcut`` is missing, or when the optional ``liblzfse``
and ``cryptography`` packages are not installed.
"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shortcuts import (  # noqa: E402
    Color,
    Condition,
    DictionaryValue,
    Icon,
    Shortcut,
    Text,
    Variable,
    aea,
    applearchive,
    glyph,
)
from shortcuts.shortcut import (  # noqa: E402
    WFLOW_NAME,
    self_signed_certificate,
    unwrap,
    wrap_signed,
)
from shortcuts.tokens import utf16_len  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "Siri.shortcut"


def _have(module: str) -> bool:
    try:
        __import__(module)
    except ImportError:
        return False
    return True


needs_sample = pytest.mark.skipif(
    not FIXTURE.exists() or not _have("liblzfse") or not _have("cryptography"),
    reason="needs tests/fixtures/Siri.shortcut plus liblzfse and cryptography",
)
needs_crypto = pytest.mark.skipif(
    not _have("cryptography"), reason="needs the cryptography package"
)


# ---------------------------------------------------------------------------
# Tokens and text
# ---------------------------------------------------------------------------


def test_plain_text_serializes_to_a_bare_string():
    assert Text("hello").serialize() == "hello"


def test_text_with_a_token_uses_a_placeholder_and_a_range():
    serialized = Text("Hi ", Variable("name"), "!").serialize()
    assert serialized["WFSerializationType"] == "WFTextTokenString"
    assert serialized["Value"]["string"] == "Hi ￼!"
    assert list(serialized["Value"]["attachmentsByRange"]) == ["{3, 1}"]


def test_attachment_offsets_count_utf16_code_units_not_characters():
    # An emoji outside the BMP is two UTF-16 code units but one Python char.
    serialized = Text("🎉", Variable("v")).serialize()
    assert utf16_len("🎉") == 2
    assert list(serialized["Value"]["attachmentsByRange"]) == ["{2, 1}"]


def test_text_round_trips_through_parse():
    original = Text("a ", Variable("x"), " b ", Variable("y"))
    parsed = Text.parse(original.serialize())
    assert parsed.serialize() == original.serialize()


def test_text_parse_handles_astral_characters():
    original = Text("🎉 party ", Variable("x"), " 🎉")
    parsed = Text.parse(original.serialize())
    assert parsed.to_string() == original.to_string()
    assert parsed.serialize() == original.serialize()


def test_aggrandizements_attach_to_a_token():
    token = Variable("response").key("candidates").property("File Size")
    aggrandizements = token.token_dict()["Aggrandizements"]
    assert [a["Type"] for a in aggrandizements] == [
        "WFDictionaryValueVariableAggrandizement",
        "WFPropertyVariableAggrandizement",
    ]
    # The original token is untouched.
    assert "Aggrandizements" not in Variable("response").token_dict()


def test_dictionary_value_types():
    serialized = DictionaryValue(
        {"text": "a", "count": 3, "flag": True, "nested": {"k": "v"}, "arr": ["x"]}
    ).serialize()
    items = serialized["Value"]["WFDictionaryFieldValueItems"]
    assert [i["WFItemType"] for i in items] == [0, 3, 4, 1, 2]


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------


def test_output_reference_binds_to_the_producing_action():
    sc = Shortcut()
    dictated = sc.dictate()
    sc.set_variable("A", dictated.output("Dictated Text"))

    ref = sc[1].parameters["WFInput"]["Value"]
    assert ref["Type"] == "ActionOutput"
    assert ref["OutputUUID"] == dictated.uuid
    assert ref["OutputName"] == "Dictated Text"


def test_actions_have_no_uuid_until_their_output_is_used():
    sc = Shortcut()
    action = sc.text("hi")
    assert action.uuid is None
    action.output("Text")
    assert action.uuid is not None


def test_none_parameters_are_dropped():
    sc = Shortcut()
    sc.speak("hi")  # voice/rate/pitch all default to None
    assert set(sc[0].parameters) == {"WFText"}


def test_if_block_emits_start_else_and_end_with_one_group_id():
    sc = Shortcut()
    with sc.if_(Variable("A"), Condition.HAS_ANY_VALUE) as branch:
        sc.speak("yes")
        with branch.otherwise():
            sc.speak("no")

    modes = [
        a.parameters.get("WFControlFlowMode")
        for a in sc
        if "WFControlFlowMode" in a.parameters
    ]
    assert modes == [0, 1, 2]
    group_ids = {
        a.parameters["GroupingIdentifier"]
        for a in sc
        if "GroupingIdentifier" in a.parameters
    }
    assert len(group_ids) == 1
    assert [a.identifier for a in sc] == [
        "is.workflow.actions.conditional",
        "is.workflow.actions.speaktext",
        "is.workflow.actions.conditional",
        "is.workflow.actions.speaktext",
        "is.workflow.actions.conditional",
    ]


def test_if_block_without_an_else_still_emits_the_else_marker():
    # Shortcuts always writes all three markers, even for an empty else.
    sc = Shortcut()
    with sc.if_(Variable("A"), Condition.HAS_ANY_VALUE):
        sc.speak("yes")
    modes = [
        a.parameters.get("WFControlFlowMode")
        for a in sc
        if "WFControlFlowMode" in a.parameters
    ]
    assert modes == [0, 1, 2]


def test_nested_blocks_keep_separate_group_ids():
    sc = Shortcut()
    with sc.if_(Variable("A"), Condition.HAS_ANY_VALUE):
        with sc.repeat(3):
            sc.speak("hi")
    outer = sc[0].parameters["GroupingIdentifier"]
    inner = sc[1].parameters["GroupingIdentifier"]
    assert outer != inner
    assert sc[-1].parameters["GroupingIdentifier"] == outer


def test_repeat_blocks_have_no_else_marker():
    # Only conditionals and menus have middle markers; loops are start/end.
    sc = Shortcut()
    with sc.repeat(3):
        sc.speak("hi")
    modes = [
        a.parameters["WFControlFlowMode"]
        for a in sc
        if "WFControlFlowMode" in a.parameters
    ]
    assert modes == [0, 2]
    assert sc[0].parameters["WFRepeatCount"] == 3


def test_repeat_blocks_reject_an_else_branch():
    sc = Shortcut()
    with pytest.raises(TypeError, match="no else branch"):
        with sc.repeat(2) as loop:
            loop.otherwise()


def test_block_output_is_only_available_after_the_block_closes():
    sc = Shortcut()
    with sc.repeat_each(Variable("items")) as loop:
        with pytest.raises(RuntimeError, match="after it closes"):
            loop.output("Repeat Results")
    assert loop.output("Repeat Results").output_uuid == sc[-1].uuid


def test_conditional_input_carries_the_extra_variable_wrapper():
    sc = Shortcut()
    with sc.if_(Variable("A"), Condition.CONTAINS, "hi"):
        pass
    wf_input = sc[0].parameters["WFInput"]
    assert wf_input["Type"] == "Variable"
    assert wf_input["Variable"]["WFSerializationType"] == "WFTextTokenAttachment"
    assert sc[0].parameters["WFConditionalActionString"] == "hi"


def test_numeric_operands_use_wf_number_value():
    sc = Shortcut()
    with sc.if_(Variable("n"), Condition.GREATER_THAN, 5):
        pass
    assert sc[0].parameters["WFNumberValue"] == 5
    assert "WFConditionalActionString" not in sc[0].parameters


def test_binary_conditions_require_an_operand():
    sc = Shortcut()
    with pytest.raises(ValueError, match="operand"):
        sc.if_(Variable("A"), Condition.CONTAINS)


def test_menu_emits_one_else_marker_per_case():
    sc = Shortcut()
    with sc.menu("Pick", ["Coffee", "Tea"]) as m:
        with m.case("Coffee"):
            sc.speak("brewing")
        with m.case("Tea"):
            sc.speak("steeping")

    titles = [
        a.parameters.get("WFMenuItemTitle")
        for a in sc
        if a.parameters.get("WFControlFlowMode") == 1
    ]
    assert titles == ["Coffee", "Tea"]
    assert sc[-1].parameters["WFControlFlowMode"] == 2
    assert sc[0].parameters["WFMenuItems"] == ["Coffee", "Tea"]


def test_get_contents_of_url_rejects_two_bodies():
    sc = Shortcut()
    with pytest.raises(ValueError, match="only one request body"):
        sc.get_contents_of_url("https://x", json={"a": 1}, form={"b": 2})


def test_import_question_points_at_the_right_action():
    sc = Shortcut()
    sc.speak("hi")
    key = sc.text("")
    sc.ask_on_import(key, "WFTextActionText", "Paste your API key")
    assert sc.import_questions[0].action_index == 1
    assert sc.to_plist()["WFWorkflowImportQuestions"][0]["ActionIndex"] == 1


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def test_icon_colour_is_stored_as_a_signed_int32():
    icon = Icon(color=Color.GRAY, glyph=glyph("robot"))
    assert icon.to_plist()["WFWorkflowIconStartColor"] == -1263359489
    assert Icon.from_plist(icon.to_plist()).color_name == "GRAY"


def test_document_round_trips_through_a_plist(tmp_path):
    sc = Shortcut(icon=Icon(color=Color.BLUE, glyph=glyph("robot")))
    answer = sc.ask("Name?")
    sc.set_variable("name", answer.output("Provided Input"))
    with sc.if_(Variable("name"), Condition.HAS_ANY_VALUE) as branch:
        sc.speak(Text("Hello, ", Variable("name")))
        with branch.otherwise():
            sc.speak("Nobody there")

    path = sc.save(tmp_path / "t.shortcut")
    reloaded = Shortcut.load(path)
    assert reloaded.to_plist() == sc.to_plist()
    assert len(reloaded) == len(sc)


def test_xml_and_binary_plists_agree(tmp_path):
    sc = Shortcut()
    sc.speak("hi")
    binary = Shortcut.load(sc.save(tmp_path / "b.shortcut", binary=True))
    xml = Shortcut.load(sc.save(tmp_path / "x.shortcut", binary=False))
    assert binary.to_plist() == xml.to_plist()


def test_unknown_top_level_keys_survive_a_round_trip():
    sc = Shortcut.from_plist({"WFWorkflowActions": [], "SomeFutureKey": 7})
    assert sc.to_plist()["SomeFutureKey"] == 7


# ---------------------------------------------------------------------------
# Containers
# ---------------------------------------------------------------------------


def test_apple_archive_round_trips():
    archive = applearchive.single_file(WFLOW_NAME, b"payload", mtime=(123, 456))
    entries = applearchive.parse(archive)
    assert [e.path for e in entries] == ["", WFLOW_NAME]
    assert entries[0].is_directory and entries[1].is_file
    assert entries[1].data == b"payload"
    assert applearchive.build(entries) == archive


def test_apple_archive_rejects_bad_magic():
    with pytest.raises(applearchive.ArchiveError, match="magic"):
        applearchive.parse(b"XXXX" + b"\x00" * 20)


# A throwaway "public key". Profile 0 only feeds these bytes into HKDF, so any
# 65 bytes work for tests that do not verify a signature.
FAKE_PUB = b"\x04" + bytes(64)


def test_aea_round_trips_without_a_signing_key():
    payload = b"the quick brown fox" * 1000
    container = aea.encode(payload, signature_pub_raw=FAKE_PUB, auth_data=b"meta")
    assert aea.is_aea(container)
    assert aea.decode(container, verify=False, signature_pub_raw=FAKE_PUB) == payload


def test_aea_needs_the_signing_key_to_derive_the_main_key():
    # Profile 0 mixes the signer's public key into the key derivation, so a
    # container without a certificate chain cannot be read without being told.
    container = aea.encode(b"hi", signature_pub_raw=FAKE_PUB)
    with pytest.raises(aea.ParseError, match="certificate chain"):
        aea.decode(container, verify=False)


def test_aea_rejects_a_wrong_signing_key():
    container = aea.encode(b"hi", signature_pub_raw=FAKE_PUB)
    other = b"\x04" + bytes(63) + b"\x01"
    with pytest.raises(aea.MACValidationError):
        aea.decode(container, verify=False, signature_pub_raw=other)


def test_aea_detects_tampering():
    container = bytearray(aea.encode(b"hello world", signature_pub_raw=FAKE_PUB))
    container[-1] ^= 0xFF
    with pytest.raises(aea.MACValidationError):
        aea.decode(bytes(container), verify=False, signature_pub_raw=FAKE_PUB)


def test_aea_spans_multiple_clusters():
    # Smallest legal geometry, so a modest payload still needs two clusters.
    payload = bytes(range(256)) * 6000  # ~1.5 MB
    container = aea.encode(
        payload,
        signature_pub_raw=FAKE_PUB,
        segment_size=0x4000,
        segments_per_cluster=32,
    )
    assert aea.decode(container, verify=False, signature_pub_raw=FAKE_PUB) == payload


@pytest.mark.parametrize("compression", [aea.Compression.NONE, aea.Compression.ZLIB,
                                         aea.Compression.LZMA])
def test_aea_compression_algorithms(compression):
    payload = b"compress me " * 5000
    container = aea.encode(payload, signature_pub_raw=FAKE_PUB, compression=compression)
    assert aea.decode(container, verify=False, signature_pub_raw=FAKE_PUB) == payload


def test_aea_rejects_encrypted_profiles():
    container = bytearray(aea.encode(b"x", signature_pub_raw=FAKE_PUB))
    container[4] = 2  # profile 2: symmetric encryption, signed
    with pytest.raises(aea.UnsupportedProfileError):
        aea.decode(bytes(container), verify=False)


@needs_crypto
def test_self_signed_container_verifies(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    sc = Shortcut()
    sc.speak("hello")
    path = sc.save(tmp_path / "signed.shortcut", sign_with=key)

    data = path.read_bytes()
    assert aea.is_aea(data)
    # Without a certificate chain the reader has no way to find the signing key.
    with pytest.raises(aea.ParseError, match="certificate chain"):
        Shortcut.loads(data)

    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    assert Shortcut.loads(data, signature_pub_raw=pub).to_plist() == sc.to_plist()


@needs_crypto
def test_signed_container_with_a_certificate_chain_verifies():
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    sc = Shortcut()
    sc.speak("hello")
    container = wrap_signed(
        sc.dumps(),
        signing_key=key,
        certificate_chain=[self_signed_certificate(key)],
    )
    # Full path: signature verification, then archive, then plist.
    assert Shortcut.loads(container).to_plist() == sc.to_plist()

    tampered = bytearray(container)
    tampered[20] ^= 0xFF
    with pytest.raises(aea.AEAError):
        Shortcut.loads(bytes(tampered))


# ---------------------------------------------------------------------------
# The real, Apple-signed sample
# ---------------------------------------------------------------------------


@needs_sample
def test_sample_parses_and_verifies():
    sc = Shortcut.load(FIXTURE)  # verify=True by default
    assert len(sc) == 46
    assert sc.client_version == "5025.0.25.103"
    assert sc.icon.color_name == "GRAY"
    assert sc.types == ["Watch", "WFWorkflowTypeShowInSearch"]
    assert len(sc.import_questions) == 3


@needs_sample
def test_sample_signature_is_checked():
    data = bytearray(FIXTURE.read_bytes())
    # Flip a byte in the payload; the segment MAC catches it first.
    data[-1] ^= 0xFF
    with pytest.raises(aea.AEAError):
        Shortcut.loads(bytes(data))


@needs_sample
def test_sample_document_model_is_lossless():
    original = plistlib.loads(unwrap(FIXTURE.read_bytes()))
    assert Shortcut.from_plist(original).to_plist() == original


@needs_sample
def test_sample_apple_archive_rebuilds_byte_for_byte():
    archive = aea.decode(FIXTURE.read_bytes(), verify=False)
    assert applearchive.build(applearchive.parse(archive)) == archive


@needs_sample
def test_sample_text_attachments_round_trip():
    sc = Shortcut.load(FIXTURE, verify=False)
    checked = 0
    for action in sc:
        for value in action.parameters.values():
            if (
                isinstance(value, dict)
                and value.get("WFSerializationType") == "WFTextTokenString"
            ):
                assert Text.parse(value).serialize() == value
                checked += 1
    assert checked >= 4


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
