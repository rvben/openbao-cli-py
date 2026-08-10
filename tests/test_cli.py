# ruff: noqa: SIM117
# The nested `with mock.patch.object(...)` blocks below are written one context
# manager per line, matching each mocked attribute to the line that patches it.
import os
import sys
from unittest import mock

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
    with mock.patch.object(cli, "is_installed", return_value=True):
        with mock.patch.object(cli.constants, "SYSTEM", "linux"):
            with mock.patch.object(cli, "get_binary_path", return_value="/x/bao"):
                with mock.patch.object(sys, "argv", ["bao", "status", "-format=json"]):
                    with mock.patch.object(os, "execv") as execv:
                        cli.main()
    execv.assert_called_once_with("/x/bao", ["/x/bao", "status", "-format=json"])


def test_main_reports_exec_failure_instead_of_crashing(capsys):
    with mock.patch.object(cli, "is_installed", return_value=True):
        with mock.patch.object(cli.constants, "SYSTEM", "linux"):
            with mock.patch.object(cli, "get_binary_path", return_value="/x/bao"):
                with mock.patch.object(sys, "argv", ["bao"]):
                    with mock.patch.object(
                        os, "execv", side_effect=OSError(13, "Permission denied")
                    ):
                        assert cli.main() == 1
    assert "Permission denied" in capsys.readouterr().err


def test_main_proxies_and_propagates_exit_code_on_windows():
    completed = mock.Mock(returncode=2)
    with mock.patch.object(cli, "is_installed", return_value=True):
        with mock.patch.object(cli.constants, "SYSTEM", "windows"):
            with mock.patch.object(cli, "get_binary_path", return_value="C:\\bao.exe"):
                with mock.patch.object(sys, "argv", ["bao", "status"]):
                    with mock.patch.object(
                        cli.subprocess, "run", return_value=completed
                    ) as run:
                        assert cli.main() == 2
    run.assert_called_once_with(["C:\\bao.exe", "status"])
