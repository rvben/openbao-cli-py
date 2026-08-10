from build_support import notice


def test_notice_names_the_exact_version_and_source_location():
    text = notice.render_notice("2.6.1")
    assert "2.6.1" in text
    assert "MPL-2.0" in text or "Mozilla Public License" in text
    # MPL-2.0 section 3.2 requires telling recipients how to get the source.
    assert "https://github.com/openbao/openbao/tree/v2.6.1" in text
    assert "openbao-dist-v2.6.1.tar.xz" in text
    assert "not affiliated" in text.lower()


def test_write_notice_creates_the_file(tmp_path):
    path = notice.write_notice("2.6.1", str(tmp_path))
    assert (tmp_path / "NOTICE").exists()
    assert path.endswith("NOTICE")
    assert "2.6.1" in (tmp_path / "NOTICE").read_text()
