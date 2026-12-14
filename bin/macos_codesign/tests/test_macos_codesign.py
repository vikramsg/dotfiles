import plistlib
import shutil
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

import macos_codesign
import pytest
from macos_codesign import (
    AddToDeveloperGroup,
    CodeSignature,
    CommandResult,
    EnableDeveloperMode,
    InstallIdentity,
    Setup,
    Sign,
    SignTarget,
    SignTargetError,
)

on_macos = pytest.mark.skipif(
    sys.platform != "darwin", reason="needs macOS security and codesign"
)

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


class FakeRunner:
    """Answers each command from the response whose key is the longest prefix of its argv."""

    def __init__(self) -> None:
        self.responses: dict[tuple[str, ...], CommandResult] = {}
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: Sequence[str]) -> CommandResult:
        call = tuple(argv)
        self.calls.append(call)
        matches = [key for key in self.responses if call[: len(key)] == key]
        assert matches, f"unexpected command: {call}"
        return self.responses[max(matches, key=len)]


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
def ready_codesign_output(setup: Setup) -> dict[tuple[str, ...], CommandResult]:
    """codesign -d answers for a binary signed by the identity, hardened, with exactly the entitlements."""
    return {
        ("codesign", "-dvv"): CommandResult(
            0,
            "",
            "Executable=/x/python3.15\nCodeDirectory v=20500 size=1 flags=0x10000(runtime) hashes=1+7\n"
            f"Authority={setup.identity}\nTeamIdentifier=not set\n",
        ),
        ("codesign", "-d", "--entitlements"): CommandResult(
            0, setup.entitlements_plist().decode(), ""
        ),
        ("codesign", "--verify"): CommandResult(0, "", ""),
    }


@pytest.fixture
def fresh_host() -> FakeRunner:
    """A Mac with developer mode off, the user outside _developer, no identity and unsigned binaries."""
    runner = FakeRunner()
    runner.responses = {
        ("DevToolsSecurity", "-status"): CommandResult(
            0, "Developer mode is currently disabled.\n", ""
        ),
        ("dseditgroup", "-o", "checkmember"): CommandResult(
            67, "no alice is NOT a member of _developer\n", ""
        ),
        ("security", "find-identity"): CommandResult(
            0, "     0 valid identities found\n", ""
        ),
        ("codesign", "-dvv"): CommandResult(
            1, "", "python3.15: code object is not signed at all\n"
        ),
        ("codesign", "-d", "--entitlements"): CommandResult(
            1, "", "code object is not signed at all\n"
        ),
        ("sudo",): CommandResult(0, "", ""),
        ("/usr/bin/openssl",): CommandResult(0, "", ""),
        ("codesign", "--force"): CommandResult(0, "", ""),
    }
    return runner


@pytest.fixture
def prepared_host(fresh_host: FakeRunner, setup: Setup) -> FakeRunner:
    """A Mac where developer mode, group membership and the identity are already in place."""
    fresh_host.responses |= {
        ("DevToolsSecurity", "-status"): CommandResult(
            0, "Developer mode is currently enabled.\n", ""
        ),
        ("dseditgroup", "-o", "checkmember"): CommandResult(
            0, "yes alice is a member of _developer\n", ""
        ),
        ("security", "find-identity"): CommandResult(
            0,
            f'  1) 830EF0BC5EFE244805A5DB4E2449F493B7DB7327 "{setup.identity}"\n     1 valid identities found\n',
            "",
        ),
    }
    return fresh_host


@pytest.fixture
def temp_keychain(tmp_path: Path) -> Iterator[Path]:
    """A disposable keychain in tmp_path, deleted afterwards; the live keychains are never touched."""
    keychain = tmp_path / "test.keychain"
    subprocess.run(
        ["security", "create-keychain", "-p", "test", str(keychain)], check=True
    )
    try:
        subprocess.run(
            ["security", "unlock-keychain", "-p", "test", str(keychain)], check=True
        )
        yield keychain
    finally:
        subprocess.run(["security", "delete-keychain", str(keychain)], check=False)


def test_refuses_to_run_off_macos(
    fresh_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    assert (
        macos_codesign.main([str(binary)], fresh_host, "linux", "alice", tmp_path) == 2
    )
    assert fresh_host.calls == []


def test_fresh_host_plans_every_step_in_order(
    fresh_host: FakeRunner, setup: Setup, binary: Path
) -> None:
    target = SignTarget.parse(binary, setup.protected)
    state = macos_codesign.read_host_state(fresh_host, setup, "alice", [target])

    assert macos_codesign.plan(state, setup, "alice") == [
        EnableDeveloperMode(),
        AddToDeveloperGroup("alice", "_developer"),
        InstallIdentity(),
        Sign(target),
    ]


def test_fresh_host_setup_runs_privileged_steps_then_signs(
    fresh_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    exit_code = macos_codesign.main(
        [str(binary)], fresh_host, "darwin", "alice", tmp_path
    )

    changing = [
        call
        for call in fresh_host.calls
        if not any(call[: len(key)] == key for key in READ_ONLY)
    ]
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
    prepared_host: FakeRunner, ready_codesign_output: dict, binary: Path, tmp_path: Path
) -> None:
    prepared_host.responses |= ready_codesign_output

    assert (
        macos_codesign.main([str(binary)], prepared_host, "darwin", "alice", tmp_path)
        == 0
    )
    assert all(
        any(call[: len(key)] == key for key in READ_ONLY)
        for call in prepared_host.calls
    )


def test_upgraded_binary_is_only_resigned_without_sudo(
    prepared_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    macos_codesign.main([str(binary)], prepared_host, "darwin", "alice", tmp_path)

    changing = [
        call
        for call in prepared_host.calls
        if not any(call[: len(key)] == key for key in READ_ONLY)
    ]
    assert len(changing) == 1
    assert changing[0][:2] == ("codesign", "--force")
    assert changing[0][-1] == str(binary)


def test_no_targets_sets_up_host_only(fresh_host: FakeRunner, tmp_path: Path) -> None:
    macos_codesign.main([], fresh_host, "darwin", "alice", tmp_path)

    assert not any(call[0] == "codesign" for call in fresh_host.calls)
    assert ("sudo", "DevToolsSecurity", "-enable") in fresh_host.calls


def test_check_runs_only_read_commands(
    fresh_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    assert (
        macos_codesign.main(
            ["--check", str(binary)], fresh_host, "darwin", "alice", tmp_path
        )
        == 1
    )
    assert all(
        any(call[: len(key)] == key for key in READ_ONLY) for call in fresh_host.calls
    )


def test_failed_step_stops_the_run(
    fresh_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    fresh_host.responses[("sudo", "DevToolsSecurity", "-enable")] = CommandResult(
        1, "", "denied"
    )

    assert (
        macos_codesign.main([str(binary)], fresh_host, "darwin", "alice", tmp_path) == 1
    )
    assert fresh_host.calls[-1] == ("sudo", "DevToolsSecurity", "-enable")


@pytest.mark.parametrize(
    ("signature", "matches"),
    [
        (CodeSignature(None, True, dict.fromkeys(ENTITLEMENTS, True), True), False),
        (
            CodeSignature(
                "Someone Else", True, dict.fromkeys(ENTITLEMENTS, True), True
            ),
            False,
        ),
        (
            CodeSignature(
                "local-codesign", False, dict.fromkeys(ENTITLEMENTS, True), True
            ),
            False,
        ),
        (
            CodeSignature(
                "local-codesign", True, dict.fromkeys(ENTITLEMENTS[:3], True), True
            ),
            False,
        ),
        (
            CodeSignature(
                "local-codesign",
                True,
                {**dict.fromkeys(ENTITLEMENTS, True), "extra": True},
                True,
            ),
            False,
        ),
        (
            CodeSignature(
                "local-codesign", True, dict.fromkeys(ENTITLEMENTS, True), False
            ),
            False,
        ),
        (
            CodeSignature(
                "local-codesign", True, dict.fromkeys(ENTITLEMENTS, True), True
            ),
            True,
        ),
    ],
    ids=[
        "adhoc",
        "other-authority",
        "not-hardened",
        "missing-entitlement",
        "extra-entitlement",
        "invalid",
        "ready",
    ],
)
def test_only_an_exact_signature_matches(
    setup: Setup, signature: CodeSignature, matches: bool
) -> None:
    assert signature.matches(setup) is matches


def test_reads_signature_from_codesign_report(
    ready_codesign_output: dict, setup: Setup, binary: Path
) -> None:
    runner = FakeRunner()
    runner.responses = ready_codesign_output

    assert macos_codesign.read_signature(runner, SignTarget(binary)) == CodeSignature(
        setup.identity, True, dict.fromkeys(ENTITLEMENTS, True), True
    )


def test_failed_probe_stops_before_any_change(
    fresh_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    fresh_host.responses[("DevToolsSecurity", "-status")] = CommandResult(1, "", "boom")

    assert (
        macos_codesign.main([str(binary)], fresh_host, "darwin", "alice", tmp_path) == 2
    )
    assert fresh_host.calls == [("DevToolsSecurity", "-status")]


@pytest.mark.parametrize(
    "raw", ["/usr/bin/true", "/System/Library/CoreServices/SystemVersion.plist"]
)
def test_refuses_system_paths(setup: Setup, raw: str) -> None:
    with pytest.raises(SignTargetError):
        SignTarget.parse(Path(raw), setup.protected)


@pytest.mark.skipif(
    not Path("/USR/BIN/true").exists(), reason="needs a case-insensitive volume"
)
def test_refuses_system_path_spelled_in_another_case(setup: Setup) -> None:
    with pytest.raises(SignTargetError):
        SignTarget.parse(Path("/USR/BIN/true"), setup.protected)


def test_refuses_a_file_that_is_not_mach_o(
    fresh_host: FakeRunner, tmp_path: Path
) -> None:
    shim = tmp_path / "python"
    shim.write_text('#!/bin/sh\nexec python3.15 "$@"\n')

    assert (
        macos_codesign.main([str(shim)], fresh_host, "darwin", "alice", tmp_path) == 2
    )
    assert fresh_host.calls == []


def test_refuses_symlink_into_system_path(setup: Setup, tmp_path: Path) -> None:
    link = tmp_path / "python3"
    link.symlink_to("/usr/bin/true")

    with pytest.raises(SignTargetError):
        SignTarget.parse(link, setup.protected)


def test_refuses_binary_in_an_xcode_bundle(
    fresh_host: FakeRunner, tmp_path: Path
) -> None:
    binary = (
        tmp_path
        / "Xcode-beta.app"
        / "Contents"
        / "Developer"
        / "usr"
        / "bin"
        / "python3"
    )
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"")

    assert (
        macos_codesign.main(
            ["--check", str(binary)], fresh_host, "darwin", "alice", tmp_path
        )
        == 2
    )
    assert fresh_host.calls == []


def test_signs_the_resolved_file_behind_symlinks(
    prepared_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "bin").mkdir()
    link = tmp_path / "bin" / "python3.15"
    link.symlink_to(binary)

    macos_codesign.main([str(link)], prepared_host, "darwin", "alice", tmp_path)

    signed = [
        call[-1] for call in prepared_host.calls if call[:2] == ("codesign", "--force")
    ]
    assert signed == [str(binary.resolve())]


def test_uv_python_target_comes_from_uv(
    prepared_host: FakeRunner, binary: Path, tmp_path: Path
) -> None:
    uv_find = ("uv", "python", "find", "--managed-python", "--no-project", "--system")
    prepared_host.responses[(*uv_find, "3.15")] = CommandResult(0, f"{binary}\n", "")

    macos_codesign.main(
        ["--uv-python", "3.15"], prepared_host, "darwin", "alice", tmp_path
    )

    assert (*uv_find, "3.15") in prepared_host.calls
    assert any(
        call[:2] == ("codesign", "--force") and call[-1] == str(binary.resolve())
        for call in prepared_host.calls
    )


def test_uv_python_without_a_managed_install_stops(
    prepared_host: FakeRunner, tmp_path: Path
) -> None:
    prepared_host.responses[("uv", "python", "find")] = CommandResult(
        2, "", "error: No interpreter found for Python 3.12 in managed installations"
    )

    assert (
        macos_codesign.main(
            ["--uv-python", "3.12"], prepared_host, "darwin", "alice", tmp_path
        )
        == 2
    )
    assert not any(call[0] in {"sudo", "codesign"} for call in prepared_host.calls)


def test_install_identity_does_not_trust_a_certificate_whose_key_failed_to_import(
    fresh_host: FakeRunner, setup: Setup
) -> None:
    fresh_host.responses[("sudo", "security", "import")] = CommandResult(
        1, "", "import failed"
    )

    with pytest.raises(macos_codesign.CommandFailed):
        macos_codesign.install_identity(fresh_host, setup)

    key = next(
        Path(call[3])
        for call in fresh_host.calls
        if call[:3] == ("sudo", "security", "import")
    )
    assert not key.parent.exists()
    assert not any(
        call[:3] == ("sudo", "security", "add-trusted-cert")
        for call in fresh_host.calls
    )


def test_entitlements_plist_grants_exactly_the_entitlements(
    setup: Setup, tmp_path: Path
) -> None:
    plist = tmp_path / "entitlements.plist"
    plist.write_bytes(setup.entitlements_plist())

    assert plistlib.loads(plist.read_bytes()) == dict.fromkeys(ENTITLEMENTS, True)
    if shutil.which("plutil"):
        assert (
            subprocess.run(
                ["plutil", "-lint", str(plist)], check=False, capture_output=True
            ).returncode
            == 0
        )


@on_macos
def test_generated_certificate_is_for_code_signing_only(
    setup: Setup, tmp_path: Path
) -> None:
    cert, _ = macos_codesign.generate_certificate(
        macos_codesign.run_command, setup, tmp_path
    )

    text = subprocess.run(
        ["/usr/bin/openssl", "x509", "-in", str(cert), "-noout", "-subject", "-text"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert setup.identity in text.splitlines()[0]
    assert "Code Signing" in text
    assert "Digital Signature" in text


@on_macos
def test_generated_certificate_and_key_import_into_a_keychain(
    setup: Setup, tmp_path: Path, temp_keychain: Path
) -> None:
    workdir = tmp_path / "cert"
    workdir.mkdir()
    cert, key = macos_codesign.generate_certificate(
        macos_codesign.run_command, setup, workdir
    )

    for item, extra in ((key, ["-T", "/usr/bin/codesign"]), (cert, [])):
        subprocess.run(
            ["security", "import", str(item), "-k", str(temp_keychain), *extra],
            check=True,
        )

    identities = subprocess.run(
        ["security", "find-identity", "-p", "codesigning", str(temp_keychain)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert f'"{setup.identity}"' in identities


@on_macos
def test_reads_real_codesign_output(setup: Setup, tmp_path: Path) -> None:
    binary = tmp_path / "python"
    shutil.copy(Path(sys.executable).resolve(), binary)
    subprocess.run(["codesign", "--remove-signature", str(binary)], check=True)
    assert (
        macos_codesign.read_signature(macos_codesign.run_command, SignTarget(binary))
        is None
    )

    entitlements = tmp_path / "entitlements.plist"
    entitlements.write_bytes(setup.entitlements_plist())
    subprocess.run(
        [
            "codesign",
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

    assert macos_codesign.read_signature(
        macos_codesign.run_command, SignTarget(binary)
    ) == CodeSignature(None, True, dict.fromkeys(ENTITLEMENTS, True), True)

    # Changing a signed page leaves codesign -d's report intact but fails verification.
    subprocess.run(
        ["install_name_tool", "-add_rpath", "/nonexistent", str(binary)],
        check=True,
        capture_output=True,
    )
    signature = macos_codesign.read_signature(
        macos_codesign.run_command, SignTarget(binary)
    )
    assert signature is not None
    assert not signature.valid
