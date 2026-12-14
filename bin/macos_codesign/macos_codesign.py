#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# ///
"""Set up this Mac so local profilers and debuggers can read processes without sudo.

Out-of-process samplers and debuggers (Python 3.15's `profiling.sampling`, py-spy, austin,
memray, gdb) read another process through `task_for_pid()`. A non-root caller may only do
that when developer mode is on, the user is in `_developer`, and the binary involved is
signed with debugger entitlements. Python binaries from uv (python-build-standalone) are
unsigned, so they need signing after every install or upgrade.

This script checks each of those, then does only what is missing, in this order:

1. `sudo DevToolsSecurity -enable` when developer mode is off.
2. `sudo dseditgroup` to add the user to `_developer` when they are not a member.
3. When the System keychain has no valid code-signing identity with the given name:
   generate a self-signed code-signing certificate with `/usr/bin/openssl`, then
   `sudo security` to import its key, which only `/usr/bin/codesign` may use, and then
   trust the certificate for code signing.
4. `codesign` each target binary with the hardened runtime and debugger entitlements, as
   the current user, unless it already carries exactly that signature.

With no targets it does steps 1 to 3 only. Rerun it with the target after an upgrade: the
new binary is unsigned, so only step 4 runs and nothing prompts. `--check` reads the same
state, prints what would run, and exits 1 when anything is missing, without changing
anything.

Targets are binary paths, or `--uv-python VERSION` for uv's own managed interpreter of that
version (never a virtual environment or a Homebrew or system Python). Symlinks are
resolved first, and Apple system binaries (under /usr/bin, /System, /Library/Developer,
Xcode and similar) are refused.

Usage:
    bin/macos_codesign/macos_codesign.py [--check] [--identity NAME] [--uv-python VERSION ...] [BINARY ...]
"""

from __future__ import annotations

import argparse
import getpass
import plistlib
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str]], CommandResult]


def run_command(argv: Sequence[str]) -> CommandResult:
    """Run ``argv`` and capture its output; ``sudo`` still prompts on the terminal."""
    completed = subprocess.run(list(argv), capture_output=True, text=True, check=False)
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


class CommandFailed(RuntimeError):
    def __init__(self, argv: Sequence[str], result: CommandResult) -> None:
        detail = (result.stderr or result.stdout).strip()
        super().__init__(f"{' '.join(argv)} exited {result.returncode}: {detail}")


def run_checked(runner: Runner, argv: Sequence[str]) -> CommandResult:
    result = runner(argv)
    if result.returncode != 0:
        raise CommandFailed(argv, result)
    return result


@dataclass(frozen=True)
class Setup:
    """What this run signs with and what it refuses to sign, chosen in ``main``."""

    identity: str
    keychain: Path
    # Members may use task_for_pid() through developer tools once developer mode is on.
    developer_group: str
    openssl: Path
    # Each key is set to true in the signature.
    entitlements: tuple[str, ...]
    protected: tuple[Path, ...]

    def entitlements_plist(self) -> bytes:
        return plistlib.dumps(dict.fromkeys(self.entitlements, True))


class SignTargetError(ValueError):
    pass


@dataclass(frozen=True)
class SignTarget:
    """A binary to sign: a resolved, existing Mach-O file outside every protected directory."""

    path: Path

    @classmethod
    def parse(cls, raw: Path, protected: Sequence[Path]) -> SignTarget:
        path = raw.expanduser().resolve()
        if not path.is_file():
            raise SignTargetError(f"{raw} resolves to {path}, which is not a file")
        # Thin 32/64-bit Mach-O in either byte order, or a universal binary. Rejects shell
        # shims (such as pyenv's) that codesign would otherwise sign as a plain file.
        with path.open("rb") as handle:
            magic = handle.read(4)
        if magic not in {
            bytes.fromhex(m)
            for m in ("feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe")
        }:
            raise SignTargetError(
                f"{raw} resolves to {path}, which is not a Mach-O binary"
            )
        # Compare directories by identity, not spelling: the system volume is
        # case-insensitive, so /USR/BIN/true is /usr/bin/true.
        if any(
            ancestor.samefile(root)
            for ancestor in path.parents
            for root in protected
            if root.exists()
        ):
            raise SignTargetError(
                f"{raw} resolves to {path}, an Apple system binary; refusing to sign it"
            )
        return cls(path)


def find_uv_python(runner: Runner, version: str) -> Path:
    """The uv-managed interpreter for ``version``, ignoring projects, virtual
    environments and non-uv installs such as Homebrew; fails when uv has none."""
    argv = ["uv", "python", "find", "--managed-python", "--no-project", "--system"]
    return Path(run_checked(runner, [*argv, version]).stdout.strip())


@dataclass(frozen=True)
class CodeSignature:
    """The parts of a binary's existing signature that decide whether to re-sign it."""

    # The leaf certificate's name; None for an ad-hoc signature.
    authority: str | None
    hardened_runtime: bool
    entitlements: dict[str, object]
    # Whether `codesign --verify --strict` accepts it; the display commands still
    # report a signature whose signed pages were modified afterwards.
    valid: bool

    def matches(self, setup: Setup) -> bool:
        return (
            self.valid
            and self.authority == setup.identity
            and self.hardened_runtime
            and self.entitlements == dict.fromkeys(setup.entitlements, True)
        )


@dataclass(frozen=True)
class HostState:
    developer_mode: bool
    in_developer_group: bool
    identity_installed: bool
    # None for an unsigned binary.
    targets: dict[SignTarget, CodeSignature | None]


@dataclass(frozen=True)
class EnableDeveloperMode:
    def describe(self) -> str:
        return "enable developer mode (sudo DevToolsSecurity -enable)"


@dataclass(frozen=True)
class AddToDeveloperGroup:
    user: str
    group: str

    def describe(self) -> str:
        return f"add {self.user} to {self.group} (sudo dseditgroup)"


@dataclass(frozen=True)
class InstallIdentity:
    def describe(self) -> str:
        return "create a self-signed code-signing certificate and install it in the System keychain (sudo security)"


@dataclass(frozen=True)
class Sign:
    target: SignTarget

    def describe(self) -> str:
        return f"sign {self.target.path}"


Action = EnableDeveloperMode | AddToDeveloperGroup | InstallIdentity | Sign


def read_signature(runner: Runner, target: SignTarget) -> CodeSignature | None:
    """Read the target's signature with read-only ``codesign -d`` calls; None when it is unsigned."""
    details = runner(["codesign", "-dvv", str(target.path)])
    if details.returncode != 0:
        return None
    # codesign -d writes its report to stderr and the entitlements plist to stdout.
    authority = re.search(r"^Authority=(.*)$", details.stderr, re.MULTILINE)
    flags = re.search(r"flags=\S*\(([^)]*)\)", details.stderr)
    entitlements = runner(
        ["codesign", "-d", "--entitlements", "-", "--xml", str(target.path)]
    )
    try:
        granted = (
            plistlib.loads(entitlements.stdout.encode())
            if entitlements.stdout.strip()
            else {}
        )
    except plistlib.InvalidFileException:
        granted = {}
    verify = runner(["codesign", "--verify", "--strict", str(target.path)])
    return CodeSignature(
        authority=authority.group(1) if authority else None,
        hardened_runtime=flags is not None and "runtime" in flags.group(1).split(","),
        entitlements=granted,
        valid=verify.returncode == 0,
    )


def read_host_state(
    runner: Runner, setup: Setup, user: str, targets: Sequence[SignTarget]
) -> HostState:
    """Read everything ``plan`` needs, running only commands that change nothing.

    Raises ``CommandFailed`` when a probe fails or answers in an unknown way, so a
    probe failure never reads as "missing" and triggers a privileged step.
    """
    argv = ["DevToolsSecurity", "-status"]
    devtools = run_checked(runner, argv)
    if (
        "currently enabled" not in devtools.stdout
        and "currently disabled" not in devtools.stdout
    ):
        raise CommandFailed(argv, devtools)
    # checkmember prints "yes ..." and exits 0 for a member, "no ..." and exits 67 otherwise.
    argv = ["dseditgroup", "-o", "checkmember", "-m", user, setup.developer_group]
    membership = runner(argv)
    if not membership.stdout.startswith(("yes", "no")):
        raise CommandFailed(argv, membership)
    # -v lists only trusted identities that have their private key.
    identities = run_checked(
        runner,
        ["security", "find-identity", "-v", "-p", "codesigning", str(setup.keychain)],
    )
    return HostState(
        developer_mode="currently enabled" in devtools.stdout,
        in_developer_group=membership.stdout.startswith("yes"),
        identity_installed=f'"{setup.identity}"' in identities.stdout,
        targets={target: read_signature(runner, target) for target in targets},
    )


def plan(state: HostState, setup: Setup, user: str) -> list[Action]:
    actions: list[Action] = []
    if not state.developer_mode:
        actions.append(EnableDeveloperMode())
    if not state.in_developer_group:
        actions.append(AddToDeveloperGroup(user, setup.developer_group))
    if not state.identity_installed:
        actions.append(InstallIdentity())
    actions.extend(
        Sign(target)
        for target, signature in state.targets.items()
        if signature is None or not signature.matches(setup)
    )
    return actions


def write_cert_config(path: Path, identity: str) -> None:
    """Write the openssl template for a self-signed certificate usable only for code signing."""
    path.write_text(
        "[ req ]\n"
        "default_bits = 2048\n"
        "encrypt_key = no\n"
        "default_md = sha256\n"
        "prompt = no\n"
        "distinguished_name = codesign_dn\n"
        "[ codesign_dn ]\n"
        f'commonName = "{identity}"\n'
        "[ codesign_reqext ]\n"
        "keyUsage = critical,digitalSignature\n"
        "extendedKeyUsage = critical,codeSigning\n",
        encoding="utf-8",
    )


def generate_certificate(
    runner: Runner, setup: Setup, workdir: Path
) -> tuple[Path, Path]:
    """Write a self-signed certificate and its unencrypted key into ``workdir``; return (cert, key)."""
    config, cert, key = (
        workdir / "codesign.cnf",
        workdir / "cert.pem",
        workdir / "key.pem",
    )
    write_cert_config(config, setup.identity)
    run_checked(
        runner,
        [
            str(setup.openssl),
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-x509",
            "-days",
            "3650",
            "-nodes",
            "-config",
            str(config),
            "-extensions",
            "codesign_reqext",
            "-batch",
            "-out",
            str(cert),
            "-keyout",
            str(key),
        ],
    )
    return cert, key


def install_identity(runner: Runner, setup: Setup) -> None:
    """Generate the certificate and key, import the key, then trust the certificate.

    The key goes in first so a failure leaves at most an untrusted key behind, never a
    trusted certificate without its key. The key exists on disk only inside a private
    temporary directory, removed whether or not the install succeeds.
    """
    with tempfile.TemporaryDirectory(prefix="macos-codesign.") as workdir:
        cert, key = generate_certificate(runner, setup, Path(workdir))
        keychain = str(setup.keychain)
        # -T: only codesign may use the key without a keychain prompt.
        run_checked(
            runner,
            [
                "sudo",
                "security",
                "import",
                str(key),
                "-k",
                keychain,
                "-T",
                "/usr/bin/codesign",
            ],
        )
        run_checked(
            runner,
            [
                "sudo",
                "security",
                "add-trusted-cert",
                "-d",
                "-r",
                "trustRoot",
                "-p",
                "codeSign",
                "-k",
                keychain,
                str(cert),
            ],
        )


def sign(runner: Runner, setup: Setup, target: SignTarget) -> None:
    """Sign ``target`` in place as the current user, so the file keeps its owner."""
    with tempfile.TemporaryDirectory(prefix="macos-codesign.") as workdir:
        entitlements = Path(workdir) / "entitlements.plist"
        entitlements.write_bytes(setup.entitlements_plist())
        # --timestamp=none: a self-signed identity has no timestamp server to ask.
        run_checked(
            runner,
            [
                "codesign",
                "--force",
                "--options",
                "runtime",
                "--timestamp=none",
                "--entitlements",
                str(entitlements),
                "--keychain",
                str(setup.keychain),
                "--sign",
                setup.identity,
                str(target.path),
            ],
        )


def apply(actions: Sequence[Action], runner: Runner, setup: Setup) -> None:
    """Run ``actions`` in order, stopping with ``CommandFailed`` at the first failing command."""
    for action in actions:
        print(f"-> {action.describe()}")
        match action:
            case EnableDeveloperMode():
                run_checked(runner, ["sudo", "DevToolsSecurity", "-enable"])
            case AddToDeveloperGroup(user, group):
                run_checked(
                    runner,
                    [
                        "sudo",
                        "dseditgroup",
                        "-o",
                        "edit",
                        "-a",
                        user,
                        "-t",
                        "user",
                        group,
                    ],
                )
            case InstallIdentity():
                install_identity(runner, setup)
            case Sign(target):
                sign(runner, setup, target)


def report(state: HostState, setup: Setup) -> None:
    def mark(ok: bool) -> str:
        return "ok" if ok else "missing"

    print(f"developer mode: {mark(state.developer_mode)}")
    print(f"{setup.developer_group} membership: {mark(state.in_developer_group)}")
    print(
        f"code-signing identity {setup.identity!r} in {setup.keychain}: {mark(state.identity_installed)}"
    )
    for target, signature in state.targets.items():
        if signature is None:
            status = "unsigned"
        elif signature.matches(setup):
            status = "ok"
        else:
            status = "signed differently, will re-sign"
        print(f"{target.path}: {status}")


def main(
    argv: Sequence[str], runner: Runner, platform: str, user: str, applications: Path
) -> int:
    """Run the CLI; ``applications`` is the directory searched for ``Xcode*.app`` bundles to protect."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "binaries", nargs="*", type=Path, metavar="BINARY", help="binary to sign"
    )
    parser.add_argument(
        "--uv-python",
        action="append",
        default=[],
        metavar="VERSION",
        help="also sign uv's managed Python VERSION (repeatable)",
    )
    parser.add_argument(
        "--identity", default="local-codesign", help="code-signing certificate name"
    )
    parser.add_argument(
        "--check", action="store_true", help="report what is missing and change nothing"
    )
    args = parser.parse_args(argv)

    if platform != "darwin":
        print(
            f"ERROR: this sets up macOS code signing; this platform is {platform}",
            file=sys.stderr,
        )
        return 2

    system_roots = (
        "/usr/bin",
        "/bin",
        "/sbin",
        "/usr/sbin",
        "/usr/libexec",
        "/System",
        "/Library/Developer",
        "/Library/Apple",
    )
    setup = Setup(
        identity=args.identity,
        keychain=Path("/Library/Keychains/System.keychain"),
        developer_group="_developer",
        # The system LibreSSL, not whichever openssl is first on PATH: the tests check that its
        # certificate and key import with `security import`.
        openssl=Path("/usr/bin/openssl"),
        entitlements=(
            # Lets the signed binary call task_for_pid() on other processes.
            "com.apple.security.cs.debugger",
            # Lets other debuggers read this binary's processes despite the hardened runtime.
            "com.apple.security.get-task-allow",
            # Lets unsigned libraries load, such as libpython and extension modules.
            "com.apple.security.cs.disable-library-validation",
            # Lets RW pages become executable: ctypes closures, and CPython's JIT, which uses
            # mprotect without MAP_JIT, so com.apple.security.cs.allow-jit would add nothing.
            "com.apple.security.cs.allow-unsigned-executable-memory",
        ),
        protected=(
            *(Path(root) for root in system_roots),
            *sorted(applications.glob("Xcode*.app")),
        ),
    )
    try:
        raws = [*args.binaries, *(find_uv_python(runner, v) for v in args.uv_python)]
        targets = [SignTarget.parse(raw, setup.protected) for raw in raws]
        state = read_host_state(runner, setup, user, targets)
    except (SignTargetError, CommandFailed) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    report(state, setup)
    actions = plan(state, setup, user)
    if not actions:
        print("Nothing to do.")
        return 0
    if args.check:
        print("Would run:")
        for action in actions:
            print(f"  {action.describe()}")
        return 1

    try:
        apply(actions, runner, setup)
        final = read_host_state(runner, setup, user, targets)
    except CommandFailed as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    report(final, setup)
    return 0 if not plan(final, setup, user) else 1


if __name__ == "__main__":
    sys.exit(
        main(
            sys.argv[1:],
            run_command,
            sys.platform,
            getpass.getuser(),
            Path("/Applications"),
        )
    )
