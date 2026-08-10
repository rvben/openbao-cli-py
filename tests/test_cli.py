import os
import stat
import sys
from unittest import mock

import pytest

import openbao_cli
from openbao_cli import cli


def test_binary_path_lives_in_bin_dir():
    assert openbao_cli.get_binary_path().startswith(openbao_cli.BIN_DIR)


def test_is_installed_false_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(openbao_cli, "BIN_DIR", str(tmp_path))
    assert openbao_cli.is_installed() is False


def test_is_installed_true_when_present(tmp_path, monkeypatch):
    monkeypatch.setattr(openbao_cli, "BIN_DIR", str(tmp_path))
    (tmp_path / openbao_cli.constants.get_binary_name()).write_bytes(b"#!/bin/sh\n")
    assert openbao_cli.is_installed() is True


def test_main_errors_clearly_when_binary_missing(capsys):
    with mock.patch.object(cli, "is_installed", return_value=False):
        assert cli.main() == 1
    err = capsys.readouterr().err
    assert "not bundled" in err
    assert "Supported platforms" in err


def test_main_execs_the_binary_on_posix():
    """The wrapper must replace itself with bao, not proxy it.

    Proxying would buffer `bao server` output, break the prompts in
    `bao login` and `bao operator unseal`, and swallow signals.
    """
    with (
        mock.patch.object(cli, "is_installed", return_value=True),
        mock.patch.object(cli.constants, "SYSTEM", "linux"),
        mock.patch.object(cli, "get_binary_path", return_value="/x/bao"),
        mock.patch.object(sys, "argv", ["bao", "status", "-format=json"]),
        mock.patch.object(os, "execv") as execv,
    ):
        cli.main()
    execv.assert_called_once_with("/x/bao", ["/x/bao", "status", "-format=json"])


def test_main_reports_exec_failure_instead_of_crashing(capsys):
    with (
        mock.patch.object(cli, "is_installed", return_value=True),
        mock.patch.object(cli.constants, "SYSTEM", "linux"),
        mock.patch.object(cli, "get_binary_path", return_value="/x/bao"),
        mock.patch.object(sys, "argv", ["bao"]),
        mock.patch.object(os, "execv", side_effect=OSError(13, "Permission denied")),
    ):
        assert cli.main() == 1
    assert "Permission denied" in capsys.readouterr().err


def test_main_proxies_and_propagates_exit_code_on_windows():
    completed = mock.Mock(returncode=2)
    with (
        mock.patch.object(cli, "is_installed", return_value=True),
        mock.patch.object(cli.constants, "SYSTEM", "windows"),
        mock.patch.object(cli, "get_binary_path", return_value="C:\\bao.exe"),
        mock.patch.object(sys, "argv", ["bao", "status"]),
        mock.patch.object(cli.subprocess, "run", return_value=completed) as run,
    ):
        assert cli.main() == 2
    run.assert_called_once_with(["C:\\bao.exe", "status"], check=False)


@pytest.mark.skipif(sys.platform == "win32", reason="exercises the POSIX exec path")
def test_main_restores_exec_bit_before_execv(tmp_path):
    binary = tmp_path / "bao"
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o644)

    with (
        mock.patch.object(cli, "is_installed", return_value=True),
        mock.patch.object(cli.constants, "SYSTEM", "linux"),
        mock.patch.object(cli, "get_binary_path", return_value=str(binary)),
        mock.patch.object(sys, "argv", ["bao"]),
        mock.patch.object(os, "execv") as execv,
    ):
        cli.main()

    assert binary.stat().st_mode & stat.S_IXUSR
    execv.assert_called_once()


@pytest.mark.skipif(sys.platform == "win32", reason="exercises the POSIX exec path")
def test_main_execs_even_when_chmod_repair_fails(tmp_path):
    binary = tmp_path / "bao"
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o644)

    with (
        mock.patch.object(cli, "is_installed", return_value=True),
        mock.patch.object(cli.constants, "SYSTEM", "linux"),
        mock.patch.object(cli, "get_binary_path", return_value=str(binary)),
        mock.patch.object(sys, "argv", ["bao"]),
        mock.patch.object(
            os, "chmod", side_effect=PermissionError(13, "Permission denied")
        ),
        mock.patch.object(os, "execv") as execv,
    ):
        cli.main()

    execv.assert_called_once()
