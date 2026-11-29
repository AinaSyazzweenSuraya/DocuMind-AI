def test_trivial_arithmetic():
    assert 1 + 1 == 2


def test_fixtures_dir_contains_pdfs(fixtures_dir):
    assert (fixtures_dir / "sample_3_pages.pdf").is_file()
