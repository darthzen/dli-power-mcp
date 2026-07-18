from __future__ import annotations

import pytest
from conftest import make_settings

from dli_power_mcp import ssh_log
from dli_power_mcp.ssh_log import LogUnavailable, build_ssh_argv


def test_build_ssh_argv_uses_legacy_rsa_and_batchmode():
    settings = make_settings(
        ssh_enabled=True, ssh_host="192.168.7.146", ssh_user="admin",
        ssh_port=2222, ssh_key="/keys/id_rsa", ssh_log_cmd="logread",
    )
    argv = build_ssh_argv(settings)
    joined = " ".join(argv)
    assert argv[0] == "ssh"
    assert "BatchMode=yes" in joined
    assert "HostKeyAlgorithms=+ssh-rsa" in joined
    assert "PubkeyAcceptedAlgorithms=+ssh-rsa" in joined
    assert "-p" in argv and "2222" in argv
    assert "-i" in argv and "/keys/id_rsa" in argv
    assert argv[-2] == "admin@192.168.7.146"
    assert argv[-1] == "logread"


def test_build_ssh_argv_omits_key_when_unset():
    settings = make_settings(ssh_enabled=True, ssh_key="")
    assert "-i" not in build_ssh_argv(settings)


@pytest.mark.asyncio
async def test_fetch_log_raises_actionable_error_when_disabled():
    settings = make_settings(ssh_enabled=False)
    with pytest.raises(LogUnavailable) as exc:
        await ssh_log.fetch_log(settings)
    assert "DLI_SSH_ENABLED=true" in str(exc.value)


@pytest.mark.asyncio
async def test_fetch_log_success_via_mocked_subprocess(monkeypatch):
    class FakeProc:
        returncode = 0

        async def communicate(self):
            return (b"line1\nProtocol error: timeout on command C\n", b"")

    async def fake_exec(*argv, **kwargs):
        return FakeProc()

    monkeypatch.setattr(ssh_log.shutil, "which", lambda _: "/usr/bin/ssh")
    monkeypatch.setattr(ssh_log.asyncio, "create_subprocess_exec", fake_exec)

    settings = make_settings(ssh_enabled=True)
    source, text = await ssh_log.fetch_log(settings)
    assert source.startswith("ssh:admin@")
    assert "Protocol error" in text


@pytest.mark.asyncio
async def test_fetch_log_nonzero_exit_raises(monkeypatch):
    class FakeProc:
        returncode = 255

        async def communicate(self):
            return (b"", b"Permission denied (publickey)")

    async def fake_exec(*argv, **kwargs):
        return FakeProc()

    monkeypatch.setattr(ssh_log.shutil, "which", lambda _: "/usr/bin/ssh")
    monkeypatch.setattr(ssh_log.asyncio, "create_subprocess_exec", fake_exec)

    settings = make_settings(ssh_enabled=True)
    with pytest.raises(LogUnavailable) as exc:
        await ssh_log.fetch_log(settings)
    assert "Permission denied" in str(exc.value)
