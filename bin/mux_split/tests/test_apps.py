from pathlib import Path

import pytest

from mux_split import apps


def reported(*argv):
    return apps.ReportedCommand(argv=argv, cwd=Path("/reported"))


def process(*names, script=None):
    return apps.Process(
        pid=1, program=names[0], names=frozenset(names), script=script, cwd=Path("/fg")
    )


@pytest.mark.parametrize(
    ("argv", "new"),
    [
        (("opencode", "--session", "ses_a"), ("opencode",)),
        (("opencode", "--auto", "-s", "ses_a"), ("opencode", "--auto")),
        (("opencode", "--standalone", "--session=ses_a"), ("opencode", "--standalone")),
        (
            ("opencode", "--server", "http://host:1234", "--session", "ses_a"),
            ("opencode", "--server", "http://host:1234/"),
        ),
        (("opencode", "--no-auto", "--standalone=false", "-s", "ses_a"), ("opencode",)),
        (("opencode-native", "--session", "ses_a"), ("opencode-native",)),
        # A session ID only starts with `ses`: `--session` creates one by any such name.
        (("opencode-native", "--session", "ses b"), ("opencode-native",)),
        (
            ("opencode-native", "--session", "ses_a", "--standalone"),
            ("opencode-native", "--standalone"),
        ),
    ],
)
def test_a_new_opencode_keeps_the_reported_flags_but_not_the_session(argv, new):
    state = process(argv[0]).state(reported(*argv))
    assert isinstance(state, apps.ActiveSession)
    assert state.new() == apps.Launch(cwd=Path("/reported"), argv=new)


@pytest.mark.parametrize(
    ("program", "flags", "server"),
    [
        ("opencode", ("--auto",), None),
        ("opencode", ("--auto",), "http://host:1234/"),
        # opencode-native reports neither --auto nor a --server.
        ("opencode-native", (), None),
    ],
)
def test_an_opencode_fork_opens_with_the_reported_flags_on_this_machine(
    program, flags, server
):
    connection = ("--server", server) if server else ()
    argv = (program, *flags, *connection, "--session", "ses_a")
    source = process(program).state(reported(*argv)).forkable()
    fork = apps.Fork.model_validate(
        {"id": "ses_fork", "location": {"directory": "/fork"}}
    )

    assert source.session_id == "ses_a"
    assert (str(source.server) if source.server else None) == server
    # A remote server's fork directory may be on that server's machine.
    assert source.launch(fork) == apps.Launch(
        cwd=Path("/reported") if server else Path("/fork"),
        argv=(program, *flags, *connection, "--session", "ses_fork"),
    )


@pytest.mark.parametrize("program", ["opencode", "opencode-native"])
def test_a_standalone_opencode_cannot_be_forked(program):
    state = process(program).state(
        reported(program, "--standalone", "--session", "ses_a")
    )
    with pytest.raises(apps.ForkRefused, match="standalone"):
        state.forkable()


@pytest.mark.parametrize(
    ("argv", "new"),
    [
        (("opencode-native",), ("opencode-native",)),
        (("opencode-native", "--standalone"), ("opencode-native", "--standalone")),
        (("opencode", "--auto"), ("opencode", "--auto")),
    ],
)
def test_a_session_less_opencode_report_opens_the_app_with_its_flags_and_cannot_fork(
    argv, new
):
    state = process(argv[0]).state(reported(*argv))

    # The reported directory, not the foreground's.
    assert state.new() == apps.Launch(cwd=Path("/reported"), argv=new)
    with pytest.raises(apps.ForkRefused, match="no active session"):
        state.forkable()


def test_a_new_agy_keeps_every_persistent_flag_as_spelled_but_not_the_conversation():
    flags = (
        "-model", "m", "--effort=high", "--mode", "plan", "-agent=a", "--add-dir", "/x",
        "--project", "p", "-sandbox", "--dangerously-skip-permissions", "--remote-agent",
        "-remote-control",
    )  # fmt: skip
    session = apps.AgySession.from_report(
        reported("agy", *flags[:5], "--conversation", "c1", *flags[5:])
    )

    assert session.conversation_id == "c1"
    assert session.new() == apps.Launch(cwd=Path("/reported"), argv=("agy", *flags))
    with pytest.raises(apps.ForkRefused, match="agy does not support forking"):
        session.forkable()


@pytest.mark.parametrize(
    "argv",
    [
        ("opencode", "-s"),
        ("opencode", "--session", "--auto"),
        ("opencode", "-s", "../ses_wrong"),
        ("opencode", "-s", "ses_a", "--session", "ses_b"),
        ("opencode", "-s", "ses_a", "--server"),
        ("opencode", "-s", "ses_a", "--server", "file:///not-a-server"),
        ("opencode", "-s", "ses_a", "--standalone", "--server", "http://one"),
        ("opencode", "-s", "ses_a", "--prompt", "hello"),
        ("opencode-native", "--prompt", "hello"),
        ("opencode-native", "-s"),
        ("opencode-native", "-s", "ses_a", "--session", "ses_b"),
        ("opencode-native", "--server", "http://one", "--server", "http://two"),
        ("opencode-native", "--standalone", "--server", "http://one"),
        ("agy",),
        ("agy", "--model", "m"),
        ("agy", "--conversation"),
        ("agy", "--conversation="),
        ("agy", "--conversation", "c1", "--conversation", "c2"),
        ("agy", "--conversation", "c1", "--model"),
        ("agy", "--conversation", "c1", "--settings", "/tmp/s.json"),
        ("agy", "--conversation", "c1", "---model", "m"),
        ("agy", "--conversation", "c1", "hello"),
    ],
)
def test_a_malformed_app_report_is_invalid(argv):
    app = apps.App.of_report(argv)
    with pytest.raises(ValueError):
        app.reported_state(reported(*argv))


@pytest.mark.parametrize(
    ("foreground", "app"),
    [
        (process("opencode.exe", "opencode"), apps.App.OPENCODE),
        (process("bun", "opencode"), apps.App.OPENCODE),
        (process("opencode-native"), apps.App.OPENCODE_NATIVE),
        (process("antigravity", "agy"), apps.App.AGY),
        # herdr-core reports the agy wrapper, which leads agy's job.
        (
            process(
                "node", script="/me/dotfiles/bin/osc7577/plugins/agy/bin/../runtime/agy"
            ),
            apps.App.AGY,
        ),
        (process("node", script="/me/project/runtime/agy"), None),
        (process("zsh", "-zsh"), None),
        (process("nvim", "agy.md"), None),
    ],
)
def test_the_foreground_names_its_app(foreground, app):
    assert apps.App.of_process(foreground) == app


def test_a_live_report_from_a_program_without_a_driver_is_another_program():
    state = process("zed").state(reported("zed", "--project", "p"))
    assert state == apps.NoApp(program="zed", cwd=Path("/fg"))
    assert state.new() == apps.Launch(cwd=Path("/fg"))
    with pytest.raises(apps.ForkRefused, match="zed is not opencode or agy"):
        state.forkable()


def test_a_live_report_names_the_app_even_when_another_program_is_in_front():
    # OpenCode opened an editor: the editor is in the foreground, OpenCode owns the job.
    state = process("nvim").state(reported("opencode", "--session", "ses_a"))
    assert state.new() == apps.Launch(cwd=Path("/reported"), argv=("opencode",))
