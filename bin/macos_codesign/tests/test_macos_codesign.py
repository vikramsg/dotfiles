from __future__ import annotations

import sys
from pathlib import Path
from shutil import copy
from subprocess import run
from typing import TYPE_CHECKING

import pytest

from macos_codesign import (
    CodeSignature,
    CommandFailedError,
    CommandResult,
    Setup,
    SignTarget,
    SignTargetError,
    generate_certificate,
    install_identity,
    main,
    read_signature,
    run_command,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

type CommandResponses = dict[tuple[str, ...], CommandResult]

ON_MACOS = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS security and codesign")
SETUP_COULD_NOT_START = 2

ENTITLEMENTS = (
    "com.apple.security.cs.debugger",
    "com.apple.security.get-task-allow",
    "com.apple.security.cs.disable-library-validation",
    "com.apple.security.cs.allow-unsigned-executable-memory",
)
READ_ONLY = {
    ("DevToolsSecurity", "-status"),
    ("dseditgroup", "-o", "checkmember"),
    ("security", "find-identity"),
    ("codesign", "-dvv"),
    ("codesign", "-d", "--entitlements"),
    ("codesign", "--verify"),
    ("uv", "python", "find"),
}


def test_refuses_to_run_off_macos(fresh_host: CommandResponses, binary: Path, tmp_path: Path) -> None:
    # GIVEN
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main([str(binary)], runner, "linux", "alice", tmp_path)

    # THEN
    assert exit_code == SETUP_COULD_NOT_START
    assert runner.calls == []


def test_fresh_host_setup_runs_privileged_steps_then_signs(
    fresh_host: CommandResponses,
    binary: Path,
    tmp_path: Path,
) -> None:
    # GIVEN
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main([str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    changing = [call for call in runner.calls if not any(call[: len(key)] == key for key in READ_ONLY)]
    assert [call[:3] for call in changing] == [
        ("sudo", "DevToolsSecurity", "-enable"),
        ("sudo", "dseditgroup", "-o"),
        ("/usr/bin/openssl", "req", "-new"),
        ("sudo", "security", "import"),
        ("sudo", "security", "add-trusted-cert"),
        ("codesign", "--force", "--options"),
    ]
    assert changing[-1][-1] == str(binary)
    # The fake host still reads as fresh afterwards, so the final check reports failure.
    assert exit_code == 1


def test_ready_host_does_nothing(
    prepared_host: CommandResponses,
    ready_codesign_output: CommandResponses,
    binary: Path,
    tmp_path: Path,
) -> None:
    # GIVEN
    runner = FakeRunner(prepared_host | ready_codesign_output)

    # WHEN
    exit_code = main([str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == 0
    assert all(any(call[: len(key)] == key for key in READ_ONLY) for call in runner.calls)


def test_upgraded_binary_is_only_resigned_without_sudo(
    prepared_host: CommandResponses,
    binary: Path,
    tmp_path: Path,
) -> None:
    # GIVEN
    runner = FakeRunner(prepared_host)

    # WHEN
    main([str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    changing = [call for call in runner.calls if not any(call[: len(key)] == key for key in READ_ONLY)]
    assert len(changing) == 1
    assert changing[0][:2] == ("codesign", "--force")
    assert changing[0][-1] == str(binary)


def test_no_targets_sets_up_host_only(fresh_host: CommandResponses, tmp_path: Path) -> None:
    # GIVEN
    runner = FakeRunner(fresh_host)

    # WHEN
    main([], runner, "darwin", "alice", tmp_path)

    # THEN
    assert not any(call[0] == "codesign" for call in runner.calls)
    assert ("sudo", "DevToolsSecurity", "-enable") in runner.calls


def test_check_runs_only_read_commands(fresh_host: CommandResponses, binary: Path, tmp_path: Path) -> None:
    # GIVEN
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main(["--check", str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == 1
    assert all(any(call[: len(key)] == key for key in READ_ONLY) for call in runner.calls)


def test_failed_step_stops_the_run(fresh_host: CommandResponses, binary: Path, tmp_path: Path) -> None:
    # GIVEN
    fresh_host[("sudo", "DevToolsSecurity", "-enable")] = CommandResult(returncode=1, stdout="", stderr="denied")
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main([str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == 1
    assert runner.calls[-1] == ("sudo", "DevToolsSecurity", "-enable")


def test_failed_probe_stops_before_any_change(fresh_host: CommandResponses, binary: Path, tmp_path: Path) -> None:
    # GIVEN
    fresh_host[("DevToolsSecurity", "-status")] = CommandResult(returncode=1, stdout="", stderr="boom")
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main([str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == SETUP_COULD_NOT_START
    assert runner.calls == [("DevToolsSecurity", "-status")]


@pytest.mark.parametrize("raw", ["/usr/bin/true", "/System/Library/CoreServices/SystemVersion.plist"])
def test_refuses_system_paths(setup: Setup, raw: str) -> None:
    # GIVEN
    path = Path(raw)

    # WHEN
    with pytest.raises(SignTargetError) as error:
        SignTarget.parse(path, setup.protected)

    # THEN
    assert raw in str(error.value)


@pytest.mark.skipif(not Path("/USR/BIN/true").exists(), reason="needs a case-insensitive volume")
def test_refuses_system_path_spelled_in_another_case(setup: Setup) -> None:
    # GIVEN
    path = Path("/USR/BIN/true")

    # WHEN
    with pytest.raises(SignTargetError) as error:
        SignTarget.parse(path, setup.protected)

    # THEN
    assert "an Apple system binary" in str(error.value)


def test_refuses_a_file_that_is_not_mach_o(fresh_host: CommandResponses, tmp_path: Path) -> None:
    # GIVEN
    shim = tmp_path / "python"
    shim.write_text('#!/bin/sh\nexec python3.15 "$@"\n', encoding="utf-8")
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main([str(shim)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == SETUP_COULD_NOT_START
    assert runner.calls == []


def test_refuses_symlink_into_system_path(tmp_path: Path) -> None:
    # GIVEN
    protected = tmp_path / "system"
    protected.mkdir()
    binary = protected / "python3"
    binary.write_bytes(b"\xcf\xfa\xed\xfe")
    link = tmp_path / "python3"
    link.symlink_to(binary)

    # WHEN
    with pytest.raises(SignTargetError) as error:
        SignTarget.parse(link, (protected,))

    # THEN
    assert "an Apple system binary" in str(error.value)


def test_refuses_binary_in_an_xcode_bundle(fresh_host: CommandResponses, tmp_path: Path) -> None:
    # GIVEN
    binary = tmp_path / "Xcode-beta.app" / "Contents" / "Developer" / "usr" / "bin" / "python3"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"\xcf\xfa\xed\xfe")
    runner = FakeRunner(fresh_host)

    # WHEN
    exit_code = main(["--check", str(binary)], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == SETUP_COULD_NOT_START
    assert runner.calls == []


def test_signs_the_resolved_file_behind_symlinks(
    prepared_host: CommandResponses,
    binary: Path,
    tmp_path: Path,
) -> None:
    # GIVEN
    (tmp_path / "bin").mkdir()
    link = tmp_path / "bin" / "python3.15"
    link.symlink_to(binary)
    runner = FakeRunner(prepared_host)

    # WHEN
    main([str(link)], runner, "darwin", "alice", tmp_path)

    # THEN
    signed = [call[-1] for call in runner.calls if call[:2] == ("codesign", "--force")]
    assert signed == [str(binary.resolve())]


def test_uv_python_target_comes_from_uv(prepared_host: CommandResponses, binary: Path, tmp_path: Path) -> None:
    # GIVEN
    uv_find = ("uv", "python", "find", "--managed-python", "--no-project", "--system")
    prepared_host[(*uv_find, "3.15")] = CommandResult(returncode=0, stdout=f"{binary}\n", stderr="")
    runner = FakeRunner(prepared_host)

    # WHEN
    main(["--uv-python", "3.15"], runner, "darwin", "alice", tmp_path)

    # THEN
    assert (*uv_find, "3.15") in runner.calls
    assert any(call[:2] == ("codesign", "--force") and call[-1] == str(binary.resolve()) for call in runner.calls)


def test_uv_python_without_a_managed_install_stops(prepared_host: CommandResponses, tmp_path: Path) -> None:
    # GIVEN
    prepared_host[("uv", "python", "find")] = CommandResult(
        returncode=2,
        stdout="",
        stderr="error: No interpreter found for Python 3.12 in managed installations",
    )
    runner = FakeRunner(prepared_host)

    # WHEN
    exit_code = main(["--uv-python", "3.12"], runner, "darwin", "alice", tmp_path)

    # THEN
    assert exit_code == SETUP_COULD_NOT_START
    assert not any(call[0] in {"sudo", "codesign"} for call in runner.calls)


def test_install_identity_does_not_trust_a_certificate_whose_key_failed_to_import(
    fresh_host: CommandResponses,
    setup: Setup,
) -> None:
    # GIVEN
    fresh_host[("sudo", "security", "import")] = CommandResult(returncode=1, stdout="", stderr="import failed")
    runner = FakeRunner(fresh_host)

    # WHEN
    with pytest.raises(CommandFailedError):
        install_identity(runner, setup)

    # THEN
    key = next(Path(call[3]) for call in runner.calls if call[:3] == ("sudo", "security", "import"))
    assert not key.parent.exists()
    assert not any(call[:3] == ("sudo", "security", "add-trusted-cert") for call in runner.calls)


@ON_MACOS
def test_generated_certificate_is_for_code_signing_only(setup: Setup, tmp_path: Path) -> None:
    # GIVEN
    workdir = tmp_path

    # WHEN
    files = generate_certificate(run_command, setup, workdir)
    text = run(
        ["/usr/bin/openssl", "x509", "-in", str(files.certificate), "-noout", "-subject", "-text"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    # THEN
    assert setup.identity in text.splitlines()[0]
    assert "Code Signing" in text
    assert "Digital Signature" in text


@ON_MACOS
def test_generated_certificate_and_key_import_into_a_keychain(
    setup: Setup,
    tmp_path: Path,
    temp_keychain: Path,
) -> None:
    # GIVEN
    workdir = tmp_path / "cert"
    workdir.mkdir()

    # WHEN
    files = generate_certificate(run_command, setup, workdir)
    for item, extra in ((files.key, ["-T", "/usr/bin/codesign"]), (files.certificate, [])):
        run(
            ["/usr/bin/security", "import", str(item), "-k", str(temp_keychain), *extra],
            check=True,
        )
    identities = run(
        ["/usr/bin/security", "find-identity", "-p", "codesigning", str(temp_keychain)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    # THEN
    assert f'"{setup.identity}"' in identities


@ON_MACOS
def test_reads_real_codesign_output(setup: Setup, tmp_path: Path) -> None:
    # GIVEN
    binary = tmp_path / "python"
    copy(Path(sys.executable).resolve(), binary)
    run(["/usr/bin/codesign", "--remove-signature", str(binary)], check=True)
    target = SignTarget(path=binary)
    entitlements = tmp_path / "entitlements.plist"
    entitlements.write_bytes(setup.entitlements_plist())

    # WHEN
    unsigned = read_signature(run_command, target)
    run(
        [
            "/usr/bin/codesign",
            "--force",
            "--options",
            "runtime",
            "--entitlements",
            str(entitlements),
            "--sign",
            "-",
            str(binary),
        ],
        check=True,
        capture_output=True,
    )
    signed = read_signature(run_command, target)
    # Changing a signed page leaves codesign -d's report intact but fails verification.
    run(
        ["/usr/bin/install_name_tool", "-add_rpath", "/nonexistent", str(binary)],
        check=True,
        capture_output=True,
    )
    modified = read_signature(run_command, target)

    # THEN
    assert unsigned is None
    assert signed == CodeSignature(
        authority=None,
        hardened_runtime=True,
        entitlements=dict.fromkeys(ENTITLEMENTS, True),
        valid=True,
    )
    assert modified is not None
    assert not modified.valid


@pytest.fixture
def setup() -> Setup:
    return Setup(
        identity="local-codesign",
        keychain=Path("/Library/Keychains/System.keychain"),
        developer_group="_developer",
        openssl=Path("/usr/bin/openssl"),
        entitlements=ENTITLEMENTS,
        protected=(Path("/usr/bin"), Path("/System"), Path("/Library/Developer")),
    )


@pytest.fixture
def binary(tmp_path: Path) -> Path:
    path = tmp_path / "python3.15"
    path.write_bytes(b"\xcf\xfa\xed\xfe")
    return path


@pytest.fixture
def ready_codesign_output(setup: Setup) -> CommandResponses:
    """Answers from a binary already signed with the requested identity and entitlements."""
    return {
        ("codesign", "-dvv"): CommandResult(
            returncode=0,
            stdout="",
            stderr=(
                "Executable=/x/python3.15\nCodeDirectory v=20500 size=1 flags=0x10000(runtime) hashes=1+7\n"
                f"Authority={setup.identity}\nTeamIdentifier=not set\n"
            ),
        ),
        ("codesign", "-d", "--entitlements"): CommandResult(
            returncode=0,
            stdout=setup.entitlements_plist().decode(),
            stderr="",
        ),
        ("codesign", "--verify"): CommandResult(returncode=0, stdout="", stderr=""),
    }


@pytest.fixture
def fresh_host() -> CommandResponses:
    """Answers from a Mac that needs every setup step."""
    return {
        ("DevToolsSecurity", "-status"): CommandResult(
            returncode=0,
            stdout="Developer mode is currently disabled.\n",
            stderr="",
        ),
        ("dseditgroup", "-o", "checkmember"): CommandResult(
            returncode=67,
            stdout="no alice is NOT a member of _developer\n",
            stderr="",
        ),
        ("security", "find-identity"): CommandResult(
            returncode=0,
            stdout="     0 valid identities found\n",
            stderr="",
        ),
        ("codesign", "-dvv"): CommandResult(
            returncode=1,
            stdout="",
            stderr="python3.15: code object is not signed at all\n",
        ),
        ("codesign", "-d", "--entitlements"): CommandResult(
            returncode=1,
            stdout="",
            stderr="code object is not signed at all\n",
        ),
        ("sudo",): CommandResult(returncode=0, stdout="", stderr=""),
        ("/usr/bin/openssl",): CommandResult(returncode=0, stdout="", stderr=""),
        ("codesign", "--force"): CommandResult(returncode=0, stdout="", stderr=""),
    }


@pytest.fixture
def prepared_host(fresh_host: CommandResponses, setup: Setup) -> CommandResponses:
    """Answers from a Mac that needs only its binaries signed."""
    return fresh_host | {
        ("DevToolsSecurity", "-status"): CommandResult(
            returncode=0,
            stdout="Developer mode is currently enabled.\n",
            stderr="",
        ),
        ("dseditgroup", "-o", "checkmember"): CommandResult(
            returncode=0,
            stdout="yes alice is a member of _developer\n",
            stderr="",
        ),
        ("security", "find-identity"): CommandResult(
            returncode=0,
            stdout=f'  1) 830EF0BC5EFE244805A5DB4E2449F493B7DB7327 "{setup.identity}"\n     1 valid identities found\n',
            stderr="",
        ),
    }


@pytest.fixture
def temp_keychain(tmp_path: Path) -> Iterator[Path]:
    """Create a disposable keychain in tmp_path and delete it after the test."""
    keychain = tmp_path / "test.keychain"
    run(["/usr/bin/security", "create-keychain", "-p", "test", str(keychain)], check=True)
    try:
        run(["/usr/bin/security", "unlock-keychain", "-p", "test", str(keychain)], check=True)
        yield keychain
    finally:
        run(["/usr/bin/security", "delete-keychain", str(keychain)], check=False)


class FakeRunner:
    """Answer each call from the response with the longest matching command prefix."""

    def __init__(self, responses: CommandResponses) -> None:
        self.responses = responses
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: Sequence[str]) -> CommandResult:
        call = tuple(argv)
        self.calls.append(call)
        matches = [key for key in self.responses if call[: len(key)] == key]
        assert matches, f"unexpected command: {call}"
        return self.responses[max(matches, key=len)]
