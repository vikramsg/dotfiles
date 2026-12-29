#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic>=2.11"]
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

import sys
from argparse import ArgumentParser, Namespace
from datetime import datetime
from getpass import getuser
from pathlib import Path
from plistlib import UID, InvalidFileException, dumps, loads
from re import MULTILINE, search
from subprocess import run
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import TextIO


type Runner = Callable[[Sequence[str]], CommandResult]
type PlistValue = dict[str, PlistValue] | list[PlistValue] | str | bytes | bool | int | float | datetime | UID | None


class Arguments(Namespace):
    """The options and targets parsed by argparse."""

    binaries: list[Path]
    uv_python: list[str]
    identity: str
    check: bool


class CommandResult(BaseModel, frozen=True):
    """A command's exit status and captured output."""

    returncode: int
    stdout: str
    stderr: str


class CommandFailedError(RuntimeError):
    """A command failed or a probe did not report a recognized result."""

    def __init__(self, argv: Sequence[str], result: CommandResult) -> None:
        """Show the failed command, its exit status and its diagnostic output."""
        detail = (result.stderr or result.stdout).strip()
        super().__init__(f"{' '.join(argv)} exited {result.returncode}: {detail}")


class Setup(BaseModel, frozen=True):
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
        """Serialize the signature's enabled entitlements for codesign."""
        return dumps(dict.fromkeys(self.entitlements, True))


class SignTargetError(ValueError):
    """A target is missing, is not Mach-O, or is protected."""


class SignTarget(BaseModel, frozen=True):
    """A binary to sign: a resolved, existing Mach-O file outside every protected directory."""

    path: Path

    @classmethod
    def parse(cls, raw: Path, protected: Sequence[Path]) -> SignTarget:
        """Resolve symlinks before checking the file format and protected directories."""
        path = raw.expanduser().resolve()
        if not path.is_file():
            raise SignTargetError(f"{raw} resolves to {path}, which is not a file")
        # Thin 32/64-bit Mach-O in either byte order, or a universal binary. Rejects shell
        # shims (such as pyenv's) that codesign would otherwise sign as a plain file.
        with path.open("rb") as handle:
            magic = handle.read(4)
        if magic not in {bytes.fromhex(m) for m in ("feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe")}:
            raise SignTargetError(f"{raw} resolves to {path}, which is not a Mach-O binary")
        # Compare directories by identity, not spelling: the system volume is
        # case-insensitive, so /USR/BIN/true is /usr/bin/true.
        if any(ancestor.samefile(root) for ancestor in path.parents for root in protected if root.exists()):
            raise SignTargetError(f"{raw} resolves to {path}, an Apple system binary; refusing to sign it")
        return cls(path=path)


class CodeSignature(BaseModel, frozen=True, strict=True, arbitrary_types_allowed=True):
    """The parts of a binary's existing signature that decide whether to re-sign it."""

    # The leaf certificate's name; None for an ad-hoc signature.
    authority: str | None
    hardened_runtime: bool
    entitlements: PlistValue
    # Whether `codesign --verify --strict` accepts it; the display commands still
    # report a signature whose signed pages were modified afterwards.
    valid: bool

    def matches(self, setup: Setup) -> bool:
        """Check whether the signature is valid and has exactly the requested configuration."""
        return (
            self.valid
            and self.authority == setup.identity
            and self.hardened_runtime
            and self.entitlements == dict.fromkeys(setup.entitlements, True)
        )


class HostState(BaseModel, frozen=True):
    """The host prerequisites and signatures observed before or after setup."""

    developer_mode: bool
    in_developer_group: bool
    identity_installed: bool
    # None for an unsigned binary.
    targets: dict[SignTarget, CodeSignature | None]


class EnableDeveloperMode(BaseModel, frozen=True):
    """The action needed when DevToolsSecurity reports developer mode is off."""

    def describe(self) -> str:
        """Name the privileged operation."""
        return "enable developer mode (sudo DevToolsSecurity -enable)"


class AddToDeveloperGroup(BaseModel, frozen=True):
    """The user and group for a missing developer group membership."""

    user: str
    group: str

    def describe(self) -> str:
        """Name the account and the group it is joining."""
        return f"add {self.user} to {self.group} (sudo dseditgroup)"


class InstallIdentity(BaseModel, frozen=True):
    """The action needed when the System keychain has no matching signing identity."""

    def describe(self) -> str:
        """Name the privileged keychain operation."""
        return "create a self-signed code-signing certificate and install it in the System keychain (sudo security)"


class Sign(BaseModel, frozen=True):
    """The action for a target with a missing or different signature."""

    target: SignTarget

    def describe(self) -> str:
        """Name the resolved file that will change."""
        return f"sign {self.target.path}"


type Action = EnableDeveloperMode | AddToDeveloperGroup | InstallIdentity | Sign


class CertificateFiles(BaseModel, frozen=True):
    """The generated certificate and its private key on disk."""

    certificate: Path
    key: Path


def _mark(*, ok: bool) -> str:
    return "ok" if ok else "missing"


def run_command(argv: Sequence[str]) -> CommandResult:
    """Run ``argv`` and capture its output; ``sudo`` still prompts on the terminal."""
    completed = run(list(argv), capture_output=True, text=True, check=False)
    return CommandResult(returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


def run_checked(runner: Runner, argv: Sequence[str]) -> CommandResult:
    """Run a command and raise ``CommandFailedError`` on a nonzero exit."""
    result = runner(argv)
    if result.returncode != 0:
        raise CommandFailedError(argv, result)
    return result


def find_uv_python(runner: Runner, version: str) -> Path:
    """Find the uv-managed interpreter for ``version``.

    Ignore projects, virtual environments and non-uv installs such as Homebrew. Fail when uv has no matching install.
    """
    argv = ["uv", "python", "find", "--managed-python", "--no-project", "--system"]
    return Path(run_checked(runner, [*argv, version]).stdout.strip())


def read_signature(runner: Runner, target: SignTarget) -> CodeSignature | None:
    """Read the target's signature with read-only ``codesign -d`` calls; None when it is unsigned."""
    details = runner(["codesign", "-dvv", str(target.path)])
    if details.returncode != 0:
        return None
    # codesign -d writes its report to stderr and the entitlements plist to stdout.
    authority = search(r"^Authority=(.*)$", details.stderr, MULTILINE)
    flags = search(r"flags=\S*\(([^)]*)\)", details.stderr)
    entitlements = runner(["codesign", "-d", "--entitlements", "-", "--xml", str(target.path)])
    try:
        granted = loads(entitlements.stdout.encode()) if entitlements.stdout.strip() else {}
    except InvalidFileException:
        granted = {}
    verify = runner(["codesign", "--verify", "--strict", str(target.path)])
    return CodeSignature(
        authority=authority.group(1) if authority else None,
        hardened_runtime=flags is not None and "runtime" in flags.group(1).split(","),
        entitlements=granted,
        valid=verify.returncode == 0,
    )


def read_host_state(runner: Runner, setup: Setup, user: str, targets: Sequence[SignTarget]) -> HostState:
    """Read everything ``plan`` needs, running only commands that change nothing.

    Raises ``CommandFailedError`` when a probe fails or answers in an unknown way, so a
    probe failure never reads as "missing" and triggers a privileged step.
    """
    argv = ["DevToolsSecurity", "-status"]
    devtools = run_checked(runner, argv)
    if "currently enabled" not in devtools.stdout and "currently disabled" not in devtools.stdout:
        raise CommandFailedError(argv, devtools)
    # checkmember prints "yes ..." and exits 0 for a member, "no ..." and exits 67 otherwise.
    argv = ["dseditgroup", "-o", "checkmember", "-m", user, setup.developer_group]
    membership = runner(argv)
    if not membership.stdout.startswith(("yes", "no")):
        raise CommandFailedError(argv, membership)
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
    """Order missing prerequisites before signing any targets."""
    actions: list[Action] = []
    if not state.developer_mode:
        actions.append(EnableDeveloperMode())
    if not state.in_developer_group:
        actions.append(AddToDeveloperGroup(user=user, group=setup.developer_group))
    if not state.identity_installed:
        actions.append(InstallIdentity())
    actions.extend(
        Sign(target=target)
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


def generate_certificate(runner: Runner, setup: Setup, workdir: Path) -> CertificateFiles:
    """Write a self-signed certificate and its unencrypted key into ``workdir``."""
    config = workdir / "codesign.cnf"
    files = CertificateFiles(certificate=workdir / "cert.pem", key=workdir / "key.pem")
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
            str(files.certificate),
            "-keyout",
            str(files.key),
        ],
    )
    return files


def install_identity(runner: Runner, setup: Setup) -> None:
    """Generate the certificate and key, import the key, then trust the certificate.

    The key goes in first so a failure leaves at most an untrusted key behind, never a
    trusted certificate without its key. The key exists on disk only inside a private
    temporary directory, removed whether or not the install succeeds.
    """
    with TemporaryDirectory(prefix="macos-codesign.") as workdir:
        files = generate_certificate(runner, setup, Path(workdir))
        keychain = str(setup.keychain)
        # -T: only codesign may use the key without a keychain prompt.
        run_checked(
            runner,
            [
                "sudo",
                "security",
                "import",
                str(files.key),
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
                str(files.certificate),
            ],
        )


def sign(runner: Runner, setup: Setup, target: SignTarget) -> None:
    """Sign ``target`` in place as the current user, so the file keeps its owner."""
    with TemporaryDirectory(prefix="macos-codesign.") as workdir:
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


def apply(actions: Sequence[Action], runner: Runner, setup: Setup, output: TextIO) -> None:
    """Report and run ``actions`` in order, raising ``CommandFailedError`` on the first failure."""
    for action in actions:
        output.write(f"-> {action.describe()}\n")
        match action:
            case EnableDeveloperMode():
                run_checked(runner, ["sudo", "DevToolsSecurity", "-enable"])
            case AddToDeveloperGroup(user=user, group=group):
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
            case Sign(target=target):
                sign(runner, setup, target)


def report(state: HostState, setup: Setup, output: TextIO) -> None:
    """Show which prerequisites and signatures are still missing."""
    output.write(f"developer mode: {_mark(ok=state.developer_mode)}\n")
    output.write(f"{setup.developer_group} membership: {_mark(ok=state.in_developer_group)}\n")
    output.write(
        f"code-signing identity {setup.identity!r} in {setup.keychain}: {_mark(ok=state.identity_installed)}\n",
    )
    for target, signature in state.targets.items():
        if signature is None:
            status = "unsigned"
        elif signature.matches(setup):
            status = "ok"
        else:
            status = "signed differently, will re-sign"
        output.write(f"{target.path}: {status}\n")


def main(argv: Sequence[str], runner: Runner, platform: str, user: str, applications: Path) -> int:
    """Run the CLI; ``applications`` is the directory searched for ``Xcode*.app`` bundles to protect."""
    parser = ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("binaries", nargs="*", type=Path, metavar="BINARY", help="binary to sign")
    parser.add_argument(
        "--uv-python",
        action="append",
        default=[],
        metavar="VERSION",
        help="also sign uv's managed Python VERSION (repeatable)",
    )
    parser.add_argument("--identity", default="local-codesign", help="code-signing certificate name")
    parser.add_argument("--check", action="store_true", help="report what is missing and change nothing")
    args = parser.parse_args(argv, namespace=Arguments())
    output = sys.stdout

    if platform != "darwin":
        sys.stderr.write(f"ERROR: this sets up macOS code signing; this platform is {platform}\n")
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
    except (SignTargetError, CommandFailedError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    report(state, setup, output)
    actions = plan(state, setup, user)
    if not actions:
        output.write("Nothing to do.\n")
        return 0
    if args.check:
        output.write("Would run:\n")
        for action in actions:
            output.write(f"  {action.describe()}\n")
        return 1

    try:
        apply(actions, runner, setup, output)
        final = read_host_state(runner, setup, user, targets)
    except CommandFailedError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    report(final, setup, output)
    return 0 if not plan(final, setup, user) else 1


if __name__ == "__main__":
    raise SystemExit(
        main(
            sys.argv[1:],
            run_command,
            sys.platform,
            getuser(),
            Path("/Applications"),
        )
    )
