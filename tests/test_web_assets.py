from desk.server import Handler, WEB_ASSETS, _web_assets


def test_web_assets_only_include_public_regular_files(tmp_path):
    (tmp_path / "index.html").write_text("home")
    (tmp_path / "app.js").write_text("app")
    (tmp_path / ".draft.js").write_text("hidden")
    (tmp_path / "notes.md").write_text("notes")
    (tmp_path / "alias.js").symlink_to(tmp_path / "app.js")
    (tmp_path / "folder.css").mkdir()
    assert set(_web_assets(tmp_path)) == {"index.html", "app.js"}


def test_home_and_client_assets_have_fixed_content_types():
    handler = Handler.__new__(Handler)
    responses = []
    handler._send = lambda *values: responses.append(values)
    handler._static("/")
    handler._static("/" + next(name for name in WEB_ASSETS if name.endswith(".js")))
    assert [reply[0] for reply in responses] == [200, 200]
    assert [reply[2] for reply in responses] == [
        "text/html; charset=utf-8", "text/javascript; charset=utf-8"
    ]
    assert all(reply[1] for reply in responses)
