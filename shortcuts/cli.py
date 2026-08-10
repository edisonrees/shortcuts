"""Command-line interface: ``python -m shortcuts``."""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import sys
from pathlib import Path
from typing import Any

from . import aea, applearchive
from .shortcut import WFLOW_NAME, Shortcut, self_signed_certificate, unwrap, wrap_signed


def _plist_to_jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__data__": f"<{len(value)} bytes>"}
    if isinstance(value, dict):
        return {k: _plist_to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plist_to_jsonable(v) for v in value]
    return value


def cmd_info(args: argparse.Namespace) -> int:
    data = Path(args.file).read_bytes()

    if aea.is_aea(data):
        chain = aea.certificate_chain(data)
        print(f"container:  AEA1 (signed), {len(data):,} bytes")
        print(f"certificates: {len(chain)}")
        for i, der in enumerate(chain):
            print(f"  [{i}] {_describe_certificate(der)}")
    else:
        print(f"container:  none (unsigned property list), {len(data):,} bytes")

    shortcut = Shortcut.loads(data, verify=not args.no_verify)
    print()
    print(shortcut.describe())
    if shortcut.import_questions:
        print("\nimport questions:")
        for question in shortcut.import_questions:
            print(
                f"  action {question.action_index}"
                f".{question.parameter_key}: {question.text!r}"
            )
    return 0


def _describe_certificate(der: bytes) -> str:
    try:
        from cryptography import x509
    except ImportError:
        return f"<{len(der)} byte certificate; install cryptography to decode>"
    cert = x509.load_der_x509_certificate(der)
    return f"{cert.subject.rfc4514_string()}  (issuer: {cert.issuer.rfc4514_string()})"


def cmd_extract(args: argparse.Namespace) -> int:
    data = Path(args.file).read_bytes()
    plist_bytes = unwrap(data, verify=not args.no_verify)

    if args.format == "json":
        text = json.dumps(
            _plist_to_jsonable(plistlib.loads(plist_bytes)), indent=2, default=str
        )
        output = text.encode()
    elif args.format == "xml":
        output = plistlib.dumps(plistlib.loads(plist_bytes), fmt=plistlib.FMT_XML)
    else:
        output = plist_bytes

    if args.output:
        Path(args.output).write_bytes(output)
        print(f"wrote {len(output):,} bytes to {args.output}", file=sys.stderr)
    else:
        sys.stdout.buffer.write(output)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    """Run a Python script that builds a shortcut and save the result."""
    source = Path(args.script).read_text()
    namespace: dict[str, Any] = {"__name__": "__shortcut__", "__file__": args.script}
    exec(compile(source, args.script, "exec"), namespace)  # noqa: S102

    shortcut = namespace.get("shortcut")
    if not isinstance(shortcut, Shortcut):
        print(
            f"{args.script} must define a module-level `shortcut` variable "
            "holding a Shortcut instance",
            file=sys.stderr,
        )
        return 1

    path = shortcut.save(args.output, binary=not args.xml)
    print(f"wrote {path} ({len(shortcut)} actions)", file=sys.stderr)
    return 0


def cmd_repack(args: argparse.Namespace) -> int:
    """Rewrite a shortcut, optionally re-wrapping it in an AEA container."""
    shortcut = Shortcut.load(args.file, verify=not args.no_verify)

    if not args.self_sign:
        path = shortcut.save(args.output, binary=not args.xml)
        print(f"wrote {path}", file=sys.stderr)
        return 0

    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    container = wrap_signed(
        shortcut.dumps(binary=not args.xml),
        signing_key=key,
        # Without a certificate the container cannot be read back at all: the
        # signer's public key is an input to the key derivation.
        certificate_chain=[self_signed_certificate(key)],
    )
    path = Path(args.output)
    path.write_bytes(container)
    print(
        "note: self-signed containers are structurally valid and round-trip "
        "through this tool, but Apple's platforms only trust shortcuts signed "
        "by Apple's own service.",
        file=sys.stderr,
    )
    print(f"wrote {path}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m shortcuts",
        description="Inspect and build Apple Shortcuts (.shortcut) files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="summarize a shortcut file")
    info.add_argument("file")
    info.add_argument("--no-verify", action="store_true",
                      help="skip ECDSA signature verification")
    info.set_defaults(func=cmd_info)

    extract = sub.add_parser("extract", help=f"print the {WFLOW_NAME} property list")
    extract.add_argument("file")
    extract.add_argument("-o", "--output", help="write to a file instead of stdout")
    extract.add_argument("-f", "--format", choices=("json", "xml", "binary"),
                         default="json")
    extract.add_argument("--no-verify", action="store_true")
    extract.set_defaults(func=cmd_extract)

    build = sub.add_parser("build", help="run a builder script and save the shortcut")
    build.add_argument("script", help="a .py file defining a `shortcut` variable")
    build.add_argument("-o", "--output", required=True)
    build.add_argument("--xml", action="store_true", help="write an XML plist")
    build.set_defaults(func=cmd_build)

    repack = sub.add_parser("repack", help="rewrite a shortcut file")
    repack.add_argument("file")
    repack.add_argument("-o", "--output", required=True)
    repack.add_argument("--xml", action="store_true")
    repack.add_argument("--self-sign", action="store_true",
                        help="wrap in an AEA container signed with a throwaway key")
    repack.add_argument("--no-verify", action="store_true")
    repack.set_defaults(func=cmd_repack)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (aea.AEAError, applearchive.ArchiveError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        # Someone closed the pipe early — `… | head` is the usual case. Point
        # stdout at devnull so the interpreter's own flush at exit stays quiet.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
