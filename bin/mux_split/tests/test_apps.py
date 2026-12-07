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
    ],
)
def test_a_new_opencode_keeps_the_reported_flags_but_not_the_session(argv, new):
    session = apps.OpenCodeSession.from_report(reported(*argv))
    assert session.new() == apps.Launch(cwd=Path("/reported"), argv=new)


@pytest.mark.parametrize("server", [None, "http://host:1234/"])
def test_an_opencode_fork_opens_with_the_reported_flags_on_this_machine(server):
    connection = ("--server", server) if server else ()
    session = apps.OpenCodeSession.from_report(
        reported("opencode", "--auto", *connection, "--session", "ses_a")
    )
    source = session.forkable()
    fork = apps.Fork.model_validate(
        {"id": "ses_fork", "location": {"directory": "/fork"}}
    )

    assert source.session_id == "ses_a"
    assert (str(source.server) if source.server else None) == server
    # A remote server's fork directory may be on that server's machine.
    assert source.launch(fork) == apps.Launch(
        cwd=Path("/reported") if server else Path("/fork"),
        argv=("opencode", "--auto", *connection, "--session", "ses_fork"),
    )


def test_a_standalone_opencode_cannot_be_forked():
    session = apps.OpenCodeSession.from_report(
        reported("opencode", "--standalone", "--session", "ses_a")
    )
    with pytest.raises(apps.ForkRefused, match="standalone"):
        session.forkable()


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


def test_an_agy_fork_opens_with_every_persistent_flag_as_spelled():
    flags = ("-model", "m", "--add-dir=/x", "-sandbox", "--remote-control=true")
    session = apps.AgySession.from_report(
        reported("agy", *flags[:3], "--conversation", "c1", *flags[3:])
    )
    source = session.forkable()

    assert source.conversation_id == "c1"
    assert source.launch("c2") == apps.Launch(
        cwd=Path("/reported"), argv=("agy", *flags, "--conversation", "c2")
    )


@pytest.mark.parametrize(
    "flags",
    [
        ("--remote-agent",),
        ("--remote-agent=true",),
        ("-remote-agent=1",),
        ("--remote-agent=false", "--remote-agent"),
    ],
)
def test_an_agy_on_a_remote_agent_cannot_be_forked(flags):
    session = apps.AgySession.from_report(
        reported("agy", *flags, "--conversation", "c1")
    )
    with pytest.raises(apps.ForkRefused, match="remote-agent"):
        session.forkable()


@pytest.mark.parametrize(
    "flags", [("--remote-agent=false",), ("--remote-agent", "-remote-agent=F")]
)
def test_an_agy_with_its_remote_agent_turned_off_forks_with_the_flag_kept(flags):
    session = apps.AgySession.from_report(
        reported("agy", *flags, "--conversation", "c1")
    )
    assert session.forkable().launch("c2").argv == (
        "agy", *flags, "--conversation", "c2"
    )  # fmt: skip


@pytest.mark.parametrize(
    "argv",
    [
        ("opencode",),
        ("opencode", "-s"),
        ("opencode", "--session", "--auto"),
        ("opencode", "-s", "../ses_wrong"),
        ("opencode", "-s", "ses_a", "--session", "ses_b"),
        ("opencode", "-s", "ses_a", "--server"),
        ("opencode", "-s", "ses_a", "--server", "file:///not-a-server"),
        ("opencode", "-s", "ses_a", "--standalone", "--server", "http://one"),
        ("opencode", "-s", "ses_a", "--prompt", "hello"),
        ("agy",),
        ("agy", "--model", "m"),
        ("agy", "--conversation"),
        ("agy", "--conversation="),
        ("agy", "--conversation", "c1", "--conversation", "c2"),
        ("agy", "--conversation", "c1", "--model"),
        ("agy", "--conversation", "c1", "--settings", "/tmp/s.json"),
        ("agy", "--conversation", "c1", "---model", "m"),
        ("agy", "--conversation", "c1", "hello"),
        ("agy", "--conversation", "c1", "--sandbox=yes"),
    ],
)
def test_a_malformed_app_report_is_invalid(argv):
    app = apps.App.of_report(argv)
    with pytest.raises(ValueError):
        app.session(reported(*argv))


@pytest.mark.parametrize(
    ("foreground", "app"),
    [
        (process("opencode.exe", "opencode"), apps.App.OPENCODE),
        (process("bun", "opencode"), apps.App.OPENCODE),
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
