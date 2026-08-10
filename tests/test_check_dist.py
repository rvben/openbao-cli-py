import check_dist


def _write_expected_wheels(dist_dir, version):
    for name in check_dist.expected_wheel_names(version):
        (dist_dir / name).write_bytes(b"")


def test_complete_wheel_set_passes(tmp_path):
    _write_expected_wheels(tmp_path, "2.6.1")

    assert check_dist.check_dist("2.6.1", str(tmp_path)) == []


def test_uv_build_dotfile_does_not_count_as_unexpected(tmp_path):
    """`uv build` writes dist/.gitignore, and `dist/*` never expands to it.

    Counting dotfiles would reject the output of every legitimate `make wheels`
    and push someone toward bypassing the gate entirely.
    """
    _write_expected_wheels(tmp_path, "2.6.1")
    (tmp_path / ".gitignore").write_text("*\n")

    assert check_dist.check_dist("2.6.1", str(tmp_path)) == []


def test_missing_wheel_is_named(tmp_path):
    _write_expected_wheels(tmp_path, "2.6.1")
    (tmp_path / "openbao_cli-2.6.1-py3-none-win_arm64.whl").unlink()

    problems = check_dist.check_dist("2.6.1", str(tmp_path))

    assert len(problems) == 1
    assert "missing:" in problems[0]
    assert "openbao_cli-2.6.1-py3-none-win_arm64.whl" in problems[0]


def test_sdist_riding_along_is_named(tmp_path):
    _write_expected_wheels(tmp_path, "2.6.1")
    (tmp_path / "openbao_cli-2.6.1.tar.gz").write_bytes(b"")

    problems = check_dist.check_dist("2.6.1", str(tmp_path))

    assert len(problems) == 1
    assert "unexpectedly present:" in problems[0]
    assert "openbao_cli-2.6.1.tar.gz" in problems[0]


def test_stale_version_wheel_is_reported_both_ways(tmp_path):
    _write_expected_wheels(tmp_path, "2.6.1")
    (tmp_path / "openbao_cli-2.6.1-py3-none-win_arm64.whl").unlink()
    (tmp_path / "openbao_cli-2.5.0-py3-none-win_arm64.whl").write_bytes(b"")

    problems = check_dist.check_dist("2.6.1", str(tmp_path))

    assert len(problems) == 2
    assert "openbao_cli-2.6.1-py3-none-win_arm64.whl" in problems[0]
    assert "openbao_cli-2.5.0-py3-none-win_arm64.whl" in problems[1]
