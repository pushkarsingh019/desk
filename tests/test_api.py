"""Seam 1 — the HTTP API.

These tests drive the whole server through HTTP: store, versions, watcher,
tombstones, debounce. Nothing below this seam is tested directly.
"""

import re
import struct
import zlib

import pytest
from conftest import PNG, SVG, paper, pdf


# --- 01: walking skeleton -------------------------------------------------


def test_publishing_a_figure_creates_a_sheet(desk, figures):
    fig = figures / "scatter.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 200, resp.text
    sheet = resp.json()["sheet"]
    assert sheet["source_path"] == str(fig)
    assert sheet["kind"] == "svg"
    assert sheet["version"] == 1
    assert desk.sheet_for(fig) is not None


def test_state_lists_every_published_sheet(desk, figures):
    one = figures / "one.svg"
    one.write_text(SVG.format(color="red"))
    two = figures / "two.png"
    two.write_bytes(PNG)
    desk.publish(one)
    desk.publish(two)

    kinds = {s["source_path"]: s["kind"] for s in desk.sheets()}

    assert kinds == {str(one): "svg", str(two): "png"}


def test_the_desk_page_is_served(desk):
    resp = desk.get("/")

    assert resp.status == 200
    assert "text/html" in resp.headers["Content-Type"]
    assert "desk.js" in resp.text


def test_sheet_content_is_served_with_its_own_type(desk, figures):
    fig = figures / "scatter.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["content_url"])

    assert resp.status == 200
    assert "image/svg+xml" in resp.headers["Content-Type"]
    assert resp.text == SVG.format(color="red")


def test_the_store_copies_so_deleting_the_source_leaves_the_sheet_intact(desk, figures):
    fig = figures / "scatter.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    fig.unlink()

    assert desk.sheet_for(fig) is not None
    resp = desk.get(sheet["content_url"])
    assert resp.status == 200
    assert resp.text == SVG.format(color="red")


def test_publishing_a_path_that_does_not_exist_fails_loudly(desk, figures):
    resp = desk.publish(figures / "nope.svg")

    assert resp.status == 400
    assert "nope.svg" in resp.json()["error"]


def test_sheets_survive_a_server_restart(desk, figures):
    fig = figures / "scatter.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    desk.restart()

    sheet = desk.sheet_for(fig)
    assert sheet is not None
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


def test_the_state_names_the_server_process_so_a_page_can_tell_it_was_replaced(desk):
    before = desk.state()["boot"]
    assert before and desk.state()["boot"] == before

    desk.restart()

    assert desk.state()["boot"] != before


# --- 02: sheet identity and versions --------------------------------------


def test_publishing_an_unknown_source_path_creates_a_sheet_at_version_1(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    sheet = desk.publish(fig).json()["sheet"]

    assert sheet["version"] == 1
    assert sheet["saves"] == [1]


def test_publishing_a_known_source_path_adds_a_save_to_the_same_sheet(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = desk.publish(fig).json()["sheet"]

    fig.write_text(SVG.format(color="blue"))
    second = desk.publish(fig).json()["sheet"]

    assert second["id"] == first["id"]
    assert second["save"] == 2
    assert len(desk.sheets()) == 1


def test_a_save_serves_the_new_content_and_keeps_the_old_one(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = desk.publish(fig).json()["sheet"]
    fig.write_text(SVG.format(color="blue"))
    second = desk.publish(fig).json()["sheet"]

    assert desk.get(second["content_url"]).text == SVG.format(color="blue")
    assert desk.get(f"/api/content/main/{first['id']}/1").text == SVG.format(color="red")


def test_a_save_leaves_position_and_size_untouched(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    sid = sheet["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 640, "y": -120})
    desk.post("/api/layout", {"op": "resize", "sheet_id": sid, "w": 900, "h": 700})
    before = desk.state()["layout"]["sheets"][sid]

    fig.write_text(SVG.format(color="blue"))
    desk.publish(fig)

    after = desk.state()["layout"]["sheets"][sid]
    assert (after["x"], after["y"]) == (640, -120)
    assert (after["w"], after["h"]) == (900, 700)
    assert after["inbox"] is False
    assert after == before


def test_saves_cap_at_twenty_and_the_oldest_is_evicted(desk, figures):
    fig = figures / "fit.svg"
    for i in range(21):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        sheet = desk.publish(fig).json()["sheet"]

    assert sheet["save"] == 21
    assert sheet["saves"] == list(range(2, 22))
    assert len(sheet["saves"]) == 20
    assert desk.get(f"/api/content/main/{sheet['id']}/1").status == 404
    assert desk.get(f"/api/content/main/{sheet['id']}/2").status == 200


def test_a_disallowed_extension_is_rejected_with_a_clear_error(desk, figures):
    fig = figures / "data.csv"
    fig.write_text("a,b\n1,2\n")

    resp = desk.publish(fig)

    assert resp.status == 400
    error = resp.json()["error"]
    assert ".csv" in error
    assert ".svg" in error and ".png" in error and ".md" in error
    assert desk.sheets() == []


def test_a_dotfile_is_rejected(desk, figures):
    fig = figures / ".hidden.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 400
    assert "dotfile" in resp.json()["error"]
    assert desk.sheets() == []


def test_a_tmp_path_is_rejected(desk, figures):
    fig = figures / "figure_tmp01.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 400
    assert "_tmp" in resp.json()["error"]
    assert desk.sheets() == []


def test_every_allowed_extension_is_accepted(desk, figures):
    files = {
        "a.svg": SVG.format(color="red").encode(),
        "b.png": PNG,
        "c.pdf": pdf(),
        "d.html": b"<!doctype html><p>hi</p>",
        "e.md": b"# hi\n",
    }
    for name, data in files.items():
        (figures / name).write_bytes(data)
        assert desk.publish(figures / name).status == 200, name

    assert len(desk.sheets()) == 5


def test_two_different_paths_with_the_same_name_are_two_sheets(desk, figures):
    (figures / "run1").mkdir()
    (figures / "run2").mkdir()
    one = figures / "run1" / "fit.svg"
    two = figures / "run2" / "fit.svg"
    one.write_text(SVG.format(color="red"))
    two.write_text(SVG.format(color="blue"))

    desk.publish(one)
    desk.publish(two)

    assert len(desk.sheets()) == 2


def test_a_relative_path_is_refused_rather_than_guessed_at(desk, figures):
    """Resolving it would use the *server's* working directory, so the same
    text would name different files to the caller and to the desk — and a
    sheet's identity is the absolute source path."""
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.post("/api/publish", {"source_path": "figures/fit.svg"})

    assert resp.status == 400
    assert "absolute" in resp.json()["error"]
    assert desk.sheets() == []


def test_the_same_absolute_path_written_twice_is_one_sheet(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = desk.publish(fig).json()["sheet"]

    second = desk.post("/api/publish", {"source_path": str(fig)}).json()["sheet"]

    assert second["id"] == first["id"]
    assert len(desk.sheets()) == 1


# --- 03: live updates over SSE --------------------------------------------


def test_the_event_stream_is_an_sse_stream(desk):
    with desk.events() as stream:
        assert "text/event-stream" in stream.content_type


def test_a_new_sheet_emits_a_created_event(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    with desk.events() as stream:
        desk.publish(fig)
        event = stream.await_event("sheet.created")

    assert event["sheet"]["source_path"] == str(fig)
    assert event["sheet"]["version"] == 1


def test_a_save_emits_an_event_carrying_the_new_content_url(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = desk.publish(fig).json()["sheet"]

    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        desk.publish(fig)
        event = stream.await_event("sheet.saved")

    assert event["sheet"]["id"] == first["id"]
    assert event["sheet"]["save"] == 2
    assert event["sheet"]["content_url"] != first["content_url"]
    assert desk.get(event["sheet"]["content_url"]).text == SVG.format(color="blue")


def test_a_save_event_carries_no_layout_so_nothing_can_move(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sheet["id"], "x": 300, "y": 400})

    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        desk.publish(fig)
        event = stream.await_event("sheet.saved")

    assert "layout" not in event
    after = desk.state()["layout"]["sheets"][sheet["id"]]
    assert (after["x"], after["y"]) == (300, 400)


def test_the_stream_tells_the_browser_how_soon_to_reconnect(desk):
    """EventSource reconnects on its own; the server sets the interval."""
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", desk.port, timeout=5)
    conn.request("GET", "/api/events")
    resp = conn.getresponse()
    head = b""
    while b"\n\n" not in head:
        head += resp.read(1)
    conn.close()

    assert head.startswith(b"retry:")


def test_two_open_pages_both_receive_the_event(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    with desk.events() as one, desk.events() as two:
        desk.publish(fig)
        assert one.await_event("sheet.created")["sheet"]["source_path"] == str(fig)
        assert two.await_event("sheet.created")["sheet"]["source_path"] == str(fig)


# --- 04: implicit watching ------------------------------------------------


def test_changing_a_published_file_makes_a_save_with_no_second_publish(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    fig.write_text(SVG.format(color="blue"))

    desk.await_condition(
        lambda s: any(x["id"] == sheet["id"] and x["save"] == 2 for x in s["sheets"]),
        what="a save from the watcher",
    )
    assert desk.get(f"/api/content/main/{sheet['id']}/2").text == SVG.format(color="blue")


def test_changing_a_watched_file_emits_an_sse_event(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        event = stream.await_event("sheet.saved")

    assert event["sheet"]["save"] == 2


def test_a_change_leaves_position_and_size_untouched(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 111, "y": 222})
    desk.post("/api/layout", {"op": "resize", "sheet_id": sid, "w": 555, "h": 444})
    before = desk.state()["layout"]["sheets"][sid]

    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(
        lambda s: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
        what="the save",
    )

    assert desk.state()["layout"]["sheets"][sid] == before


def test_a_burst_of_writes_debounces_into_a_single_save(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    deadline = time.time() + 1.0
    i = 0
    while time.time() < deadline:
        i += 1
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        time.sleep(0.02)

    desk.await_condition(
        lambda s: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
        what="the debounced save",
    )
    time.sleep(0.6)
    sheet = [x for x in desk.sheets() if x["id"] == sid][0]
    assert sheet["save"] == 2, f"burst of {i} writes produced {sheet['save']} saves"


def test_a_file_that_was_never_published_is_never_picked_up(desk, figures):
    import time

    published = figures / "fit.svg"
    published.write_text(SVG.format(color="red"))
    desk.publish(published)

    stranger = figures / "stranger.svg"
    stranger.write_text(SVG.format(color="green"))
    time.sleep(0.8)
    stranger.write_text(SVG.format(color="black"))
    time.sleep(0.8)

    assert [s["source_path"] for s in desk.sheets()] == [str(published)]


def test_watches_survive_a_server_restart(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    desk.restart()

    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(
        lambda s: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
        what="a save after a restart",
    )


def test_deleting_a_watched_source_file_does_not_damage_the_sheet(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    fig.unlink()
    time.sleep(0.8)

    assert desk.sheet_for(fig) is not None
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


def test_a_watched_file_rewritten_with_identical_bytes_makes_no_save(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    fig.write_text(SVG.format(color="red"))
    time.sleep(0.9)

    sheet = [x for x in desk.sheets() if x["id"] == sid][0]
    assert sheet["save"] == 1 and sheet["working"] is None


def test_a_watched_file_left_empty_while_it_is_rewritten_makes_no_save(desk, figures):
    """A PDF tool empties the file, then takes seconds to fill it: far longer
    than any debounce. The sheet keeps the picture it had until there is one."""
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    fig.write_bytes(b"")
    time.sleep(0.9)
    assert desk.sheet_for(fig)["save"] == 1
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")

    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(lambda s: desk.sheet_for(fig)["save"] > 1, what="the finished file")
    assert desk.sheet_for(fig)["save"] == 2
    assert desk.get(f"/api/content/main/{sheet['id']}/2").text == SVG.format(color="blue")


def test_an_empty_file_is_refused_whether_published_or_sent(desk, figures):
    fig = figures / "fit.svg"
    fig.write_bytes(b"")

    for refused in (desk.publish(fig), desk.send("cluster", "/scratch/fit.svg", b"")):
        assert refused.status == 400
        assert "empty" in refused.json()["error"]
    assert desk.sheets() == []


def test_publishing_a_file_that_has_gone_empty_leaves_its_sheet_as_it_was(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    desk.post("/api/trash", {"sheet_id": sheet["id"]})

    fig.write_bytes(b"")
    assert desk.publish(fig).status == 400

    assert desk.sheet_for(fig) is None, "a refused publish must not take the sheet out of the trash"
    restored = desk.post("/api/restore", {"sheet_id": sheet["id"]})
    assert restored.status == 200
    assert desk.sheet_for(fig)["save"] == 1


# --- 10: trash, tombstones, restore ---------------------------------------


def test_trashing_a_sheet_takes_it_off_the_desk_and_into_the_trash(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    assert desk.post("/api/trash", {"sheet_id": sid}).status == 200

    state = desk.state()
    assert state["sheets"] == []
    assert [s["id"] for s in state["trash"]] == [sid]
    assert sid not in state["layout"]["sheets"]


def test_a_trashed_sheet_keeps_its_content_for_the_trash_corner(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    desk.post("/api/trash", {"sheet_id": sheet["id"]})

    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


def test_trashing_stops_watching_so_a_file_change_does_not_resurrect_it(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/trash", {"sheet_id": sid})

    fig.write_text(SVG.format(color="blue"))
    time.sleep(1.0)

    state = desk.state()
    assert state["sheets"] == []
    assert state["trash"][0]["version"] == 1


def test_an_explicit_publish_clears_the_tombstone_and_returns_it_to_the_inbox(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 500, "y": 500})
    desk.post("/api/trash", {"sheet_id": sid})

    fig.write_text(SVG.format(color="blue"))
    sheet = desk.publish(fig).json()["sheet"]

    assert sheet["id"] == sid
    assert sheet["save"] == 2
    state = desk.state()
    assert [s["id"] for s in state["sheets"]] == [sid]
    assert state["trash"] == []
    assert state["layout"]["sheets"][sid]["inbox"] is True


def test_a_restored_sheet_comes_back_to_the_inbox_with_its_content(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    desk.post("/api/trash", {"sheet_id": sheet["id"]})

    resp = desk.post("/api/restore", {"sheet_id": sheet["id"]})

    assert resp.status == 200
    state = desk.state()
    assert [s["id"] for s in state["sheets"]] == [sheet["id"]]
    assert state["trash"] == []
    assert state["layout"]["sheets"][sheet["id"]]["inbox"] is True
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


def test_a_restored_sheet_is_watched_again(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/trash", {"sheet_id": sid})
    desk.post("/api/restore", {"sheet_id": sid})

    fig.write_text(SVG.format(color="blue"))

    desk.await_condition(
        lambda s: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
        what="a save after restore",
    )


def test_tombstones_survive_a_server_restart(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/trash", {"sheet_id": sid})

    desk.restart()

    fig.write_text(SVG.format(color="blue"))
    time.sleep(1.0)
    state = desk.state()
    assert state["sheets"] == []
    assert [s["id"] for s in state["trash"]] == [sid]


def test_trashing_emits_an_event_so_an_open_page_drops_the_sheet(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    with desk.events() as stream:
        desk.post("/api/trash", {"sheet_id": sid})
        event = stream.await_event("sheet.trashed")

    assert event["sheet_id"] == sid


def test_trashing_a_sheet_the_desk_does_not_have_is_a_clear_404(desk):
    resp = desk.post("/api/trash", {"sheet_id": "nosuchsheet"})

    assert resp.status == 404


def test_clearing_the_desk_throws_every_sheet_into_the_trash(desk, figures):
    placed, waiting = figures / "placed.svg", figures / "waiting.svg"
    placed.write_text(SVG.format(color="red"))
    waiting.write_text(SVG.format(color="blue"))
    placed_id = desk.publish(placed).json()["sheet"]["id"]
    waiting_id = desk.publish(waiting).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": placed_id, "x": 500, "y": 500})

    resp = desk.post("/api/clear", {})

    assert resp.status == 200
    assert sorted(resp.json()["trashed"]) == sorted([placed_id, waiting_id])
    state = desk.state()
    assert state["sheets"] == []
    assert sorted(s["id"] for s in state["trash"]) == sorted([placed_id, waiting_id])
    assert state["layout"]["sheets"] == {}


def test_a_cleared_sheet_is_not_resurrected_by_a_file_change_but_can_be_restored(desk, figures):
    import time

    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/clear", {})

    fig.write_text(SVG.format(color="blue"))
    time.sleep(1.0)
    assert desk.state()["sheets"] == []

    desk.post("/api/restore", {"sheet_id": sid})
    assert [s["id"] for s in desk.state()["sheets"]] == [sid]


def test_clearing_emits_one_event_so_an_open_page_empties(desk, figures):
    for name in ("one.svg", "two.svg"):
        (figures / name).write_text(SVG.format(color="red"))
        desk.publish(figures / name)

    with desk.events() as stream:
        desk.post("/api/clear", {})
        event = stream.await_event("desk.cleared")

    assert len(event["trashed"]) == 2
    assert event["layout"]["sheets"] == {}


def test_clearing_an_empty_desk_is_harmless(desk):
    resp = desk.post("/api/clear", {})

    assert resp.status == 200
    assert resp.json()["trashed"] == []


# --- 11: remaining renderers ----------------------------------------------


def test_a_png_sheet_is_served_as_a_png(desk, figures):
    fig = figures / "raster.png"
    fig.write_bytes(PNG)
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["content_url"])

    assert resp.headers["Content-Type"] == "image/png"
    assert resp.body == PNG


def test_a_pdf_sheet_is_shown_as_a_png_and_downloaded_as_the_pdf(desk, figures):
    # Shown as an image so that it has a natural box to pin comments on. The
    # box is in the PDF's own points; the picture is sharp at any size a
    # window shows it.
    fig = figures / "paper.pdf"
    fig.write_bytes(pdf((200, 100)))
    sheet = desk.publish(fig).json()["sheet"]
    assert sheet["natural_size"] == {"w": 200, "h": 100}

    shown = desk.get(sheet["content_url"])
    assert shown.headers["Content-Type"] == "image/png"
    assert shown.body.startswith(b"\x89PNG")
    assert struct.unpack(">II", shown.body[16:24]) == (2600, 1300)

    taken = desk.get(sheet["download_url"])
    assert taken.headers["Content-Type"] == "application/pdf"
    assert taken.body == fig.read_bytes()


def test_a_many_page_pdf_is_shown_a_page_at_a_time_and_measured_as_a_stack(desk, figures):
    fig = figures / "supplement.pdf"
    fig.write_bytes(pdf((200, 100), (300, 50)))
    sheet = desk.publish(fig).json()["sheet"]

    first, second = sheet["pages"]
    assert first == {"y": 0, "w": 200, "h": 100}
    assert (second["w"], second["h"]) == (300, 50)
    assert second["y"] > 100, "some paper between them"
    assert sheet["natural_size"] == {"w": 300, "h": second["y"] + 50}
    assert sheet["history"][0]["pages"] == sheet["pages"], "as each version has its own"

    def size(url):
        shown = desk.get(url)
        assert shown.status == 200 and shown.headers["Content-Type"] == "image/png"
        return struct.unpack(">II", shown.body[16:24])

    assert size(sheet["content_url"]) == (2600, 1300), "the first page is what lies on the desk"
    assert size(sheet["content_url"] + "&page=1") == (2600, 1300)
    assert size(sheet["content_url"] + "&page=2") == (2600, 434)
    assert desk.get(sheet["content_url"] + "&page=3").status == 415
    assert desk.get(sheet["content_url"] + "&page=two").status == 404


def _pixels(body):
    """The rows of a PNG the desk drew: eight-bit RGB, unfiltered."""
    width, height = struct.unpack(">II", body[16:24])
    size = struct.unpack(">I", body[33:37])[0]
    raw = zlib.decompress(body[41 : 41 + size])
    return width, height, [raw[y * (3 * width + 1) + 1 : (y + 1) * (3 * width + 1)] for y in range(height)]


def test_part_of_a_pdf_page_is_drawn_at_the_size_it_is_looked_at(desk, figures):
    # Zoomed in past the pixels of a page's picture, the desk asks for what is
    # in the window: a box in the pixels of the page drawn that many across.
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["Cover."], ["Look closely at this."]))
    sheet = desk.publish(fig).json()["sheet"]
    page = sheet["content_url"] + "&page=2"

    width, height, whole = _pixels(desk.get(page + "&part=6120,0,0,6120,900").body)
    assert (width, height) == (6120, 900)
    resp = desk.get(page + "&part=6120,700,560,2400,300")
    width, height, part = _pixels(resp.body)

    assert (width, height) == (2400, 300)
    cut = [row[700 * 3 : 3100 * 3] for row in whole[560:860]]
    furthest = max(abs(a - b) for row, same in zip(part, cut) for a, b in zip(row, same))
    assert furthest <= 2, "the same pixels, cut out, but for rounding"
    assert any(set(row) != {255} for row in part), "and there are words in it"
    assert resp.headers["Cache-Control"] == "no-store", "it is of one moment's view"


@pytest.mark.parametrize(
    "part",
    ["", "1,2,3", "100,0,0,ten,10", "100,0,0,-5,10", "100,0,0,0,10", "100,60,0,60,10", "100,0,125,10,10", "90000,0,0,90000,90000"],
)
def test_what_is_not_part_of_a_page_is_refused(desk, figures, part):
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["One."]))
    sheet = desk.publish(fig).json()["sheet"]

    refused = desk.get(sheet["content_url"] + "&part=" + part)

    assert refused.status == 400 and "part" in refused.json()["error"]


def test_a_part_that_runs_a_row_past_the_page_is_drawn_to_its_edge(desk, figures):
    # The desk works out the height of a page from a size rounded to hundredths
    # of a point, and for a figure 89 by 60 mm that can come out one too many.
    fig = figures / "column.pdf"
    fig.write_bytes(pdf((89 / 25.4 * 72, 60 / 25.4 * 72)))
    page = desk.publish(fig).json()["sheet"]["content_url"]

    foot = desk.get(page + "&part=4360,234,1120,3457,1820")

    assert foot.status == 200, foot.text
    assert struct.unpack(">II", foot.body[16:24]) == (3457, 1819)
    assert desk.get(page + "&part=4360,234,1121,3457,1820").status == 400


def test_a_pdf_with_a_page_missing_is_one_bad_sheet_and_not_a_dead_desk(desk, figures):
    good, bad = figures / "good.svg", figures / "bad.pdf"
    good.write_text(SVG.format(color="red"))
    bad.write_bytes(paper(["One."], ["Two."]).replace(b"/Kids [4 0 R 6 0 R]", b"/Kids [4 0 R 9 0 R]"))
    desk.publish(good)

    published = desk.publish(bad)

    assert published.status == 200, published.text
    assert published.json()["sheet"]["natural_size"] is None
    assert {sheet["name"] for sheet in desk.sheets()} == {"good.svg", "bad.pdf"}
    sid = published.json()["sheet"]["id"]
    assert desk.post("/api/trash", {"sheet_id": sid}).status == 200
    assert [sheet["name"] for sheet in desk.sheets()] == ["good.svg"]


def test_the_words_of_a_page_on_its_side_are_where_they_are_seen(desk, figures):
    fig = figures / "landscape.pdf"
    fig.write_bytes(paper(["Turned."]).replace(b"/MediaBox", b"/Rotate 90 /MediaBox"))
    sheet = desk.publish(fig).json()["sheet"]
    assert sheet["natural_size"] == {"w": 792, "h": 612}

    [[line]] = desk.get(sheet["content_url"] + "&words").json()

    # An inch from the top and left of the page is, turned, an inch from the
    # right and the top, and the line runs down.
    assert 0.88 < line["x"] < 0.92 and abs(line["y"] - 72 / 612) < 0.01
    assert line["h"] > line["w"]


def test_a_figure_that_is_animated_says_so(desk, figures):
    # The desk shows small figures by a picture of each, and would stop these.
    moving = {
        "smil.svg": '<svg xmlns="http://www.w3.org/2000/svg"><rect><animateTransform dur="1s"/></rect></svg>',
        "css.svg": '<svg xmlns="http://www.w3.org/2000/svg"><style>@keyframes a { to { x: 9px } }</style></svg>',
        "still.svg": SVG.format(color="red"),
    }
    for name, svg in moving.items():
        (figures / name).write_text(svg)
        desk.publish(figures / name)
    still = png(4, 4)
    frames = b"\x00\x00\x00\x08acTL" + b"\x00\x00\x00\x02" + b"\x00" * 4
    frames += zlib.crc32(frames[4:]).to_bytes(4, "big")
    for name, data in (("still.png", still), ("two.png", still[:33] + frames + still[33:])):
        (figures / name).write_bytes(data)
        desk.publish(figures / name)

    assert {sheet["name"]: sheet["moves"] for sheet in desk.sheets()} == {
        "smil.svg": True,
        "css.svg": True,
        "still.svg": False,
        "still.png": False,
        "two.png": True,
    }


def test_the_words_of_a_pdf_come_with_where_they_are_on_the_page(desk, figures):
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["The first line.", "And a second."], ["Over the page."]))
    sheet = desk.publish(fig).json()["sheet"]

    first, second = desk.get(sheet["content_url"] + "&words").json()

    assert [line["text"] for line in first] == ["The first line.", "And a second."]
    assert [line["text"] for line in second] == ["Over the page."]
    top = first[0]
    assert abs(top["x"] - 72 / 612) < 0.01, "an inch from the left, as a fraction of the page"
    assert 0.07 < top["y"] < 0.1 and 0 < top["h"] < 0.03 and 0.1 < top["w"] < 0.2
    assert first[1]["y"] > top["y"]


def test_a_line_that_ends_in_a_broken_word_is_a_line(desk, figures):
    # PDFium marks that hyphen, and says nothing of the end of the line.
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["Their methods were more effec-", "tive at telling rhythms apart", "than ours."]))
    sheet = desk.publish(fig).json()["sheet"]

    [lines] = desk.get(sheet["content_url"] + "&words").json()

    assert [line["text"] for line in lines] == [
        "Their methods were more effec-", "tive at telling rhythms apart", "than ours."
    ]
    assert max(line["h"] for line in lines) < 0.03, "none of them two lines tall"
    assert _in_file(desk, fig, _passage("more effec-\ntive at")) == {"unit": "page", "first": 1, "last": 1}


def test_the_line_numbers_of_a_manuscript_are_not_its_words(desk, figures):
    # One more sentence at the start changes all of them.
    def numbered(*lines):
        # Two spaces are as wide as a digit.
        margin = [f"{'  ' if n < 10 else ''}{n}   " for n in range(1, len(lines) + 1)]
        return paper(["Rhythms, a running title", "", "", "", *map("".join, zip(margin, lines))])

    raised = ") Tj 5 Ts (3) Tj 0 Ts ("
    written = [
        "We fitted the rate of every neuron by maximum",
        "likelihood estimation, and then took away the noise",
        f"that all of them shared{raised}, as others have done before",
        "us. It held for 12 of the 14 neurons, and it held again",
        f"2 days later{raised}, when nothing else about them was the same.",
        "",
        "Of the rest we can say little. They were silent while",
        f"the animal slept{raised}, and silent when it woke, and what they",
        "do in between is for someone with more patience, or a",
        f"longer probe{raised}, to find out. We looked at all of them twice",
        "and wrote down what we saw each time without knowing",
        "which of the two it was.",
        "",
    ]
    said = ["Rhythms, a running title", *(line.replace(raised, "3") for line in written if line)]
    fig = figures / "paper.pdf"
    fig.write_bytes(numbered(*written))
    sheet = desk.publish(fig).json()["sheet"]
    [lines] = desk.get(sheet["content_url"] + "&words").json()
    assert [line["text"] for line in lines] == said
    assert min(line["x"] for line in lines[1:]) > 72 / 612 + 0.01, "nor is the number under the words"
    _comment(desk, "add", sheet_id=sheet["id"], anchor=_passage("by maximum\nlikelihood estimation"), text="which?")

    fig.write_bytes(numbered("One line more than there was before, at the start.", *written))
    assert desk.publish(fig).json()["sheet"]["open_comments"] == 1


@pytest.mark.parametrize(
    "page",
    [
        ["Three aims:", "1 to record", "2 to fit", "3 to write", "and no more."],
        ["Contents", *(f"{n} The part on {what}" for n, what in enumerate("abcdefgh", start=1))],
        [f"{n} 4.2{n} 17.0 0.93" for n in range(1, 12)],
        [f"{year} 6.02 31" for year in range(2001, 2009)],
        ["#", *(f"{n} Washed twice in a buffer of salt and sugar" for n in range(1, 15))],
        ["What we found", "", "", "", *(f"{n} The rate of every neuron falls with time" for n in range(1, 8))],
    ],
    ids=["a list", "contents", "a table with no heading", "years", "a table", "a slide"],
)
def test_numbers_that_count_something_are_words(desk, figures, page):
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(page))
    sheet = desk.publish(fig).json()["sheet"]

    [lines] = desk.get(sheet["content_url"] + "&words").json()

    assert [line["text"] for line in lines] == [line for line in page if line]


def test_an_unreadable_pdf_fails_visibly_on_that_sheet_only(desk, figures):
    fig = figures / "broken.pdf"
    fig.write_bytes(b"%PDF-1.4\n%fake\n")
    sheet = desk.publish(fig).json()["sheet"]
    assert sheet["natural_size"] is None

    # The <img> fails to load and the page marks that one sheet broken; the
    # desk itself still answers, and the bytes can still be taken back.
    assert desk.get(sheet["content_url"]).status == 415
    assert desk.state()["sheets"][0]["id"] == sheet["id"]
    assert desk.get(sheet["download_url"]).body == fig.read_bytes()


def test_a_self_contained_html_plot_is_served_whole_with_the_desks_script_after_it(desk, figures):
    plot = '<!doctype html><html><body><div id="plot"></div><script>window.x=1</script></body></html>'
    fig = figures / "plotly.html"
    fig.write_text(plot)
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["content_url"])

    assert "text/html" in resp.headers["Content-Type"]
    assert resp.text.startswith(plot)
    added = resp.text[len(plot) :]
    assert added.strip().startswith("<script>") and added.strip().endswith("</script>")
    assert added.count("</script") == added.count("<script>"), "nothing in it closes it early"
    assert desk.get(sheet["download_url"]).body == plot.encode(), "the file itself is untouched"


def test_markdown_is_rendered_to_html_server_side(desk, figures):
    fig = figures / "notes.md"
    fig.write_text("# Findings\n\n- the fit is good\n- the residuals are not\n")
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["content_url"])

    assert "text/html" in resp.headers["Content-Type"]
    assert "<h1" in resp.text and "Findings" in resp.text
    assert "<li>the fit is good</li>" in resp.text


def test_a_markdown_table_renders_as_a_table(desk, figures):
    fig = figures / "notes.md"
    fig.write_text("| a | b |\n|---|---|\n| 1 | 2 |\n")
    sheet = desk.publish(fig).json()["sheet"]

    assert "<table>" in desk.get(sheet["content_url"]).text


def test_markdown_is_read_the_way_agents_write_it(desk, figures):
    fig = figures / "notes.md"
    fig.write_text(
        "Results so far:\n- a list with no blank line above\n  - nested by two spaces\n\n"
        "Next:\n- [x] done\n- [ ] to do\n\n~~struck~~\n\n"
        "1. a step\n   ```python\n   run(1 < 2)\n   ```\n\n"
        "It holds.[^1]\n\n[^1]: The caveat.\n"
    )
    page = desk.get(desk.publish(fig).json()["sheet"]["content_url"]).text

    assert "<p>Results so far:</p>\n<ul>" in page
    assert page.count("<ul") == 3, "one of them inside another"
    assert page.count('type="checkbox"') == 2
    assert "<s>struck</s>" in page
    assert "run(1 &lt; 2)" in page and "```" not in page
    assert "The caveat." in page and "[^1]" not in page


def test_markdown_keeps_what_a_report_is_made_of(desk, figures):
    fig = figures / "report.md"
    fig.write_text(
        "[Method notes](#method-notes), [the paper](https://example.org)\n\n"
        "## Method notes\n\n![fit](data:image/svg+xml;base64,PHN2Zy8+)\n\nWhere $a_b*c$ and $d*e_f$ hold.\n"
    )
    page = desk.get(desk.publish(fig).json()["sheet"]["content_url"]).text

    assert '<h2 id="method-notes">' in page and 'href="#method-notes">' in page, "its contents lead somewhere"
    assert page.count('target="_blank"') == 1, "and a link elsewhere does not replace the sheet"
    assert '<img src="data:image/svg+xml;base64,PHN2Zy8+"' in page, "a figure in the file is shown"
    assert "a_b*c" in page and "d*e_f" in page, "math is not taken for emphasis"
    assert page.rstrip().endswith("</script>") and "desk-passage" in page, "and it can be commented on"


def test_an_unreadable_file_fails_visibly_on_its_own_sheet(desk, figures):
    fig = figures / "notes.md"
    fig.write_bytes(b"\xff\xfe\x00 not utf-8 at all \xc3\x28")
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["content_url"])

    assert resp.status == 200, "one bad file must not break the desk"
    assert "desk-unreadable" in resp.text
    assert "not valid UTF-8" in resp.text
    assert desk.sheet_for(fig) is not None


def test_every_kind_updates_in_place_like_an_image_sheet(desk, figures):
    kinds = {
        "a.svg": (SVG.format(color="red").encode(), SVG.format(color="blue").encode()),
        "b.png": (PNG, PNG + b"\x00"),
        "c.pdf": (pdf((200, 100)), pdf((300, 100))),
        "d.html": (b"<p>one</p>", b"<p>two</p>"),
        "e.md": (b"# one\n", b"# two\n"),
    }
    ids = {}
    for name, (first, _) in kinds.items():
        (figures / name).write_bytes(first)
        sheet = desk.publish(figures / name).json()["sheet"]
        ids[name] = sheet["id"]
        desk.post("/api/layout", {"op": "place", "sheet_id": sheet["id"], "x": 10, "y": 20})

    for name, (_, second) in kinds.items():
        (figures / name).write_bytes(second)

    for name, sid in ids.items():
        desk.await_condition(
            lambda s, sid=sid: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
            what=f"{name} version 2",
        )
        placement = desk.state()["layout"]["sheets"][sid]
        assert (placement["x"], placement["y"]) == (10, 20), name


# --- 05 / 06 / 07 / 09: layout reaches disk through the API ---------------


def _publish_three(desk, figures):
    ids = []
    for name in ("a.svg", "b.svg", "c.svg"):
        (figures / name).write_text(SVG.format(color="red"))
        ids.append(desk.publish(figures / name).json()["sheet"]["id"])
    return ids


def test_a_new_sheet_lands_in_the_inbox_never_on_the_desk(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    sid = desk.publish(fig).json()["sheet"]["id"]

    assert desk.state()["layout"]["sheets"][sid]["inbox"] is True


def test_placing_moving_and_resizing_survive_a_restart(desk, figures):
    a, b, _ = _publish_three(desk, figures)
    desk.post("/api/layout", {"op": "place", "sheet_id": a, "x": 300, "y": -80})
    desk.post("/api/layout", {"op": "resize", "sheet_id": a, "w": 720, "h": 540})

    desk.restart()

    sheets = desk.state()["layout"]["sheets"]
    assert (sheets[a]["x"], sheets[a]["y"]) == (300, -80)
    assert (sheets[a]["w"], sheets[a]["h"]) == (720, 540)
    assert sheets[a]["inbox"] is False
    assert sheets[b]["inbox"] is True, "an unplaced sheet is still in the inbox"


def test_pile_membership_survives_a_restart(desk, figures):
    a, b, c = _publish_three(desk, figures)
    for sid in (a, b, c):
        desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 0, "y": 0})
    desk.post("/api/layout", {"op": "pile", "sheet_id": b, "onto": a})
    desk.post("/api/layout", {"op": "pile", "sheet_id": c, "onto": a})

    desk.restart()

    layout = desk.state()["layout"]
    pile_id = layout["sheets"][a]["pile"]
    assert pile_id is not None
    assert layout["piles"][pile_id]["members"] == [a, b, c]


def test_the_viewport_survives_a_reload(desk):
    desk.post("/api/layout", {"op": "viewport", "x": -1200, "y": 640, "scale": 0.4})

    desk.restart()

    assert desk.state()["layout"]["viewport"] == {"x": -1200, "y": 640, "scale": 0.4}


def test_a_layout_op_for_an_unknown_sheet_is_a_clear_error(desk):
    resp = desk.post("/api/layout", {"op": "move", "sheet_id": "ghost", "x": 1, "y": 2})

    assert resp.status == 400
    assert "ghost" in resp.json()["error"]


def test_an_unknown_layout_op_is_a_clear_error(desk):
    resp = desk.post("/api/layout", {"op": "levitate", "sheet_id": "x"})

    assert resp.status == 400
    assert "levitate" in resp.json()["error"]


def test_a_placed_sheet_is_not_sent_back_to_the_inbox_by_a_restart(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 42, "y": 42})

    desk.restart()
    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(
        lambda s: any(x["id"] == sid and x["save"] == 2 for x in s["sheets"]),
        what="version 2 after restart",
    )

    placement = desk.state()["layout"]["sheets"][sid]
    assert placement["inbox"] is False
    assert (placement["x"], placement["y"]) == (42, 42)


def test_the_event_stream_cannot_be_fetched_with_head(desk):
    """A HEAD would subscribe and then hold a server thread on an endless
    stream until a write happened to fail."""
    resp = desk.request("HEAD", "/api/events")

    assert resp.status == 405


def test_static_serving_cannot_escape_the_web_directory(desk):
    for probe in (
        "/../store.py",
        "/../../desk/store.py",
        "/%2e%2e/store.py",
        "/../../../etc/passwd",
    ):
        resp = desk.get(probe)
        assert resp.status == 404, f"{probe} returned {resp.status}"


def test_every_picture_the_page_names_is_served(desk):
    """The desk is made of them, and a missing one is a hole nobody reports."""
    page = "".join(desk.get(path).text for path in ("/", "/desk.css", "/skins.css"))
    pictures = set(re.findall(r"/[\w-]+\.(?:webp|png)\b", page))

    assert pictures
    for path in pictures:
        resp = desk.get(path)
        assert resp.status == 200, path
        assert resp.headers["Content-Type"] == "image/" + path.rsplit(".", 1)[1]


# --- 13: the /desk command ------------------------------------------------

from conftest import run_desk  # noqa: E402


def test_desk_present_puts_a_named_figure_on_the_desk(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    proc = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode == 0, proc.stderr
    assert "fit.svg v1" in proc.stdout
    assert f"http://127.0.0.1:{desk.port}" in proc.stdout
    assert desk.sheet_for(fig) is not None


def test_desk_present_with_no_arguments_takes_the_newest_figure(desk, figures):
    import time

    old = figures / "old.svg"
    old.write_text(SVG.format(color="red"))
    time.sleep(0.05)
    newest = figures / "newest.png"
    newest.write_bytes(PNG)

    proc = run_desk("present", cwd=figures, port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode == 0, proc.stderr
    assert "newest.png v1" in proc.stdout
    assert [s["name"] for s in desk.sheets()] == ["newest.png"]


def test_desk_present_with_no_arguments_ignores_dotfiles_and_tmp_files(desk, figures):
    import time

    real = figures / "figure.svg"
    real.write_text(SVG.format(color="red"))
    time.sleep(0.05)
    (figures / ".sneaky.svg").write_text(SVG.format(color="blue"))
    (figures / "half_tmp.png").write_bytes(PNG)

    proc = run_desk("present", cwd=figures, port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode == 0, proc.stderr
    assert [s["name"] for s in desk.sheets()] == ["figure.svg"]


def test_desk_present_says_so_when_there_is_nothing_to_present(desk, figures):
    proc = run_desk("present", cwd=figures, port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode != 0
    assert "found no figure to present" in proc.stderr
    assert desk.sheets() == []


def test_desk_present_rejects_a_file_the_desk_does_not_take(desk, figures):
    fig = figures / "table.csv"
    fig.write_text("a,b\n")

    proc = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode != 0
    assert "not a desk file type" in proc.stderr
    assert desk.sheets() == []


def test_desk_present_fails_loudly_on_a_path_that_is_not_there(desk, figures):
    proc = run_desk("present", str(figures / "ghost.svg"), port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode != 0
    assert "no such file" in proc.stderr


def test_presenting_the_same_path_again_updates_it_rather_than_duplicating(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)
    first = desk.sheet_for(fig)
    assert first["version"] == 1

    fig.write_text(SVG.format(color="blue"))
    proc = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)

    assert "fit.svg v1" in proc.stdout, "it has not been marked, so it is still the first version"
    assert "updated in place" in proc.stdout
    assert len(desk.sheets()) == 1
    assert desk.sheet_for(fig)["id"] == first["id"]


def test_presenting_what_the_watcher_already_saved_adds_nothing(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)
    first = desk.sheet_for(fig)

    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(
        lambda state: any(
            sheet["id"] == first["id"] and sheet["save"] == 2
            for sheet in state["sheets"]
        ),
        what="the watcher to publish the edit before the next CLI call",
    )
    proc = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)

    assert "fit.svg v1" in proc.stdout
    assert "updated in place" in proc.stdout
    assert len(desk.sheets()) == 1
    current = desk.sheet_for(fig)
    assert current["id"] == first["id"]
    assert current["saves"] == [1, 2] and current["working"] is None
    assert desk.get(current["content_url"]).text == SVG.format(color="blue")


def test_desk_present_starts_the_server_when_the_port_is_closed(tmp_path, figures, free_port):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    data_dir = tmp_path / "cold"

    proc = run_desk(
        "present",
        str(fig),
        port=free_port,
        data_dir=data_dir,
        env={"DESK_LOG_DIR": str(tmp_path / "logs")},
    )

    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "starting the server" in proc.stderr
    assert f"http://127.0.0.1:{free_port}" in proc.stdout

    status = run_desk("status", port=free_port, data_dir=data_dir)
    assert status.returncode == 0
    assert "1 sheets" in status.stdout


def test_desk_status_says_when_the_desk_is_not_running(free_port, tmp_path):
    proc = run_desk("status", port=free_port, data_dir=tmp_path / "nowhere")

    assert proc.returncode != 0
    assert "not running" in proc.stdout


# --- adversarial: malformed input, damaged data, path identity ------------

import hashlib as _hashlib  # noqa: E402
import json as _json  # noqa: E402
import os as _os  # noqa: E402
import socket as _socket  # noqa: E402
import unicodedata as _unicodedata  # noqa: E402

import pytest  # noqa: E402


def strict_json(body: bytes):
    """Parse the way a browser's JSON.parse does: NaN and Infinity are not JSON."""

    def refuse(token):
        raise AssertionError(f"the desk served {token}, which JSON.parse rejects")

    return _json.loads(body, parse_constant=refuse)


def test_a_position_that_is_not_a_number_is_refused(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    resp = desk.post("/api/layout", {"op": "move", "sheet_id": sid, "x": "left", "y": 0})

    assert resp.status == 400
    assert "x" in resp.json()["error"]
    assert desk.state()["layout"]["sheets"][sid]["x"] == 0


def test_a_position_that_is_not_finite_never_reaches_the_desk(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    for value in (float("nan"), float("inf"), float("-inf")):
        assert desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": value, "y": 0}).status == 400

    strict_json(desk.get("/api/state").body)


def test_a_desk_whose_layout_is_not_readable_json_serves_a_desk_the_browser_can_parse(
    desk, figures
):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.stop()
    (desk.desk_dir / "layout.json").write_text('{"sheets": {"' + sid + '": {"x": NaN}}}')
    desk.start()

    strict_json(desk.get("/api/state").body)
    assert desk.sheet_for(fig) is not None


def test_a_desk_whose_layout_file_is_damaged_still_starts_with_every_sheet(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    for damage in ['{"sheets": {"a": ', "null", "[1, 2]", '{"sheets": "nope"}', '{"sheets": {"a": {}}}']:
        desk.stop()
        (desk.desk_dir / "layout.json").write_text(damage)
        desk.start()

        assert desk.sheet_for(fig) is not None, damage
        assert desk.get("/api/state").status == 200, damage


def test_a_desk_whose_sheet_index_is_damaged_still_starts(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    for damage in ['{"sheets": [{"id": "abc"', "null", "[]", '{"sheets": [{"id": "abc"}]}',
                   '{"sheets": [{"id": "abc", "source_path": 5, "kind": "svg", "versions": []}]}']:
        desk.stop()
        (desk.desk_dir / "sheets.json").write_text(damage)
        desk.start()

        assert desk.get("/api/state").status == 200, damage
        assert desk.publish(fig).status == 200, damage


def test_a_content_url_naming_a_version_that_is_not_a_number_is_a_404(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    for bad in ("banana", "-1", "1.5", "%C2%B2"):
        resp = desk.get(f"/api/content/main/{sheet['id']}/{bad}")
        assert resp.status == 404, f"{bad} -> {resp.status} {resp.text[:80]}"


def test_a_content_url_may_only_be_cached_forever_when_it_names_a_version(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    versioned = desk.get(sheet["content_url"])
    unversioned = desk.get(f"/api/content/main/{sheet['id']}")

    assert "immutable" in versioned.headers["Cache-Control"]
    assert "immutable" not in unversioned.headers["Cache-Control"]


def test_a_request_body_that_is_not_an_object_is_a_clear_error(desk):
    for body in ([1, 2, 3], None, "hello", 5):
        for endpoint in ("/api/publish", "/api/layout", "/api/trash", "/api/restore"):
            resp = desk.post(endpoint, body)
            assert resp.status == 400, f"{endpoint} {body!r} -> {resp.status} {resp.text[:80]}"


def test_publishing_something_that_is_not_a_path_is_a_clear_error(desk):
    for value in (12, {"a": 1}, ["a"], True):
        resp = desk.post("/api/publish", {"source_path": value})

        assert resp.status == 400, f"{value!r} -> {resp.status} {resp.text[:80]}"
        assert "source_path" in resp.json()["error"]


def test_a_layout_op_that_is_not_a_name_is_a_clear_error(desk):
    for op in (["move"], {"op": "move"}, 5):
        resp = desk.post("/api/layout", {"op": op})

        assert resp.status == 400, f"{op!r} -> {resp.status} {resp.text[:80]}"


def test_a_size_that_is_not_a_number_is_refused(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    resp = desk.post("/api/layout", {"op": "resize", "sheet_id": sid, "w": "big", "h": None})

    assert resp.status == 400
    assert desk.get("/api/state").status == 200


def test_a_request_whose_length_header_is_nonsense_still_gets_an_answer(desk):
    sock = _socket.create_connection(("127.0.0.1", desk.port), 5)
    sock.settimeout(5)
    sock.sendall(
        b"POST /api/publish HTTP/1.1\r\nHost: desk\r\n"
        b"Content-Type: application/json\r\nContent-Length: abc\r\n\r\n{}"
    )
    try:
        reply = sock.recv(4096)
    finally:
        sock.close()

    assert reply.startswith(b"HTTP/1.1 400"), reply[:80]
    assert desk.get("/api/state").status == 200


def test_publishing_a_path_the_filesystem_cannot_use_fails_loudly(desk):
    for bad in ("/" + "x" * 5000 + ".svg", "/tmp/a\x00b.svg"):
        resp = desk.post("/api/publish", {"source_path": bad})

        assert resp.status == 400, f"{bad[:20]}... -> {resp.status} {resp.text[:120]}"
        assert desk.sheets() == []


def test_two_spellings_of_one_file_are_one_sheet(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    shouting = figures / "FIT.SVG"
    if not _os.path.exists(shouting):
        pytest.skip("this filesystem is case-sensitive, so these are two files")

    first = desk.publish(fig).json()["sheet"]
    second = desk.publish(shouting).json()["sheet"]

    assert second["id"] == first["id"]
    assert len(desk.sheets()) == 1


def test_a_path_in_either_unicode_normal_form_is_one_sheet(desk, figures):
    composed = figures / _unicodedata.normalize("NFC", "café.svg")
    composed.write_text(SVG.format(color="red"))
    decomposed = figures / _unicodedata.normalize("NFD", "café.svg")
    if not _os.path.exists(decomposed):
        pytest.skip("this filesystem keeps the two normal forms apart")

    first = desk.publish(composed).json()["sheet"]
    second = desk.publish(decomposed).json()["sheet"]

    assert second["id"] == first["id"]
    assert len(desk.sheets()) == 1


def at_save(fig, n):
    return lambda state: any(
        s["source_path"] == str(fig) and s["save"] == n for s in state["sheets"]
    )


def test_a_file_saved_by_rename_makes_a_save_even_if_its_mtime_is_unchanged(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)
    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(at_save(fig, 2), what="the watcher to settle")
    stamp = _os.stat(fig)

    replacement = figures / "fit.svg.new"
    replacement.write_text(SVG.format(color="cyan"))  # same length, so same size
    _os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    _os.replace(replacement, fig)

    desk.await_condition(
        at_save(fig, 3), what="a save-by-rename that kept the mtime"
    )


def test_a_restart_does_not_change_which_event_a_later_publish_emits(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 300, "y": 200})
    desk.restart()

    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        event = stream.await_event("sheet.saved")

    assert event["sheet"]["save"] == 2
    assert "layout" not in event
    placement = desk.state()["layout"]["sheets"][sid]
    assert (placement["x"], placement["y"], placement["inbox"]) == (300, 200, False)


def test_a_watched_file_replaced_by_a_directory_leaves_the_sheet_intact(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]

    fig.unlink()
    fig.mkdir()
    (fig / "inner.svg").write_text(SVG.format(color="blue"))

    desk.await_condition(lambda s: s["sheets"], what="the sheet to still be there")
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")
    assert desk.get("/api/state").status == 200


def test_publishing_the_same_path_from_many_threads_at_once_makes_one_sheet(desk, figures):
    import threading

    fig = figures / "race.svg"
    fig.write_text(SVG.format(color="red"))
    replies = []
    threads = [
        threading.Thread(target=lambda: replies.append(desk.publish(fig))) for _ in range(8)
    ]

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert [r.status for r in replies] == [200] * 8
    sheets = desk.sheets()
    assert len(sheets) == 1
    assert sheets[0]["saves"] == [1], "they were all the same file"
    assert [r.json()["new"] for r in replies].count(True) == 1


def test_saves_sent_all_at_once_each_keep_their_own_bytes(desk):
    import threading

    contents = {SVG.format(color=f"#{i}{i}{i}") for i in range(8)}
    replies = []
    threads = [
        threading.Thread(target=lambda c=c: replies.append(desk.send("alice-mac", ALICE_PATH, c.encode())))
        for c in contents
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert [r.status for r in replies] == [200] * 8
    [sheet] = desk.sheets()
    assert sheet["saves"] == list(range(1, 9))
    assert {desk.get(v["content_url"]).text for v in sheet["history"]} == contents


def test_a_figure_inside_a_tmp_directory_is_rejected(desk, figures):
    scratch = figures / "figures_tmp"
    scratch.mkdir()
    fig = scratch / "plot.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 400
    assert "_tmp" in resp.json()["error"]
    assert desk.sheets() == []


def test_a_figure_inside_a_hidden_directory_is_still_a_figure(desk, figures):
    """The dotfile rule is about the file, not every directory above it.

    Agent-produced figures routinely land under a hidden directory somebody
    else chose — `~/.claude/`, `~/.cache/`, a tool's state directory. The user
    did not hide those figures, so the desk does not treat them as hidden. Only
    `*_tmp*`, which exists to catch a half-written `savefig`, reaches up the
    path.
    """
    hidden = figures / ".claude"
    hidden.mkdir()
    fig = hidden / "plot.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 200, resp.text
    assert desk.sheet_for(fig) is not None


def test_a_figure_that_is_itself_a_dotfile_is_rejected(desk, figures):
    fig = figures / ".plot.svg"
    fig.write_text(SVG.format(color="red"))

    resp = desk.publish(fig)

    assert resp.status == 400
    assert "dotfile" in resp.json()["error"]
    assert desk.sheets() == []


def test_a_file_written_into_a_tmp_directory_is_never_picked_up(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)
    scratch = figures / "run_tmp"
    scratch.mkdir()

    (scratch / "fit.svg").write_text(SVG.format(color="blue"))

    assert desk.publish(scratch / "fit.svg").status == 400
    assert len(desk.sheets()) == 1


# --- geometry the page and the overview both need -------------------------


def test_an_empty_desk_reports_no_bounds(desk):
    assert desk.state()["geometry"]["bounds"] is None


def test_the_desk_reports_the_box_containing_everything_placed_on_it(desk, figures):
    ids = []
    for name in ("one.svg", "two.svg"):
        fig = figures / name
        fig.write_text(SVG.format(color="red"))
        ids.append(desk.publish(fig).json()["sheet"]["id"])
    desk.post("/api/layout", {"op": "place", "sheet_id": ids[0], "x": 0, "y": 0})
    resp = desk.post("/api/layout", {"op": "place", "sheet_id": ids[1], "x": 500, "y": 300})

    box = resp.json()["geometry"]["bounds"]

    assert (box["x"], box["y"]) == (0, 0)
    assert box["w"] >= 500 and box["h"] >= 300
    assert desk.state()["geometry"]["bounds"] == box


def test_a_sheet_waiting_in_the_inbox_is_not_part_of_the_desks_bounds(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    assert desk.state()["geometry"]["bounds"] is None


def test_a_pile_takes_up_more_room_on_the_desk_once_it_is_fanned_open(desk, figures):
    ids = []
    for name in ("one.svg", "two.svg", "three.svg"):
        fig = figures / name
        fig.write_text(SVG.format(color="red"))
        ids.append(desk.publish(fig).json()["sheet"]["id"])
    for sid in ids:
        desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 0, "y": 0})
    for sid in ids[1:]:
        desk.post("/api/layout", {"op": "pile", "sheet_id": sid, "onto": ids[0]})
    closed = desk.state()["geometry"]["bounds"]

    pile_id = desk.state()["layout"]["sheets"][ids[0]]["pile"]
    opened = desk.post("/api/layout", {"op": "toggle_pile", "pile_id": pile_id}).json()["geometry"]["bounds"]

    assert opened["w"] > closed["w"] and opened["h"] > closed["h"]


def test_the_desk_hands_the_page_the_constants_it_lays_a_fan_out_with(desk):
    geometry = desk.state()["geometry"]

    assert 0 < geometry["fan_step"]["x"] < 1
    assert 0 < geometry["fan_step"]["y"] < 1
    assert geometry["default_size"]["w"] > geometry["min_size"]
    assert geometry["default_size"]["h"] > geometry["min_size"]


def test_geometry_is_derived_and_never_written_into_the_saved_layout(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 40, "y": 60})

    desk.restart()

    state = desk.state()
    assert "geometry" not in state["layout"]
    assert state["geometry"]["bounds"]["x"] == 40


def test_every_event_that_carries_a_layout_carries_the_geometry_that_goes_with_it(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    with desk.events() as stream:
        sid = desk.publish(fig).json()["sheet"]["id"]
        created = stream.await_event("sheet.created")
        desk.post("/api/trash", {"sheet_id": sid})
        trashed = stream.await_event("sheet.trashed")
        desk.post("/api/restore", {"sheet_id": sid})
        restored = stream.await_event("sheet.restored")

    for event in (created, trashed, restored):
        assert "geometry" in event, event["type"]
        assert "bounds" in event["geometry"]


# --- 16: someone else's desk ----------------------------------------------

import time as _time  # noqa: E402

from conftest import _free_port  # noqa: E402

ALICE_PATH = "/Users/alice/figs/fit.svg"


def _closed(port: int) -> bool:
    with _socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _by_id(desk, sheet_id):
    return next(s for s in desk.sheets() if s["id"] == sheet_id)


def test_a_figure_sent_from_another_machine_lands_in_the_inbox_marked_with_its_origin(desk):
    resp = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode())

    assert resp.status == 200, resp.text
    sheet = resp.json()["sheet"]
    assert sheet["origin"] == "alice-mac"
    assert sheet["source_path"] == ALICE_PATH
    assert sheet["name"] == "fit.svg"
    assert sheet["kind"] == "svg"
    assert sheet["version"] == 1
    state = desk.state()
    assert [s["id"] for s in state["sheets"]] == [sheet["id"]]
    assert state["layout"]["sheets"][sheet["id"]]["inbox"] is True
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


def test_a_sheet_published_here_has_no_origin(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    assert desk.publish(fig).json()["sheet"]["origin"] is None


def test_sending_the_same_file_again_updates_that_sheet_in_place(desk):
    first = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    sid = first["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 640, "y": 300})
    desk.post("/api/layout", {"op": "resize", "sheet_id": sid, "w": 900, "h": 700})
    before = desk.state()["layout"]["sheets"][sid]

    second = desk.send("alice-mac", ALICE_PATH, SVG.format(color="blue").encode()).json()["sheet"]

    assert second["id"] == sid
    assert second["save"] == 2 and second["working"] is None
    assert len(desk.sheets()) == 1
    assert desk.state()["layout"]["sheets"][sid] == before
    assert desk.get(second["content_url"]).text == SVG.format(color="blue")


def test_the_same_path_sent_from_two_machines_is_two_sheets(desk):
    alice = desk.send("alice-mac", "/tmp/fit.svg", SVG.format(color="red").encode()).json()["sheet"]
    bob = desk.send("bob-mac", "/tmp/fit.svg", SVG.format(color="blue").encode()).json()["sheet"]

    assert alice["id"] != bob["id"]
    assert sorted(s["origin"] for s in desk.sheets()) == ["alice-mac", "bob-mac"]


def test_a_sent_sheet_and_a_local_sheet_at_the_same_path_are_two_sheets(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    local = desk.publish(fig).json()["sheet"]

    sent = desk.send("alice-mac", str(fig), SVG.format(color="blue").encode()).json()["sheet"]

    assert local["id"] != sent["id"]
    assert desk.get(local["content_url"]).text == SVG.format(color="red")
    assert desk.get(sent["content_url"]).text == SVG.format(color="blue")


def test_a_sent_sheet_is_never_watched_even_when_that_path_exists_here(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sent = desk.send("alice-mac", str(fig), SVG.format(color="blue").encode()).json()["sheet"]

    fig.write_text(SVG.format(color="green"))
    _time.sleep(1.0)

    assert _by_id(desk, sent["id"])["save"] == 1
    assert desk.get(sent["content_url"]).text == SVG.format(color="blue")

    desk.restart()
    fig.write_text(SVG.format(color="black"))
    _time.sleep(1.0)

    again = _by_id(desk, sent["id"])
    assert again["save"] == 1
    assert again["origin"] == "alice-mac"
    assert desk.get(again["content_url"]).text == SVG.format(color="blue")


def test_a_sent_sheet_the_user_threw_away_comes_back_when_it_is_sent_again(desk):
    first = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    desk.post("/api/trash", {"sheet_id": first["id"]})
    assert desk.sheets() == []

    second = desk.send("alice-mac", ALICE_PATH, SVG.format(color="blue").encode()).json()["sheet"]

    assert second["id"] == first["id"]
    assert second["save"] == 2
    state = desk.state()
    assert [s["id"] for s in state["sheets"]] == [first["id"]]
    assert state["trash"] == []
    assert state["layout"]["sheets"][first["id"]]["inbox"] is True


def test_sending_emits_a_created_event_that_names_the_origin(desk):
    with desk.events() as stream:
        desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode())
        event = stream.await_event("sheet.created")

    assert event["sheet"]["origin"] == "alice-mac"
    assert event["sheet"]["name"] == "fit.svg"
    assert event["layout"]["sheets"][event["sheet"]["id"]]["inbox"] is True


@pytest.mark.parametrize("origin", ["", "alice mac", "alice:mac", "-alice", 7, None])
def test_a_send_without_a_usable_origin_is_refused(desk, origin):
    import base64

    body = {"source_path": ALICE_PATH, "content": base64.b64encode(b"<svg/>").decode()}
    if origin is not None:
        body["origin"] = origin

    resp = desk.post("/api/publish", body)

    assert resp.status == 400
    assert "origin" in resp.json()["error"]
    assert desk.sheets() == []


@pytest.mark.parametrize("content", ["not base64!!", 12, None, ["QQ=="]])
def test_a_send_whose_content_is_not_the_files_bytes_is_refused(desk, content):
    resp = desk.post("/api/publish", {"origin": "alice-mac", "source_path": ALICE_PATH, "content": content})

    assert resp.status == 400
    assert "base64" in resp.json()["error"]
    assert desk.sheets() == []


def test_a_send_of_a_file_type_the_desk_does_not_take_is_refused(desk):
    resp = desk.send("alice-mac", "/Users/alice/table.csv", b"a,b\n")

    assert resp.status == 400
    assert "not a desk file type" in resp.json()["error"]
    assert desk.sheets() == []


def test_a_send_without_a_path_is_refused(desk):
    import base64

    resp = desk.post("/api/publish", {"origin": "alice-mac", "content": base64.b64encode(b"<svg/>").decode()})

    assert resp.status == 400
    assert desk.sheets() == []


def test_a_sent_sheet_keeps_its_origin_across_a_restart(desk):
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]

    desk.restart()

    [sheet] = desk.sheets()
    assert sheet["id"] == sent["id"]
    assert sheet["origin"] == "alice-mac"
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")


# -- the desk command, sending ---------------------------------------------

#: Send under the plain hostname: with no Tailscale CLI to ask, the name is
#: deterministic and the command does not wait on one.
NO_TAILSCALE = {"DESK_TAILSCALE_CLI": "/nonexistent/tailscale"}


def test_desk_present_to_puts_the_figure_on_the_other_desk_and_nothing_here(desk, figures, free_port, tmp_path):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    proc = run_desk(
        "present", str(fig), "--to", f"127.0.0.1:{desk.port}",
        port=free_port, data_dir=tmp_path / "never", env={**NO_TAILSCALE, "DESK_LOG_DIR": str(tmp_path / "logs")},
    )

    assert proc.returncode == 0, proc.stderr
    assert "fit.svg v1" in proc.stdout
    assert "waiting in 127.0.0.1's inbox" in proc.stdout
    assert f"http://127.0.0.1:{desk.port}" in proc.stdout
    [sheet] = desk.sheets()
    assert sheet["origin"]
    assert sheet["source_path"] == fig.as_posix()
    assert desk.get(sheet["content_url"]).text == SVG.format(color="red")
    # Nothing was started or published on the sending machine.
    assert "starting the server" not in proc.stderr
    assert _closed(free_port)
    assert not (tmp_path / "never").exists()


def test_desk_present_to_sends_under_the_same_name_every_time(desk, figures, free_port):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = run_desk("present", str(fig), "--to", f"http://127.0.0.1:{desk.port}", port=free_port, env=NO_TAILSCALE)
    assert first.returncode == 0, first.stderr

    fig.write_text(SVG.format(color="blue"))
    second = run_desk("present", str(fig), "--to", f"http://127.0.0.1:{desk.port}", port=free_port, env=NO_TAILSCALE)

    assert second.returncode == 0, second.stderr
    assert "fit.svg v1" in second.stdout
    assert "updated in place on 127.0.0.1's desk" in second.stdout
    [sheet] = desk.sheets()
    assert sheet["save"] == 2
    assert desk.get(sheet["content_url"]).text == SVG.format(color="blue")


def test_desk_present_to_an_unreachable_desk_fails_loudly_and_starts_nothing(figures, free_port, tmp_path):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    nobody = _free_port()

    proc = run_desk(
        "present", str(fig), "--to", f"127.0.0.1:{nobody}",
        port=free_port, data_dir=tmp_path / "never", env=NO_TAILSCALE,
    )

    assert proc.returncode != 0
    assert "could not reach 127.0.0.1's desk" in proc.stderr
    assert "starting the server" not in proc.stderr
    assert _closed(free_port)
    assert _closed(nobody)


def test_desk_present_to_refuses_a_file_the_other_desk_does_not_take_by_name(desk, figures, free_port):
    fig = figures / "table.csv"
    fig.write_text("a,b\n")

    proc = run_desk("present", str(fig), "--to", f"127.0.0.1:{desk.port}", port=free_port, env=NO_TAILSCALE)

    assert proc.returncode != 0
    assert "not a desk file type" in proc.stderr
    assert desk.sheets() == []


def test_desk_present_to_needs_a_machine_name_or_a_url(figures, free_port):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    proc = run_desk("present", str(fig), "--to", "bob-mac:notaport", port=free_port, env=NO_TAILSCALE)

    assert proc.returncode != 0
    assert "--to needs a machine name" in proc.stderr
    assert _closed(free_port)


# --- 17: several desks ----------------------------------------------------


def _desks(desk, op, name):
    return desk.post("/api/desks", {"op": op, "name": name})


def test_a_new_desk_starts_with_one_desk_called_main_and_it_is_current(desk):
    state = desk.state()

    assert state["desk"] == "main"
    assert state["desks"] == ["main"]


def test_creating_a_desk_brings_it_out_and_everything_then_lands_on_it(desk, figures):
    on_main = figures / "main.svg"
    on_main.write_text(SVG.format(color="red"))
    desk.publish(on_main)

    resp = _desks(desk, "create", "paper 1")
    assert resp.status == 200, resp.text
    assert resp.json() == {"desk": "paper 1", "desks": ["main", "paper 1"]}
    assert desk.sheets() == []

    later = figures / "later.svg"
    later.write_text(SVG.format(color="blue"))
    on_paper = desk.publish(later).json()["sheet"]
    desk.send("alice-mac", ALICE_PATH, SVG.format(color="green").encode())
    assert sorted(s["name"] for s in desk.sheets()) == ["fit.svg", "later.svg"]
    # The desk's name has a space in it, and the content URL carries it.
    assert desk.get(on_paper["content_url"]).text == SVG.format(color="blue")

    _desks(desk, "switch", "main")
    assert [s["name"] for s in desk.sheets()] == ["main.svg"]


def test_the_same_file_on_two_desks_is_a_sheet_on_each_and_both_keep_updating(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    on_main = desk.publish(fig).json()["sheet"]
    _desks(desk, "create", "paper")
    on_paper = desk.publish(fig).json()["sheet"]
    assert on_paper["content_url"] != on_main["content_url"]

    fig.write_text(SVG.format(color="blue"))
    desk.await_condition(lambda s: s["sheets"] and s["sheets"][0]["save"] == 2, what="paper's copy to update")
    _desks(desk, "switch", "main")
    desk.await_condition(lambda s: s["sheets"] and s["sheets"][0]["save"] == 2, what="main's copy to update")


def test_a_versioned_content_url_names_its_desk_so_two_desks_never_share_one(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    on_main = desk.publish(fig).json()["sheet"]
    _desks(desk, "create", "paper")
    fig.write_text(SVG.format(color="blue"))
    on_paper = desk.publish(fig).json()["sheet"]

    assert on_main["id"] == on_paper["id"]
    assert on_main["content_url"].startswith("/api/content/main/")
    assert on_paper["content_url"].startswith("/api/content/paper/")
    assert desk.get(on_main["content_url"]).text == SVG.format(color="red")
    assert desk.get(on_paper["content_url"]).text == SVG.format(color="blue")
    assert desk.get(f"/api/content/nowhere/{on_main['id']}/1").status == 404


def test_only_the_current_desks_events_reach_the_page(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)
    _desks(desk, "create", "paper")

    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        _time.sleep(1.0)
        _desks(desk, "switch", "main")
        # Had main's new version reached this page, it would be queued ahead
        # of the switch; the first thing on the stream must be the switch.
        event = stream.next_event()

    assert event["type"] == "desk.changed"
    assert event["desk"] == "main"
    assert event["desks"] == ["main", "paper"]


def test_the_current_desk_survives_a_restart(desk, figures):
    _desks(desk, "create", "paper")
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)

    desk.restart()

    state = desk.state()
    assert state["desk"] == "paper"
    assert state["desks"] == ["main", "paper"]
    assert [s["name"] for s in state["sheets"]] == ["fit.svg"]


def test_a_data_directory_from_before_there_were_desks_becomes_the_main_desk(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sheet = desk.publish(fig).json()["sheet"]
    sid = sheet["id"]
    desk.post("/api/layout", {"op": "place", "sheet_id": sid, "x": 500, "y": 400})
    desk.stop()
    import shutil

    for piece in ("sheets.json", "layout.json", "content"):
        shutil.move(str(desk.desk_dir / piece), str(desk.data_dir / piece))
    shutil.rmtree(desk.data_dir / "desks")
    (desk.data_dir / "current.json").unlink(missing_ok=True)

    desk.start()

    state = desk.state()
    assert state["desk"] == "main"
    assert [s["id"] for s in state["sheets"]] == [sid]
    assert state["layout"]["sheets"][sid]["x"] == 500
    assert desk.get(state["sheets"][0]["content_url"]).text == SVG.format(color="red")
    assert not (desk.data_dir / "sheets.json").exists()


def test_an_empty_desk_can_be_taken_away_but_not_one_with_sheets_or_the_last_one(desk, figures):
    assert _desks(desk, "remove", "main").status == 400

    _desks(desk, "create", "paper")
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    desk.publish(fig)
    refused = _desks(desk, "remove", "paper")
    assert refused.status == 400
    assert "still has sheets" in refused.json()["error"]

    desk.post("/api/clear", {})
    resp = _desks(desk, "remove", "paper")
    assert resp.status == 200, resp.text
    assert resp.json() == {"desk": "main", "desks": ["main"]}
    assert not (desk.data_dir / "desks" / "paper").exists()


@pytest.mark.parametrize("name", ["", " ", "../etc", "a/b", "x" * 41, 7, None, "paper 1 "])
def test_a_desk_name_that_will_not_survive_a_url_or_a_directory_is_refused(desk, name):
    resp = desk.post("/api/desks", {"op": "create", "name": name})

    assert resp.status == 400
    assert desk.state()["desks"] == ["main"]


def test_creating_a_desk_that_exists_or_switching_to_one_that_does_not_is_a_clear_error(desk):
    assert _desks(desk, "create", "main").status == 400
    resp = _desks(desk, "switch", "nowhere")
    assert resp.status == 400
    assert "no desk called" in resp.json()["error"]


def test_desk_status_says_which_desk_is_out(desk, figures):
    _desks(desk, "create", "paper")

    proc = run_desk("status", port=desk.port, data_dir=desk.data_dir)

    assert proc.returncode == 0, proc.stderr
    assert "desk: paper  (also: main)" in proc.stdout


# --- 18: comments on a sheet ----------------------------------------------

from conftest import png  # noqa: E402

#: A matplotlib-style SVG: sized in points, drawn in viewBox units.
PLOT_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="460.8pt" height="345.6pt" '
    'viewBox="0 0 460.8 345.6"><rect width="460.8" height="345.6" fill="{color}"/></svg>'
)


def _comment(desk, op, **params):
    return desk.post("/api/comments", {"op": op, **params})


def _read(desk, sheet_id):
    """An agent reads every comment on a sheet, as `desk feedback` says it has."""
    [sheet] = [s for s in desk.sheets() if s["id"] == sheet_id]
    response = desk.post(
        "/api/feedback/given",
        {"sheet_id": sheet_id, "comment_ids": [c["id"] for c in sheet["comments"]]},
    )
    assert response.status == 200, response.text
    return response.json()["sheet"]


def _sheet_with_svg(desk, figures, name="fit.svg", color="red"):
    fig = figures / name
    fig.write_text(SVG.format(color=color))
    return fig, desk.publish(fig).json()["sheet"]


def test_a_comment_is_pinned_on_the_sheet_and_read_back_in_order(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)

    first = _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}, text="axis label is cut off")
    assert first.status == 200, first.text
    second = _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.5, "y": 0.5, "w": 0, "h": 0}, text="this point")
    assert second.status == 200, second.text

    [back] = desk.sheets()
    assert back["open_comments"] == 2
    one, two = back["comments"]
    assert one["text"] == "axis label is cut off"
    assert one["anchor"] == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}
    assert one["number"] == 1 and two["number"] == 2
    assert two["anchor"] == {"x": 0.5, "y": 0.5, "w": 0, "h": 0}
    assert one["resolved_at"] is None
    assert one["id"] != two["id"]
    assert back["natural_size"] == {"w": 100, "h": 60}


def test_a_comment_is_a_record_on_the_sheet_not_layout(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    desk.post("/api/layout", {"op": "place", "sheet_id": sheet["id"], "x": 300, "y": 200})
    before = desk.state()["layout"]

    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="whole sheet is too busy")

    assert desk.state()["layout"] == before
    index = _json.loads((desk.desk_dir / "sheets.json").read_text())
    [record] = index["sheets"]
    [stored] = record["comments"]
    assert set(stored) == {
        "id", "number", "kind", "version", "anchor", "text", "created_at", "resolved_at", "resolved_version",
        "given_version", "replies"
    }
    assert stored["kind"] == "comment" and stored["replies"] == []
    assert stored["anchor"] is None
    assert "comments" not in _json.dumps(before)


def test_a_comment_names_the_version_it_makes(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    fig.write_text(SVG.format(color="blue"))
    desk.publish(fig)

    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0, "y": 0, "w": 1, "h": 1}, text="here")
    [back] = desk.sheets()

    assert back["version"] == 1, "the first the user has said anything about"
    assert back["comments"][0]["version"] == 1 and back["comments"][0]["save"] == 2


def test_a_save_after_an_agent_read_a_comment_keeps_it_but_starts_with_none_open(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}, text="centre")
    _read(desk, sheet["id"])

    fig.write_text(SVG.format(color="blue"))
    with desk.events() as stream:
        desk.publish(fig)
        event = stream.await_event("sheet.saved")

    [back] = desk.sheets()
    assert back["version"] == 2
    assert back["open_comments"] == 0
    [comment] = back["comments"]
    assert comment["resolved_at"] is None
    assert comment["version"] == 1
    assert comment["anchor"] == {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}
    assert event["sheet"]["comments"][0]["version"] == 1


def test_comments_survive_trash_and_restore_and_a_restart(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0, "y": 0, "w": 0.5, "h": 0.5}, text="keep me")
    desk.post("/api/trash", {"sheet_id": sheet["id"]})

    assert desk.state()["trash"][0]["open_comments"] == 1
    desk.post("/api/restore", {"sheet_id": sheet["id"]})
    desk.restart()

    [back] = desk.sheets()
    assert [c["text"] for c in back["comments"]] == ["keep me"]
    assert back["open_comments"] == 1


def test_a_comment_keeps_the_version_it_was_made_on_past_the_cap(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.9, "y": 0.1, "w": 0.1, "h": 0.1}, text="made on v1")

    for i in range(21):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)

    [back] = desk.sheets()
    assert back["saves"] == [1] + list(range(3, 23)), "the last 20, plus the one the comment names"
    assert desk.get(f"/api/content/main/{sheet['id']}/1").text == SVG.format(color="red")
    assert desk.get(f"/api/content/main/{sheet['id']}/2").status == 404
    [comment] = back["comments"]
    assert comment["version"] == 1
    assert comment["natural_size"] == {"w": 100, "h": 60}


def test_a_comment_outlives_a_version_evicted_before_comments_held_one(desk, figures):
    """An index from before the store held commented versions can name one that is gone."""
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.9, "y": 0.1, "w": 0.1, "h": 0.1}, text="made on v1")
    fig.write_text(SVG.format(color="blue"))
    desk.publish(fig)
    desk.stop()
    _forget_version(desk, sheet["id"], 1)
    desk.start()

    [back] = desk.sheets()
    assert back["saves"] == [2]
    [comment] = back["comments"]
    assert comment["version"] == 1
    assert comment["natural_size"] is None, "the version is gone, so there is nothing to measure"
    assert back["natural_size"] == {"w": 100, "h": 60}


def _forget_version(desk, sheet_id, n):
    """What the store did before it held commented versions: drop the record
    and the file, and leave the comment naming it."""
    index_path = desk.desk_dir / "sheets.json"
    index = _json.loads(index_path.read_text())
    for record in index["sheets"]:
        if record["id"] == sheet_id:
            gone = [v for v in record["versions"] if v["n"] == n]
            record["versions"] = [v for v in record["versions"] if v["n"] != n]
            for v in gone:
                (desk.desk_dir / "content" / sheet_id / v["file"]).unlink()
    index_path.write_text(_json.dumps(index))


def test_resolving_keeps_the_comment_and_removing_drops_it(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    a = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="a").json()["sheet"]["comments"][0]["id"]
    b = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="b").json()["sheet"]["comments"][1]["id"]

    resolved = _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=a)
    assert resolved.status == 200, resolved.text
    [back] = desk.sheets()
    assert back["open_comments"] == 1
    assert back["comments"][0]["resolved_at"] is not None
    assert back["comments"][1]["resolved_at"] is None
    # Resolving again is harmless: the comment stays resolved.
    assert _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=a).status == 200

    removed = _comment(desk, "remove", sheet_id=sheet["id"], comment_id=b)
    assert removed.status == 200, removed.text
    [back] = desk.sheets()
    assert [c["id"] for c in back["comments"]] == [a]
    assert back["open_comments"] == 0


def test_a_comment_with_no_anchor_is_about_the_whole_sheet(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)

    resp = _comment(desk, "add", sheet_id=sheet["id"], text="needs a title")

    assert resp.status == 200, resp.text
    [comment] = resp.json()["sheet"]["comments"]
    assert comment["anchor"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"sheet_id": "ghost", "anchor": None, "text": "hi"},
        {"sheet_id": None, "anchor": None, "text": "hi"},
        {"sheet_id": 7, "anchor": None, "text": "hi"},
        {"anchor": None, "text": ""},
        {"anchor": None, "text": "   "},
        {"anchor": None, "text": 5},
        {"anchor": None},
        {"anchor": {"x": 1.2, "y": 0, "w": 0, "h": 0}, "text": "out"},
        {"anchor": {"x": -0.1, "y": 0, "w": 0, "h": 0}, "text": "out"},
        {"anchor": {"x": 0.8, "y": 0, "w": 0.5, "h": 0}, "text": "leaves the box"},
        {"anchor": {"x": 0, "y": 0.8, "w": 0, "h": 0.5}, "text": "leaves the box"},
        {"anchor": {"x": "left", "y": 0, "w": 0, "h": 0}, "text": "not a number"},
        {"anchor": {"x": 0, "y": 0, "w": 0}, "text": "missing h"},
        {"anchor": [0, 0, 1, 1], "text": "not an object"},
    ],
)
def test_a_comment_the_desk_cannot_make_is_refused_with_400(desk, figures, body):
    fig, sheet = _sheet_with_svg(desk, figures)
    body = {"op": "add", "sheet_id": sheet["id"], **body}

    resp = desk.post("/api/comments", body)

    assert resp.status == 400, resp.text
    assert resp.json()["error"]
    assert desk.sheets()[0]["comments"] == []


def test_resolving_or_removing_a_comment_that_is_not_there_is_400(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)

    for op in ("resolve", "remove"):
        resp = _comment(desk, op, sheet_id=sheet["id"], comment_id="nope")
        assert resp.status == 400, resp.text
        assert "nope" in resp.json()["error"]
    assert _comment(desk, "resolve", sheet_id="ghost", comment_id="nope").status == 400
    assert _comment(desk, "levitate", sheet_id=sheet["id"]).status == 400


def test_a_pdf_takes_an_anchored_comment_in_fractions_of_its_point_box(desk, figures):
    fig = figures / "paper.pdf"
    fig.write_bytes(pdf((200, 100)))
    sheet = desk.publish(fig).json()["sheet"]

    added = _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.5, "y": 0.25, "w": 0.25, "h": 0.5}, text="axis")
    assert added.status == 200
    comment = added.json()["sheet"]["comments"][0]
    assert comment["anchor"] == {"x": 0.5, "y": 0.25, "w": 0.25, "h": 0.5}
    assert added.json()["sheet"]["natural_size"] == {"w": 200, "h": 100}


BOX = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}
PASSAGE = {"quote": "hi", "before": "", "after": ""}
ELEMENT = {"element": "<p>", "nth": 0, "text": "hi", "before": "", "after": "", "x": 0.5, "y": 0.5, "w": 0, "h": 0}


@pytest.mark.parametrize(
    "name, data, takes, refuses",
    [
        ("a.svg", SVG.format(color="red").encode(), [BOX], [PASSAGE, ELEMENT]),
        ("a.png", PNG, [BOX], [PASSAGE, ELEMENT]),
        ("a.pdf", paper(["hi"]), [BOX, PASSAGE], [ELEMENT]),
        ("a.html", b"<p>hi</p>", [PASSAGE, ELEMENT], [BOX]),
        ("a.md", b"hi", [PASSAGE, ELEMENT], [BOX]),
    ],
)
def test_each_kind_takes_the_anchors_that_mean_something_on_it(desk, figures, name, data, takes, refuses):
    (figures / name).write_bytes(data)
    sid = desk.publish(figures / name).json()["sheet"]["id"]

    for anchor in [None, *takes]:
        added = _comment(desk, "add", sheet_id=sid, anchor=anchor, text="here")
        assert added.status == 200, added.text
        assert added.json()["sheet"]["comments"][-1]["anchor"] == anchor
    for anchor in refuses:
        refused = _comment(desk, "add", sheet_id=sid, anchor=anchor, text="here")
        assert refused.status == 400, anchor
        assert "whole sheet" in refused.json()["error"], "it says what can be done instead"
    assert desk.sheets()[0]["open_comments"] == 1 + len(takes)


@pytest.mark.parametrize(
    "anchor",
    [
        {**PASSAGE, "quote": ""},
        {**PASSAGE, "quote": " \u2014 "},
        {**PASSAGE, "quote": 7},
        {**PASSAGE, "quote": "far too long " * 1000},
        {**PASSAGE, "before": ["hi"]},
        {**ELEMENT, "element": "p"},
        {**ELEMENT, "nth": -1},
        {**ELEMENT, "nth": 1.5},
        {**ELEMENT, "after": 7},
        {**ELEMENT, "x": 2},
        {"element": "<p>", "nth": 0, "text": "hi"},
    ],
)
def test_a_passage_or_an_element_that_says_nothing_is_refused(desk, figures, anchor):
    (figures / "a.html").write_text("<p>hi</p>")
    sid = desk.publish(figures / "a.html").json()["sheet"]["id"]

    refused = _comment(desk, "add", sheet_id=sid, anchor=anchor, text="here")

    assert refused.status == 400, refused.text
    assert refused.json()["error"]
    assert desk.sheets()[0]["comments"] == []


def _in_file(desk, fig, anchor):
    """Where the desk says an anchor is in the file it was made on."""
    sid = desk.publish(fig).json()["sheet"]["id"]
    added = _comment(desk, "add", sheet_id=sid, anchor=anchor, text="here")
    assert added.status == 200, added.text
    return added.json()["sheet"]["comments"][-1]["in_file"]


def _passage(quote, before="", after=""):
    return {"quote": quote, "before": before, "after": after}


NOTES = """# Plan

The first pass keeps **every guide** that
clears [the filter](https://example.org/keeps).

- one
- two, with `x < y`

It works. It works.

| gene | effect |
|------|-------:|
| TP53 | 1.20 |

It works.
"""


@pytest.mark.parametrize(
    "quote, before, after, first, last",
    [
        ("every guide", "", "", 3, 3),
        ("keeps every guide that clears the filter.", "", "", 3, 4),  # over markup and a line break
        ("one\ntwo, with x < y", "", "", 6, 7),
        ("TP53\t1.20", "", "", 13, 13),
        ("It works.", "with x < y", "It works.", 9, 9),
        ("It works.", "TP53 1.20", "", 15, 15),  # told apart by what is around it
        ("words the file does not have", "", "", None, None),
    ],
)
def test_a_passage_of_markdown_has_the_lines_it_is_written_on(desk, figures, quote, before, after, first, last):
    fig = figures / "notes.md"
    fig.write_text(NOTES)

    lines = _in_file(desk, fig, _passage(quote, before, after))

    assert lines == (first and {"unit": "line", "first": first, "last": last})


def test_a_passage_or_an_element_of_html_has_the_line_it_is_written_on(desk, figures):
    fig = figures / "app.html"
    fig.write_text(
        "<title>Dose</title>\n<p>Move the <b>slider</b> &amp; wait.</p>\n"
        '<button id="go">Run</button>\n<p>one</p>\n<p>two</p>\n'
        "<script>\ndocument.body.append('Made by a script')\n</script>\n"
    )

    assert _in_file(desk, fig, _passage("Move the slider & wait")) == {"unit": "line", "first": 2, "last": 2}
    assert _in_file(desk, fig, _passage("Made by a script")) is None, "not words in the file, only in the code"
    assert _in_file(desk, fig, {**ELEMENT, "element": '<button id="go">', "text": "Run"})["first"] == 3
    assert _in_file(desk, fig, {**ELEMENT, "element": "<p>", "nth": 2, "text": "two"})["first"] == 5
    assert _in_file(desk, fig, {**ELEMENT, "element": '<div class="made">', "text": ""}) is None


@pytest.mark.parametrize(
    "name, source, quote, line",
    [
        ("a.html", "<h2>Methods and data</h2>\n", "METHODS AND DATA", 1),  # in capitals by its style
        ("a.html", "<p>a\n50 &mu;m scale bar</p>\n", "50 μm scale", 2),
        ("a.md", "See\n\n<https://example.org/a> for more.\n", "https://example.org/a for more", 3),
        ("a.md", "a\n\n[one](https://doi.org/10.1016/S0896(02)00820-6) and two\n", "one and two", 3),
        ("a.md", "a\n\n" + "long " * 20 + "claim[^note] " + "after " * 20 + "\n\n[^note]: x\n",
         "long " * 20 + "claim1 " + "after " * 20, 3),
        ("a.md", "a\n\nevery animal.[^theta] It held\n\n[^theta]: x\n", "every animal. It held", 3),
        ("a.md", "a\n\nSee [Smith et al.][smith] for the rig\n\n[smith]: https://example.org\n", "et al. for the rig", 3),
        ("a.md", "a\n\nthe cell x[0][i] of it\n", "cell x[0][i] of", 3),  # stands for nothing
        ("a.md", "Take $i<j$ and\n\nthe words after\n\n> it\n", "the words after", 3),  # no tag
        ("a.md", 'a\n\nan <abbr title="x > y"\nclass=k>LFP</abbr> trace\n', "LFP trace", 4),
    ],
)
def test_words_are_found_however_the_source_spells_them(desk, figures, name, source, quote, line):
    fig = figures / name
    fig.write_text(source)

    assert _in_file(desk, fig, _passage(quote.strip())) == {"unit": "line", "first": line, "last": line}


def test_a_file_full_of_what_is_nearly_markup_is_read_in_no_time(desk, figures):
    fig = figures / "a.md"
    notes = "".join(f"[^{n}]: x\n" for n in range(20_000))
    fig.write_text("p <a" + "  b" * 400 + "\n\n" + "[x" * 400 + "\n\nthe words\n\n" + notes)

    assert _in_file(desk, fig, _passage("the words"))["first"] == 5


def test_a_thing_a_script_made_has_no_line(desk, figures):
    # Its text is in the bundle, and here in the style too, but neither is
    # where it is written.
    fig = figures / "app.html"
    fig.write_text("<style>\np { opacity: 0.5 }\n</style>\n<div id=root></div>\n<script>b('Run it', 0.5)</script>\n")

    for text in ("Run it", "0.5"):
        assert _in_file(desk, fig, {**ELEMENT, "element": '<b class="made">', "text": text}) is None


def test_an_anchor_on_a_pdf_has_its_page(desk, figures):
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["The first page ends"], ["and the second begins.", "More."], ["The third."]))
    sheet = desk.publish(fig).json()["sheet"]

    assert _in_file(desk, fig, _passage("second begins")) == {"unit": "page", "first": 2, "last": 2}
    assert _in_file(desk, fig, _passage("ends\nand the")) == {"unit": "page", "first": 1, "last": 2}
    height = sheet["natural_size"]["h"]
    box = {"x": 0.1, "y": (sheet["pages"][2]["y"] + 72) / height, "w": 0.1, "h": 10 / height}
    assert _in_file(desk, fig, box) == {"unit": "page", "first": 3, "last": 3}


def test_a_comment_on_words_counts_for_as_long_as_the_words_are_there(desk, figures):
    # An agent works through the comments on a document one edit at a time,
    # and every edit is a save. The comments it has not reached yet are
    # still waiting; the one it has rewritten is not.
    fig = figures / "notes.md"
    fig.write_text("alpha one\n\nbeta two\n")
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor=_passage("alpha one"), text="rename")
    _comment(desk, "add", sheet_id=sid, anchor=_passage("beta two"), text="cut")
    _comment(desk, "add", sheet_id=sid, anchor=None, text="shorter")
    _read(desk, sid)

    fig.write_text("gamma one\n\nnew\n\nbeta two\n")
    second = desk.publish(fig).json()["sheet"]
    assert [c["open_on"] for c in second["comments"]] == [[1], [1, 2], [1]]
    assert second["open_comments"] == 1
    moved = second["comments"][1]
    assert (moved["in_file"]["first"], moved["in_file_now"]["first"]) == (3, 5)

    fig.write_text("alpha one\n")
    third = desk.publish(fig).json()["sheet"]
    assert [c["open_on"] for c in third["comments"]] == [[1], [1, 2], [1]], "gone is dealt with, even if it comes back"
    assert third["open_comments"] == 0


def test_a_comment_is_not_met_by_a_save_nobody_could_read(desk, figures):
    # A script that takes its time leaves a file cut off for a while, or full of
    # bytes that are not text yet, and the desk can take that for a save.
    notes, fig = figures / "notes.md", figures / "paper.pdf"
    drawn = paper(["alpha one"])
    for path, whole, partial in ((notes, b"alpha one\n", b"\xff\xfe\x00"), (fig, drawn, drawn[:60])):
        path.write_bytes(whole)
        sid = desk.publish(path).json()["sheet"]["id"]
        _comment(desk, "add", sheet_id=sid, anchor=_passage("alpha one"), text="rename")
        _read(desk, sid)
        for data in (partial, whole):
            path.write_bytes(data)
            sheet = desk.publish(path).json()["sheet"]
        [comment] = sheet["comments"]
        assert comment["open_on"] == [1, 2, 3] and sheet["open_comments"] == 1


def test_a_word_that_is_rewritten_is_gone_though_it_is_elsewhere_too(desk, figures):
    fig = figures / "notes.md"
    fig.write_text("The fit is fast on every machine.\n\n    # a fast fit\n\n| TP53 | 1.20 |\n|---|---|\n| MYC | 0.31 |\n")
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor=_passage("fast", "The fit is", "on every machine."), text="how fast?")
    _comment(desk, "add", sheet_id=sid, anchor=_passage("fast", "The fit is", "on every"), text="#question how fast?")
    _comment(desk, "add", sheet_id=sid, anchor=_passage("TP53", "a fast fit", "1.20 MYC"), text="which?")
    _read(desk, sid)

    fig.write_text("It takes 3 s on every machine.\n\n    # a fast fit\n\n| TP53 | 1.44 |\n|---|---|\n| MYC | 0.29 |\n")
    met, asked, unmet = desk.publish(fig).json()["sheet"]["comments"]

    assert met["open_on"] == [1], "what is left is another one"
    assert asked["open_on"] == [1, 2] and asked["in_file_now"] is None, "nor is the question sent there"
    assert unmet["open_on"] == [1, 2] and unmet["in_file_now"]["first"] == 5, "the numbers by it are not it"


def test_a_comment_on_a_thing_on_a_page_counts_for_as_long_as_the_thing_is_there(desk, figures):
    fig = figures / "app.html"
    fig.write_text('<h1>Dose</h1>\n<button class="go">Run</button>\n<canvas id="c"></canvas>\n')
    sid = desk.publish(fig).json()["sheet"]["id"]
    on = lambda tag, text: {**ELEMENT, "element": tag, "text": text}
    _comment(desk, "add", sheet_id=sid, anchor=on('<button class="go">', "Run"), text="bigger")
    _comment(desk, "add", sheet_id=sid, anchor=on('<canvas id="c">', ""), text="log scale")
    _comment(desk, "add", sheet_id=sid, anchor=None, text="shorter")
    _read(desk, sid)

    fig.write_text('<h1>Dose</h1>\n<button class="go wide">Run</button>\n<canvas id="c"></canvas>\n')
    second = desk.publish(fig).json()["sheet"]
    assert [c["open_on"] for c in second["comments"]] == [[1, 2], [1, 2], [1]]

    fig.write_text('<h1>Dose</h1>\n<button class="go wide">Start</button>\n<svg id="c"></svg>\n')
    third = desk.publish(fig).json()["sheet"]
    assert [c["open_on"] for c in third["comments"]] == [[1, 2], [1, 2], [1]]


def test_a_chart_drawn_again_at_another_size_is_still_that_chart(desk, figures):
    chart = '<svg width="{0}pt" height="300pt" viewBox="0 0 {0} 300" version="1.1"><path d="M0 0"/></svg>'
    fig = figures / "report.html"
    fig.write_text("<h2>Loss</h2>\n" + chart.format(400.8))
    sid = desk.publish(fig).json()["sheet"]["id"]
    tag = chart.format(400.8).split("<path")[0]
    _comment(desk, "add", sheet_id=sid, anchor={**ELEMENT, "element": tag, "text": ""}, text="log scale")
    _read(desk, sid)

    fig.write_text("<h2>Loss</h2>\n" + chart.format(403.2))
    assert desk.publish(fig).json()["sheet"]["comments"][0]["open_on"] == [1, 2]

    fig.write_text("<h2>Loss</h2>\n<p>It fell.</p>\n")
    assert desk.publish(fig).json()["sheet"]["comments"][0]["open_on"] == [1, 2]


def test_a_comment_on_what_a_script_wrote_stays_until_it_is_resolved(desk, figures):
    # The words are not in the file, so no save of the file can be seen to
    # have lost them. A component built from React is all words like these.
    fig = figures / "react.html"
    fig.write_text("<div id=root></div><script>render('Saturates')</script>")
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor=_passage("Saturates above ten"), text="says who?")
    _comment(desk, "add", sheet_id=sid, anchor={**ELEMENT, "element": "<b>", "text": "Reset"}, text="bigger")

    fig.write_text("<div id=root></div><script>render('Levels off')</script>")
    second = desk.publish(fig).json()["sheet"]

    assert [c["open_on"] for c in second["comments"]] == [[1, 2], [1, 2]]


def test_comments_on_words_and_things_survive_a_restart(desk, figures):
    fig = figures / "app.html"
    fig.write_text("<p>hi</p>")
    sid = desk.publish(fig).json()["sheet"]["id"]
    for anchor in (PASSAGE, ELEMENT):
        _comment(desk, "add", sheet_id=sid, anchor=anchor, text="keep me")
    before = desk.sheets()[0]["comments"]

    desk.restart()

    assert desk.sheets()[0]["comments"] == before
    assert [c["anchor"] for c in before] == [PASSAGE, ELEMENT]


def test_a_box_on_a_pdf_stays_on_its_page_when_there_are_more_of_them(desk, figures):
    # A question outlives the version it was asked on, and a paper that is
    # built again is seldom the same length.
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["One."], ["Two."]))
    sheet = desk.publish(fig).json()["sheet"]
    top, height = sheet["pages"][1]["y"], sheet["natural_size"]["h"]
    box = {"x": 0.5, "y": (top + 396) / height, "w": 0.1, "h": 79.2 / height}
    asked = _comment(desk, "add", sheet_id=sheet["id"], anchor=box, text="#question why here?")
    assert asked.json()["sheet"]["comments"][0]["moved"] == {}

    fig.write_bytes(paper(["One."], ["Two."], ["Three."], ["Four."]))
    longer = desk.publish(fig).json()["sheet"]
    [comment] = longer["comments"]
    now = comment["moved"]["2"]
    assert comment["anchor"] == box, "the record is what was drawn"
    assert abs(now["y"] * longer["natural_size"]["h"] - (top + 396)) < 0.01, "the same place on page 2"
    assert comment["in_file_now"] == {"unit": "page", "first": 2, "last": 2}
    assert "on v1 — page 2, " in _feedback(desk, cwd=figures).stdout

    fig.write_bytes(paper(["One."]))
    [comment] = desk.publish(fig).json()["sheet"]["comments"]
    assert comment["moved"]["3"] is None and comment["in_file_now"] is None
    assert "a page no longer in it (page 2 on v1)" in _feedback(desk, cwd=figures).stdout


def test_a_box_on_a_pdf_keeps_its_part_of_a_page_that_changes_size(desk, figures):
    fig = figures / "fig.pdf"
    fig.write_bytes(pdf((800, 600)))
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.7, "y": 0.7, "w": 0.1, "h": 0.1}, text="#question why?")

    fig.write_bytes(pdf((400, 300)))
    [comment] = desk.publish(fig).json()["sheet"]["comments"]

    assert comment["moved"]["2"] == pytest.approx({"x": 0.7, "y": 0.7, "w": 0.1, "h": 0.1})


def test_desk_feedback_measures_a_box_on_a_pdf_where_it_is_now(desk, figures):
    fig = figures / "fig.pdf"
    fig.write_bytes(pdf((600, 800), (600, 800)))
    sheet = desk.publish(fig).json()["sheet"]
    box = {"x": 0.4, "y": 640 / sheet["natural_size"]["h"], "w": 0.1, "h": 80 / sheet["natural_size"]["h"]}
    _comment(desk, "add", sheet_id=sheet["id"], anchor=box, text="#question why?")

    fig.write_bytes(pdf((600, 800)))
    desk.publish(fig)
    out = _feedback(desk, cwd=figures).stdout

    assert "y 0.800–0.900" in out and "points on v2: x 240–300, y 640–720 (of 600×800)" in out


def test_a_comment_on_a_trashed_sheet_is_refused(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    desk.post("/api/trash", {"sheet_id": sheet["id"]})

    resp = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="too late")

    assert resp.status == 400
    assert "trash" in resp.json()["error"]


def test_a_comment_can_be_made_on_a_sent_sheet_and_stays_here(desk):
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]

    resp = _comment(desk, "add", sheet_id=sent["id"], anchor={"x": 0, "y": 0, "w": 0.5, "h": 0.5}, text="for alice")
    assert resp.status == 200, resp.text

    again = desk.send("alice-mac", ALICE_PATH, SVG.format(color="blue").encode()).json()["sheet"]
    assert again["version"] == 2
    assert [c["text"] for c in again["comments"]] == ["for alice"]
    assert again["origin"] == "alice-mac"


def test_one_file_on_two_desks_has_two_independent_comment_sets(desk, figures):
    fig, on_main = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=on_main["id"], anchor=None, text="on main")
    _desks(desk, "create", "paper")
    on_paper = desk.publish(fig).json()["sheet"]

    assert on_paper["comments"] == []
    _comment(desk, "add", sheet_id=on_paper["id"], anchor=None, text="on paper")

    assert [c["text"] for c in desk.sheets()[0]["comments"]] == ["on paper"]
    _desks(desk, "switch", "main")
    assert [c["text"] for c in desk.sheets()[0]["comments"]] == ["on main"]


def test_a_damaged_comment_is_dropped_on_load_and_the_rest_survive(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="fine")
    desk.stop()
    index_path = desk.desk_dir / "sheets.json"
    index = _json.loads(index_path.read_text())
    index["sheets"][0]["comments"] += [
        "not a record",
        {"id": "x"},
        {"id": "y", "version": "one", "anchor": None, "text": "bad version", "created_at": 1, "resolved_at": None},
        {"id": "z", "version": 1, "anchor": {"x": 2, "y": 0, "w": 0, "h": 0}, "text": "bad anchor", "created_at": 1, "resolved_at": None},
        {"id": "w", "version": 1, "anchor": None, "text": "", "created_at": 1, "resolved_at": None},
    ]
    index_path.write_text(_json.dumps(index))
    desk.start()

    [back] = desk.sheets()
    assert [c["text"] for c in back["comments"]] == ["fine"]
    assert desk.publish(fig).status == 200

    desk.stop()
    index = _json.loads(index_path.read_text())
    index["sheets"][0]["comments"] = "nonsense"
    index_path.write_text(_json.dumps(index))
    desk.start()
    assert desk.sheets()[0]["comments"] == []


def test_every_comment_change_emits_the_sheet_and_no_layout(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    desk.post("/api/layout", {"op": "place", "sheet_id": sheet["id"], "x": 300, "y": 400})

    with desk.events() as stream:
        cid = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="one").json()["sheet"]["comments"][0]["id"]
        added = stream.await_event("sheet.changed")
        _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=cid)
        resolved = stream.await_event("sheet.changed")
        _comment(desk, "remove", sheet_id=sheet["id"], comment_id=cid)
        removed = stream.await_event("sheet.changed")

    assert added["sheet"]["open_comments"] == 1
    assert resolved["sheet"]["open_comments"] == 0
    assert resolved["sheet"]["comments"][0]["resolved_at"] is not None
    assert removed["sheet"]["comments"] == []
    for event in (added, resolved, removed):
        assert "layout" not in event
        assert event["sheet"]["id"] == sheet["id"]
    after = desk.state()["layout"]["sheets"][sheet["id"]]
    assert (after["x"], after["y"]) == (300, 400)


def test_the_natural_size_comes_from_the_stored_bytes(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(640, 480))
    plot = figures / "plot.svg"
    plot.write_text(PLOT_SVG.format(color="red"))
    broken = figures / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n not really")

    sizes = {}
    for fig in (raster, plot, broken):
        sizes[fig.name] = desk.publish(fig).json()["sheet"]["natural_size"]

    assert sizes["raster.png"] == {"w": 640, "h": 480}
    assert sizes["plot.svg"] == {"w": 460.8, "h": 345.6}
    assert sizes["broken.png"] is None


# --- 19: feedback for the agent -------------------------------------------


def _feedback(desk, *args, cwd=None):
    return run_desk("feedback", *args, cwd=cwd, port=desk.port, data_dir=desk.data_dir)


def test_desk_feedback_reports_every_open_comment_with_where_it_is(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(640, 480))
    sid = desk.publish(raster).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.75, "y": 0.1, "w": 0.2, "h": 0.1}, text="the legend covers the data")
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.1, "y": 0.5, "w": 0, "h": 0}, text="this outlier\nis it real?")
    done = _comment(desk, "add", sheet_id=sid, anchor=None, text="done already").json()["sheet"]["comments"][2]["id"]
    _comment(desk, "resolve", sheet_id=sid, comment_id=done)
    _comment(desk, "add", sheet_id=sid, anchor=None, text="needs a title")
    quiet = figures / "quiet.svg"
    quiet.write_text(SVG.format(color="red"))
    desk.publish(quiet)
    binned = figures / "binned.svg"
    binned.write_text(SVG.format(color="blue"))
    binned_id = desk.publish(binned).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=binned_id, anchor=None, text="in the trash")
    desk.post("/api/trash", {"sheet_id": binned_id})

    proc = _feedback(desk, cwd=figures)

    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert str(raster) in out
    assert "v1 · 3 open comments · 640×480 px" in out
    assert "#1  on v1 — upper right" in out
    assert "fractions: x 0.750–0.950, y 0.100–0.200" in out
    assert "pixels on v1: x 480–608, y 48–96 (of 640×480)" in out
    assert "the legend covers the data" in out
    assert "#2  on v1 — left edge, middle" in out
    assert "fractions: x 0.100, y 0.500 (a point)" in out
    assert "pixels on v1: x 64, y 240 (of 640×480)" in out
    assert "      this outlier\n      is it real?" in out
    assert "#4  on v1 — whole sheet" in out
    assert "needs a title" in out
    assert "done already" not in out, "resolved comments are not feedback"
    assert str(quiet) not in out, "a sheet with nothing open is not reported"
    assert "in the trash" not in out and str(binned) not in out


def test_desk_feedback_says_where_in_the_file_words_are(desk, figures):
    fig = figures / "notes.md"
    fig.write_text(NOTES)
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor=_passage("keeps every guide that clears the filter."), text="which filter?")
    _comment(desk, "add", sheet_id=sid, anchor=_passage("TP53 1.20"), text="#question from which run?")

    out = _feedback(desk, cwd=figures).stdout
    assert "#1  on v1 — lines 3–4" in out
    assert "“keeps every guide that clears the filter.”" in out
    assert "which filter?" in out
    assert "line 13" in out and "“TP53 1.20”" in out
    assert "fractions" not in out and "pixels" not in out

    fig.write_text("# Plan\n\nA line more.\n" + NOTES[7:].replace("1.20", "1.50"))
    desk.publish(fig)
    moved = _feedback(desk, cwd=figures).stdout
    assert "lines 5–6 (lines 3–4 on v1)" in moved
    assert "words no longer in it" in moved

    report = _json.loads(_feedback(desk, "--json", cwd=figures).stdout)
    comment = report["sheets"][0]["comments"][0]
    assert comment["in_file"] == {"unit": "line", "first": 5, "last": 6}
    assert comment["in_file_on_version"] == {"unit": "line", "first": 3, "last": 4}


def test_desk_feedback_says_which_thing_on_a_page(desk, figures):
    fig = figures / "app.html"
    fig.write_text('<h1>Dose</h1>\n<button id="go">Run</button>\n<div id="root"></div>\n<script>go()</script>\n')
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={**ELEMENT, "element": '<button id="go">', "text": "Run"}, text="bigger")
    _comment(desk, "add", sheet_id=sid, anchor=_passage("Half-life 4 h"), text="from where?")

    out = _feedback(desk, cwd=figures).stdout

    assert '#1  on v1 — line 2, <button id="go">, centre' in out and "“Run”" in out
    assert "a script puts them on the page" in out and "“Half-life 4 h”" in out


def test_desk_feedback_tells_one_inlined_picture_from_another(desk, figures):
    # They are all alike as far as their tags are kept.
    fig = figures / "report.md"
    fig.write_text("".join(f"![]({'data:image/png;base64,' + 'iVBOR' * 60 + str(n)})\n\n" for n in range(3)))
    sid = desk.publish(fig).json()["sheet"]["id"]
    tag = '<img src="data:image/png;base64,' + "iVBOR" * 60
    _comment(desk, "add", sheet_id=sid, anchor={**ELEMENT, "element": tag[:200], "nth": 1, "text": ""}, text="bigger")

    out = _feedback(desk, cwd=figures).stdout

    assert '#1  on v1 — number 2 of its kind on the page, <img src="data:image/png…, centre' in out
    assert "iVBOR" not in out


def test_half_an_emoji_does_not_take_the_whole_report_with_it(desk, figures):
    # The page keeps the first so many characters, and counts an emoji as two.
    fig = figures / "app.html"
    fig.write_text("<p>all good</p>\n")
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={**ELEMENT, "element": "<p>", "text": "all good \ud83d"}, text="is it?")

    proc = _feedback(desk, cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert "“all good”" in proc.stdout and "is it?" in proc.stdout


def test_desk_feedback_says_which_page_of_a_pdf_and_where_on_it(desk, figures):
    fig = figures / "paper.pdf"
    fig.write_bytes(paper(["One."], ["Two is here."]))
    sheet = desk.publish(fig).json()["sheet"]
    top, height = sheet["pages"][1]["y"], sheet["natural_size"]["h"]
    box = {"x": 306 / 612, "y": (top + 396) / height, "w": 61.2 / 612, "h": 79.2 / height}
    _comment(desk, "add", sheet_id=sheet["id"], anchor=box, text="crop this")
    _comment(desk, "add", sheet_id=sheet["id"], anchor=_passage("Two is here."), text="is it?")

    out = _feedback(desk, cwd=figures).stdout

    assert "#1  on v1 — page 2, middle right" in out or "#1  on v1 — page 2, centre" in out, out
    assert "points on page 2: x 306–367, y 396–475 (of 612×792)" in out, "of that page, not of the stack"
    assert "#2  on v1 — page 2" in out and "“Two is here.”" in out


def test_desk_feedback_json_is_the_same_report_as_one_object(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(640, 480))
    sid = desk.publish(raster).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.5, "y": 0.5, "w": 0.25, "h": 0.25}, text="here")
    _comment(desk, "add", sheet_id=sid, anchor=None, text="everywhere")

    proc = _feedback(desk, "--json", cwd=figures)

    assert proc.returncode == 0, proc.stderr
    report = _json.loads(proc.stdout)
    assert report["desk"] == "main"
    [sheet] = report["sheets"]
    assert sheet["source_path"] == str(raster)
    assert sheet["origin"] is None
    assert sheet["version"] == 1
    assert sheet["natural_size"] == {"w": 640, "h": 480}
    here, everywhere = sheet["comments"]
    assert set(here) >= {"id", "version", "anchor", "pixels", "location", "text"}
    assert here["anchor"] == {"x": 0.5, "y": 0.5, "w": 0.25, "h": 0.25}
    assert here["pixels"] == {"x": 320, "y": 240, "w": 160, "h": 120}
    assert here["location"] == "centre"
    assert here["text"] == "here"
    assert everywhere["anchor"] is None
    assert everywhere["pixels"] is None
    assert everywhere["location"] == "whole sheet"


def test_desk_feedback_converts_svg_fractions_against_the_viewbox(desk, figures):
    plot = figures / "plot.svg"
    plot.write_text(PLOT_SVG.format(color="red"))
    sid = desk.publish(plot).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.5, "y": 0.25, "w": 0.25, "h": 0.5}, text="x axis")

    proc = _feedback(desk, str(plot), "--json")

    assert proc.returncode == 0, proc.stderr
    [sheet] = _json.loads(proc.stdout)["sheets"]
    assert sheet["natural_size"] == {"w": 460.8, "h": 345.6}
    assert sheet["comments"][0]["pixels"] == {"x": 230, "y": 86, "w": 115, "h": 173}
    text = _feedback(desk, str(plot)).stdout
    assert "460.8×345.6 px" in text
    assert "pixels on v1: x 230–346, y 86–259" in text


def test_desk_feedback_omits_comments_an_agent_read_before_the_last_save(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(100, 100))
    sid = desk.publish(raster).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}, text="corner")
    _read(desk, sid)
    raster.write_bytes(png(200, 300))
    desk.publish(raster)

    proc = _feedback(desk, "--json", cwd=figures)
    assert proc.returncode == 0, proc.stderr
    assert _json.loads(proc.stdout)["sheets"] == []
    [sheet] = desk.sheets()
    assert sheet["comments"][0]["version"] == 1
    assert sheet["comments"][0]["resolved_at"] is None
    assert desk.get(sheet["history"][0]["content_url"]).body == png(100, 100)


def test_desk_feedback_omits_legacy_comments_whose_version_is_no_longer_retained(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(100, 100))
    sid = desk.publish(raster).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0, "y": 0, "w": 0.5, "h": 0.5}, text="early")
    _read(desk, sid)
    raster.write_bytes(png(200, 200))
    desk.publish(raster)
    # A comment holds its version now; an index from before that can still name a gone one.
    desk.stop()
    _forget_version(desk, sid, 1)
    desk.start()

    proc = _feedback(desk, "--json", cwd=figures)
    assert proc.returncode == 0, proc.stderr
    assert _json.loads(proc.stdout)["sheets"] == []
    assert desk.sheets()[0]["comments"][0]["version"] == 1


def test_desk_feedback_still_reports_fractions_when_the_size_cannot_be_read(desk, figures):
    broken = figures / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n not really a png")
    sid = desk.publish(broken).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}, text="blurry")
    notes = figures / "notes.md"
    notes.write_text("# hi\n")
    nid = desk.publish(notes).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=nid, anchor=None, text="shorter")

    proc = _feedback(desk, cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert "natural size not available" in proc.stdout
    assert "fractions: x 0.100–0.300, y 0.100–0.300" in proc.stdout
    assert "pixels: not available — the desk could not read a width and height from this .png" in proc.stdout
    assert "#1  on v1 — whole sheet" in proc.stdout and "shorter" in proc.stdout


def test_desk_feedback_names_the_origin_of_a_sent_sheet(desk):
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    _comment(desk, "add", sheet_id=sent["id"], anchor={"x": 0.9, "y": 0.9, "w": 0.1, "h": 0.1}, text="for alice")

    proc = _feedback(desk, "--all")

    assert proc.returncode == 0, proc.stderr
    assert ALICE_PATH in proc.stdout
    assert "from alice-mac — a copy" in proc.stdout
    assert "pixels on v1: x 90–100, y 54–60" in proc.stdout
    [sheet] = _json.loads(_feedback(desk, ALICE_PATH, "--json").stdout)["sheets"]
    assert sheet["origin"] == "alice-mac"


def test_desk_feedback_with_a_path_resolves_it_the_way_present_does(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor=None, text="only this one")
    other = figures / "other.svg"
    other.write_text(SVG.format(color="blue"))
    oid = desk.publish(other).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=oid, anchor=None, text="not this one")

    proc = _feedback(desk, "fit.svg", cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert "only this one" in proc.stdout
    assert "not this one" not in proc.stdout


def test_desk_feedback_with_nothing_open_says_so_and_exits_zero(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    proc = _feedback(desk, cwd=figures)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == f"no open feedback under {figures} (desk feedback --all for the whole desk)"
    assert _feedback(desk, "--all").stdout.strip() == "no open feedback"

    cid = _comment(desk, "add", sheet_id=sid, anchor=None, text="x").json()["sheet"]["comments"][0]["id"]
    _comment(desk, "resolve", sheet_id=sid, comment_id=cid)
    proc = _feedback(desk, str(fig))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "no open feedback"
    assert _json.loads(_feedback(desk, "--json", cwd=figures).stdout)["sheets"] == []


def test_desk_feedback_is_scoped_to_what_this_agent_put_up(desk, figures, tmp_path):
    """A desk holds many sheets; the user is commenting on the ones the agent
    just made. Bare `desk feedback` is the working directory, newest first;
    the whole desk is `--all`."""
    mine = figures / "fit.svg"
    mine.write_text(SVG.format(color="red"))
    mine_id = desk.publish(mine).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=mine_id, anchor=None, text="mine, older")
    newer = figures / "nested" / "hist.svg"
    newer.parent.mkdir()
    newer.write_text(SVG.format(color="blue"))
    newer_id = desk.publish(newer).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=newer_id, anchor=None, text="mine, newer")
    elsewhere = tmp_path / "other-project" / "old.svg"
    elsewhere.parent.mkdir()
    elsewhere.write_text(SVG.format(color="green"))
    other_id = desk.publish(elsewhere).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=other_id, anchor=None, text="someone else's project")
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    _comment(desk, "add", sheet_id=sent["id"], anchor=None, text="a copy from alice")

    proc = _feedback(desk, cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert "mine, newer" in proc.stdout and "mine, older" in proc.stdout
    assert proc.stdout.index("mine, newer") < proc.stdout.index("mine, older"), "newest first"
    assert "someone else's project" not in proc.stdout
    assert "a copy from alice" not in proc.stdout
    scoped = _json.loads(_feedback(desk, "--json", cwd=figures).stdout)
    assert scoped["under"] == str(figures)
    assert [s["source_path"] for s in scoped["sheets"]] == [str(newer), str(mine)]

    everything = _feedback(desk, "--all", cwd=figures).stdout
    for text in ("mine, newer", "mine, older", "someone else's project", "a copy from alice"):
        assert text in everything
    assert "under" not in _json.loads(_feedback(desk, "--all", "--json", cwd=figures).stdout)

    # The directory can be named outright, as present's --in names one.
    proc = _feedback(desk, "--in", str(elsewhere.parent))
    assert "someone else's project" in proc.stdout and "mine" not in proc.stdout


def test_desk_feedback_for_a_path_that_is_not_a_sheet_exits_nonzero(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))

    proc = _feedback(desk, str(fig))

    assert proc.returncode != 0
    assert "is not a sheet on the desk" in proc.stderr
    assert str(fig) in proc.stderr


def test_desk_feedback_never_starts_the_server(free_port, tmp_path):
    proc = run_desk(
        "feedback", port=free_port, data_dir=tmp_path / "never",
        env={"DESK_LOG_DIR": str(tmp_path / "logs")},
    )

    assert proc.returncode != 0
    assert "not running" in proc.stderr
    assert "starting the server" not in proc.stderr
    assert _closed(free_port)
    assert not (tmp_path / "never").exists()


def test_desk_present_says_when_there_are_comments_to_read(desk, figures):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    sid = desk.publish(fig).json()["sheet"]["id"]

    quiet = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)
    assert quiet.returncode == 0, quiet.stderr
    assert "open comment" not in quiet.stdout
    assert len(quiet.stdout.strip().splitlines()) == 2

    _comment(desk, "add", sheet_id=sid, anchor=None, text="one")
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0, "y": 0, "w": 0, "h": 0}, text="two")
    fig.write_text(SVG.format(color="blue"))
    loud = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)

    assert loud.returncode == 0, loud.stderr
    lines = loud.stdout.strip().splitlines()
    assert lines[2] == f"2 open comments on this sheet — run: desk feedback {fig}"

    _read(desk, sid)
    fig.write_text(SVG.format(color="green"))
    after = run_desk("present", str(fig), port=desk.port, data_dir=desk.data_dir)
    assert len(after.stdout.strip().splitlines()) == 2
    assert desk.sheets()[0]["open_comments"] == 0
    assert len(desk.sheets()[0]["comments"]) == 2


def test_desk_present_to_never_mentions_the_recipients_comments(desk, figures, free_port):
    fig = figures / "fit.svg"
    fig.write_text(SVG.format(color="red"))
    first = run_desk("present", str(fig), "--to", f"127.0.0.1:{desk.port}", port=free_port, env=NO_TAILSCALE)
    assert first.returncode == 0, first.stderr
    [sheet] = desk.sheets()
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="theirs, not the sender's")

    again = run_desk("present", str(fig), "--to", f"127.0.0.1:{desk.port}", port=free_port, env=NO_TAILSCALE)

    assert again.returncode == 0, again.stderr
    assert "open comment" not in again.stdout
    assert len(again.stdout.strip().splitlines()) == 2


# --- 20: the feedback button ----------------------------------------------
# The user asks for feedback from the page. The desk holds a waiting agent
# open until then, and tells the page whether anyone was listening.

import threading as _threading  # noqa: E402
from urllib.parse import urlencode as _urlencode  # noqa: E402


class _Waiter:
    """An agent holding `desk feedback --wait` open, as the API sees it."""

    def __init__(self, desk, timeout=10, **scope):
        self.result = None
        query = _urlencode({**scope, "timeout": timeout})
        self.thread = _threading.Thread(
            target=lambda: setattr(self, "result", desk.get("/api/feedback/wait?" + query, timeout=timeout + 10)),
            daemon=True,
        )
        self.thread.start()
        _time.sleep(0.3)  # let it register before anyone presses the button

    def join(self):
        self.thread.join(timeout=20)
        assert self.result is not None, "the wait never answered"
        assert self.result.status == 200, self.result.text
        return self.result.json()["sheet"]


def test_the_feedback_button_wakes_an_agent_waiting_under_that_directory(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="axis labels are too small")
    waiter = _Waiter(desk, under=str(figures))

    pressed = desk.post("/api/feedback", {"sheet_id": sheet["id"]})

    assert pressed.status == 200, pressed.text
    assert pressed.json()["waiters"] == 1
    assert pressed.json()["sheet"]["id"] == sheet["id"]
    woken = waiter.join()
    assert woken["id"] == sheet["id"]
    assert [c["text"] for c in woken["comments"]] == ["axis labels are too small"]
    # Asking changed nothing on the sheet: the comment is still open.
    assert desk.sheets()[0]["open_comments"] == 1


def test_a_download_is_the_published_bytes_under_the_files_own_name(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures, name="scatter.svg")

    resp = desk.get(sheet["download_url"])

    assert resp.status == 200, resp.text
    assert resp.body == fig.read_bytes()
    assert "image/svg+xml" in resp.headers["Content-Type"]
    assert resp.headers["Content-Disposition"].startswith('attachment; filename="scatter.svg"')


def test_a_download_of_a_png_is_byte_identical(desk, figures):
    fig = figures / "heat.png"
    fig.write_bytes(PNG)
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["download_url"])

    assert resp.body == PNG
    assert "image/png" in resp.headers["Content-Type"]


def test_a_markdown_download_is_the_markdown_not_the_rendered_page(desk, figures):
    fig = figures / "notes.md"
    fig.write_text("# Findings\n\n- the fit is good\n")
    sheet = desk.publish(fig).json()["sheet"]

    resp = desk.get(sheet["download_url"])

    assert resp.body == fig.read_bytes()
    assert "text/markdown" in resp.headers["Content-Type"]
    assert "<h1" not in resp.text


def test_a_download_names_a_version_so_an_older_one_can_still_be_taken(desk, figures):
    fig, first = _sheet_with_svg(desk, figures, color="red")
    fig.write_text(SVG.format(color="blue"))
    second = desk.publish(fig).json()["sheet"]

    assert desk.get(second["download_url"]).text == SVG.format(color="blue")
    assert desk.get(f"/api/content/main/{first['id']}/1?download").text == SVG.format(color="red")
    assert desk.get(f"/api/content/main/{first['id']}/9?download").status == 404


def test_a_download_keeps_a_name_the_header_cannot_spell(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures, name="résumé plot.svg")

    resp = desk.get(sheet["download_url"])

    assert resp.status == 200, resp.text
    disposition = resp.headers["Content-Disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''r%C3%A9sum%C3%A9%20plot.svg" in disposition


def test_the_button_says_when_nobody_is_waiting(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="one")

    pressed = desk.post("/api/feedback", {"sheet_id": sheet["id"]})

    assert pressed.status == 200, pressed.text
    assert pressed.json()["waiters"] == 0


def test_a_wait_answers_with_no_sheet_once_its_time_is_up(desk, figures):
    waiter = _Waiter(desk, timeout=1, under=str(figures))
    assert waiter.join() is None


def test_a_wait_is_scoped_the_way_desk_feedback_is(desk, figures, tmp_path):
    """A directory wait hears only local sheets under it; a path wait hears
    that sheet; an unscoped wait hears the whole desk."""
    mine, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="mine")
    elsewhere = tmp_path / "other-project" / "old.svg"
    elsewhere.parent.mkdir()
    elsewhere.write_text(SVG.format(color="green"))
    other = desk.publish(elsewhere).json()["sheet"]
    _comment(desk, "add", sheet_id=other["id"], anchor=None, text="someone else's")
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    _comment(desk, "add", sheet_id=sent["id"], anchor=None, text="a copy from alice")

    under = _Waiter(desk, under=str(figures))
    assert desk.post("/api/feedback", {"sheet_id": other["id"]}).json()["waiters"] == 0
    assert desk.post("/api/feedback", {"sheet_id": sent["id"]}).json()["waiters"] == 0
    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 1
    assert under.join()["id"] == sheet["id"]

    by_path = _Waiter(desk, path=ALICE_PATH)
    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 0
    assert desk.post("/api/feedback", {"sheet_id": sent["id"]}).json()["waiters"] == 1
    assert by_path.join()["id"] == sent["id"]

    everything = _Waiter(desk)
    assert desk.post("/api/feedback", {"sheet_id": other["id"]}).json()["waiters"] == 1
    assert everything.join()["id"] == other["id"]


def test_a_wait_is_answered_once_and_every_waiter_in_scope_hears(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="one")
    first = _Waiter(desk, under=str(figures))
    second = _Waiter(desk, path=str(fig))

    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 2
    assert first.join()["id"] == sheet["id"]
    assert second.join()["id"] == sheet["id"]
    # They were answered, so they are gone: the next press finds nobody.
    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 0


@pytest.mark.parametrize("body", [{}, {"sheet_id": "nope"}, {"sheet_id": 7}])
def test_asking_about_a_sheet_that_is_not_there_is_400(desk, body):
    resp = desk.post("/api/feedback", body)
    assert resp.status == 400
    assert "no live sheet" in resp.json()["error"]


def test_asking_about_a_sheet_with_nothing_open_or_in_the_trash_is_400(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    nothing = desk.post("/api/feedback", {"sheet_id": sheet["id"]})
    assert nothing.status == 400
    assert "no open comments" in nothing.json()["error"]

    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="one")
    desk.post("/api/trash", {"sheet_id": sheet["id"]})
    trashed = desk.post("/api/feedback", {"sheet_id": sheet["id"]})
    assert trashed.status == 400


def test_desk_feedback_wait_reports_the_sheet_the_user_pressed_the_button_on(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.6, "y": 0.1, "w": 0.3, "h": 0.1}, text="legend overlaps")
    runs = {}
    thread = _threading.Thread(
        target=lambda: runs.setdefault("proc", _feedback(desk, "--wait", "1", cwd=figures)), daemon=True
    )
    thread.start()
    _time.sleep(2.0)  # the command has to reach the desk and start holding

    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 1
    thread.join(timeout=30)

    proc = runs["proc"]
    assert proc.returncode == 0, proc.stderr
    assert str(fig) in proc.stdout
    assert "legend overlaps" in proc.stdout
    assert "fractions: x 0.600–0.900" in proc.stdout


def test_desk_feedback_wait_says_when_nobody_asked_and_exits_zero(desk, figures):
    proc = _feedback(desk, "--wait", "0.02", cwd=figures)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "waited 1.2 seconds and nobody asked for feedback"

    fig, _ = _sheet_with_svg(desk, figures)
    after_the_path = _feedback(desk, "--wait", str(fig), "0.02", cwd=figures)
    assert after_the_path.stdout.strip() == "waited 1.2 seconds and nobody asked for feedback"
    two = _feedback(desk, "--wait", str(fig), "other.svg", cwd=figures)
    assert two.returncode == 1 and "one path" in two.stderr


def test_desk_feedback_wait_with_a_path_hears_that_sheet_only(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="mine")
    other_fig, other = _sheet_with_svg(desk, figures, name="hist.svg", color="blue")
    _comment(desk, "add", sheet_id=other["id"], anchor=None, text="not mine")
    runs = {}
    thread = _threading.Thread(
        target=lambda: runs.setdefault("proc", _feedback(desk, "--json", "--wait", str(fig), cwd=figures)),
        daemon=True,
    )
    thread.start()
    _time.sleep(2.0)

    assert desk.post("/api/feedback", {"sheet_id": other["id"]}).json()["waiters"] == 0
    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 1
    thread.join(timeout=30)

    proc = runs["proc"]
    assert proc.returncode == 0, proc.stderr
    report = _json.loads(proc.stdout)
    assert [s["source_path"] for s in report["sheets"]] == [str(fig)]


def test_desk_feedback_wait_ends_loudly_when_the_desk_stops(desk, figures):
    runs = {}
    thread = _threading.Thread(
        target=lambda: runs.setdefault("proc", _feedback(desk, "--wait", "1", cwd=figures)), daemon=True
    )
    thread.start()
    _time.sleep(2.0)

    desk.stop()
    thread.join(timeout=30)

    proc = runs["proc"]
    assert proc.returncode != 0
    assert "stopped while waiting" in proc.stderr
    desk.start()


def test_desk_feedback_wait_then_hands_the_report_to_a_command(desk, figures, tmp_path):
    """A harness that cannot hear a background command finish gets the report
    handed to a command of its own, with the sheet's path in the environment."""
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="title is wrong")
    landed = tmp_path / "landed.txt"
    then = f"cat > {landed}; echo \"$DESK_SHEET\" >> {landed}"
    runs = {}
    thread = _threading.Thread(
        target=lambda: runs.setdefault("proc", _feedback(desk, "--wait", "1", "--then", then, cwd=figures)),
        daemon=True,
    )
    thread.start()
    _time.sleep(2.0)

    assert desk.post("/api/feedback", {"sheet_id": sheet["id"]}).json()["waiters"] == 1
    thread.join(timeout=30)

    proc = runs["proc"]
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "", "the report went to the command, not to stdout"
    text = landed.read_text()
    assert "title is wrong" in text
    assert text.rstrip().endswith(str(fig))

    # Nobody asked: the command does not run, and the one line is printed.
    quiet = _feedback(desk, "--wait", "0.02", "--then", f"echo ran >> {landed}", cwd=figures)
    assert quiet.returncode == 0
    assert "nobody asked" in quiet.stdout
    assert "ran" not in landed.read_text()


# --- 21: export a sheet's comments and versions ----------------------------


def _export(desk, *args, cwd=None):
    return run_desk("export", *args, cwd=cwd, port=desk.port, data_dir=desk.data_dir)


def _read_manifest(out):
    return _json.loads((out / "manifest.json").read_text())


def test_desk_export_writes_every_comment_and_version_another_agent_can_read(desk, figures, tmp_path):
    raster = figures / "raster.png"
    first = png(100, 100)
    raster.write_bytes(first)
    sid = desk.publish(raster).json()["sheet"]["id"]
    before = _comment(
        desk, "add", sheet_id=sid, anchor={"x": 0.75, "y": 0.1, "w": 0.2, "h": 0.1}, text="the legend covers the data"
    ).json()["sheet"]["comments"][0]["id"]
    second = png(200, 300)
    raster.write_bytes(second)
    desk.publish(raster)
    _comment(desk, "resolve", sheet_id=sid, comment_id=before)
    _comment(desk, "add", sheet_id=sid, anchor=None, text="needs a title")
    quiet = figures / "quiet.svg"
    quiet.write_text(SVG.format(color="red"))
    desk.publish(quiet)
    out = tmp_path / "bundle"

    proc = _export(desk, "--out", str(out), cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == [str(out), "1 sheet, 2 comments, 2 version files"]
    manifest = _read_manifest(out)
    assert manifest["schema"] == 2
    assert manifest["desk"] == "main"
    assert manifest["under"] == str(figures)
    [sheet] = manifest["sheets"]
    assert sheet["source_path"] == str(raster)
    assert sheet["origin"] is None
    assert sheet["kind"] == "png" and sheet["name"] == "raster.png"
    assert sheet["dir"] == "sheets/01-raster"
    assert sheet["natural_size"] == {"w": 200, "h": 300}
    v1, v2 = sheet["versions"]
    assert v1["n"] == 1 and v1["retained"] is True and v1["file"] == "sheets/01-raster/v1.png"
    assert v2["n"] == 2 and v2["file"] == "sheets/01-raster/v2.png"
    assert v1["created_at"] <= v2["created_at"]
    assert (out / v1["file"]).read_bytes() == first, "the bytes exactly as they were published"
    assert (out / v2["file"]).read_bytes() == second
    assert v1["sha256"] == _hashlib.sha256(first).hexdigest() and v1["bytes"] == len(first)
    resolved, open_ = sheet["comments"]
    assert resolved["number"] == 1 and resolved["version"] == 1 and resolved["resolved_version"] == 2
    assert resolved["text"] == "the legend covers the data"
    assert resolved["location"] == "upper right"
    assert resolved["pixels_on_version"] == {"x": 75, "y": 10, "w": 20, "h": 10}, "against v1, where it was made"
    assert resolved["resolved_at"] >= resolved["created_at"]
    assert open_["number"] == 2 and open_["anchor"] is None and open_["resolved_version"] is None
    assert open_["resolved_at"] is None and open_["location"] == "whole sheet"
    assert set(resolved) == {
        "id", "number", "kind", "version", "resolved_version", "anchor", "in_file", "location", "page",
        "pixels_on_version", "text", "created_at", "resolved_at", "replies",
    }
    assert "# A desk export" in (out / "README.md").read_text()
    assert str(quiet) not in proc.stdout and len(list((out / "sheets").iterdir())) == 1


def test_desk_export_writes_a_pdf_as_the_pdf_that_was_published(desk, figures, tmp_path):
    fig = figures / "paper.pdf"
    fig.write_bytes(pdf((200, 100)))
    sid = desk.publish(fig).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.5, "y": 0.5, "w": 0, "h": 0}, text="here")
    out = tmp_path / "out"

    proc = _export(desk, "--out", str(out), cwd=figures)

    assert proc.returncode == 0, proc.stderr
    assert "1 version file" in proc.stdout, proc.stdout
    exported = next(out.rglob("v1.pdf"))
    assert exported.read_bytes() == fig.read_bytes()


def test_desk_export_measures_a_box_on_the_page_it_is_on(desk, figures, tmp_path):
    fig = figures / "paper.pdf"
    fig.write_bytes(pdf((200, 100), (200, 100)))
    sheet = desk.publish(fig).json()["sheet"]
    box = {"x": 0.5, "y": (sheet["pages"][1]["y"] + 25) / sheet["natural_size"]["h"], "w": 0, "h": 0}
    _comment(desk, "add", sheet_id=sheet["id"], anchor=box, text="here")

    assert _export(desk, "--out", str(tmp_path / "out"), cwd=figures).returncode == 0
    [comment] = _read_manifest(tmp_path / "out")["sheets"][0]["comments"]

    assert comment["page"] == {"number": 2, "w": 200, "h": 100}
    assert comment["pixels_on_version"] == {"x": 100, "y": 25, "w": 0, "h": 0}


def test_desk_export_keeps_the_versions_comments_name_and_lists_the_rest_as_not_retained(desk, figures, tmp_path):
    fig, sheet = _sheet_with_svg(desk, figures)
    made = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="on v1").json()["sheet"]["comments"][0]["id"]
    for i in range(3):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)
    _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=made)
    for i in range(3, 24):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)
    # The first save was made on, so it is v1; the fourth was resolved on, so
    # it is v2; and the last is what will be v3. Then a comment from before a
    # commented one was kept, naming one the store no longer has.
    desk.stop()
    _forget_version(desk, sheet["id"], 4)
    desk.start()
    out = tmp_path / "bundle"

    proc = _export(desk, str(fig), "--out", str(out))

    assert proc.returncode == 0, proc.stderr
    [back] = _read_manifest(out)["sheets"]
    assert [v["n"] for v in back["versions"]] == [1, 2, 3], "and nothing an agent saved between them"
    by_n = {v["n"]: v for v in back["versions"]}
    assert by_n[1]["retained"] is True and (out / by_n[1]["file"]).read_text() == SVG.format(color="red")
    assert (out / by_n[3]["file"]).read_text() == SVG.format(color="#000017")
    assert by_n[2] == {"n": 2, "sha256": None, "bytes": None, "created_at": None, "retained": False, "file": None}
    assert not (out / "sheets" / "01-fit" / "v2.svg").exists(), "the manifest never claims a file it does not have"
    [comment] = back["comments"]
    assert comment["version"] == 1 and comment["resolved_version"] == 2


def test_a_comment_resolved_before_the_desk_recorded_the_version_reads_back_null(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    cid = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="old").json()["sheet"]["comments"][0]["id"]
    _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=cid)
    desk.stop()
    index_path = desk.desk_dir / "sheets.json"
    index = _json.loads(index_path.read_text())
    [record] = index["sheets"]
    del record["comments"][0]["resolved_version"]
    index_path.write_text(_json.dumps(index))
    desk.start()

    [comment] = desk.sheets()[0]["comments"]

    assert comment["resolved_at"] is not None
    assert comment["resolved_version"] is None


def test_removing_a_comment_releases_the_version_only_it_held(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    cid = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="on v1").json()["sheet"]["comments"][0]["id"]
    for i in range(21):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)
    assert 1 in desk.sheets()[0]["saves"]

    _comment(desk, "remove", sheet_id=sheet["id"], comment_id=cid)

    [back] = desk.sheets()
    assert back["saves"] == list(range(3, 23))
    assert desk.get(f"/api/content/main/{sheet['id']}/1").status == 404


def test_desk_export_scope_is_this_directory_then_all_then_one_path(desk, figures, tmp_path):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="here")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    other = elsewhere / "other.svg"
    other.write_text(SVG.format(color="blue"))
    other_id = desk.publish(other).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=other_id, anchor=None, text="there")
    sent = desk.send("bobs-mac", "/home/bob/fig.svg", SVG.format(color="green").encode()).json()["sheet"]
    _comment(desk, "add", sheet_id=sent["id"], anchor=None, text="sent")
    trashed = figures / "binned.svg"
    trashed.write_text(SVG.format(color="black"))
    trashed_id = desk.publish(trashed).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=trashed_id, anchor=None, text="binned")
    desk.post("/api/trash", {"sheet_id": trashed_id})

    here = _export(desk, "--out", str(tmp_path / "here"), cwd=figures)
    everything = _export(desk, "--all", "--out", str(tmp_path / "all"), cwd=figures)
    one = _export(desk, str(other), "--out", str(tmp_path / "one"), cwd=figures)

    assert here.returncode == 0 and everything.returncode == 0 and one.returncode == 0
    assert [s["source_path"] for s in _read_manifest(tmp_path / "here")["sheets"]] == [str(fig)]
    paths = {(s["origin"], s["source_path"]) for s in _read_manifest(tmp_path / "all")["sheets"]}
    assert paths == {(None, str(fig)), (None, str(other)), ("bobs-mac", "/home/bob/fig.svg")}
    assert "under" not in _read_manifest(tmp_path / "all")
    assert [s["source_path"] for s in _read_manifest(tmp_path / "one")["sheets"]] == [str(other)]
    assert "binned" not in (tmp_path / "all" / "manifest.json").read_text(), "the trash is not exported"


def test_desk_export_says_when_there_is_nothing_and_refuses_a_full_directory(desk, figures, tmp_path):
    fig, sheet = _sheet_with_svg(desk, figures)

    nothing = _export(desk, cwd=figures)
    assert nothing.returncode == 0, nothing.stderr
    assert nothing.stdout.startswith(f"nothing to export under {figures}")
    assert not [p for p in figures.iterdir() if p.name.startswith("desk-export")]

    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="now there is")
    full = tmp_path / "full"
    full.mkdir()
    (full / "something").write_text("x")
    refused = _export(desk, "--out", str(full), cwd=figures)
    assert refused.returncode != 0
    assert "not empty" in refused.stderr
    assert not (full / "manifest.json").exists()

    missing = _export(desk, str(figures / "nope.svg"), cwd=figures)
    assert missing.returncode != 0
    assert "is not a sheet" in missing.stderr

    default = _export(desk, cwd=figures)
    assert default.returncode == 0, default.stderr
    [made] = [p for p in figures.iterdir() if p.name.startswith("desk-export-")]
    assert default.stdout.splitlines()[0] == str(made)
    assert (made / "manifest.json").exists()


def test_desk_export_never_starts_the_server(free_port, tmp_path):
    proc = run_desk(
        "export", port=free_port, data_dir=tmp_path / "never",
        env={"DESK_LOG_DIR": str(tmp_path / "logs")},
    )

    assert proc.returncode != 0
    assert "not running" in proc.stderr
    assert "nothing to export" in proc.stderr
    assert _closed(free_port)
    assert not (tmp_path / "never").exists()


# --- versions are the user's, and an agent at work ------------------------


def _save(desk, fig, color, n):
    """The agent draws the figure again, and the watcher sees it."""
    fig.write_text(SVG.format(color=color))
    desk.await_condition(at_save(fig, n), what=f"save {n}")
    return desk.sheet_for(fig)


def _done(desk, *args, cwd=None):
    return run_desk("done", *args, cwd=cwd, port=desk.port, data_dir=desk.data_dir)


def test_however_often_an_agent_saves_the_version_stays_until_the_user_marks_one(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    assert _save(desk, fig, "blue", 2)["version"] == 1
    assert _save(desk, fig, "green", 3)["version"] == 1

    commented = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker lines").json()["sheet"]
    assert commented["version"] == 1, "what the user commented on is v1 for good"
    assert _save(desk, fig, "black", 4)["version"] == 2
    last = _save(desk, fig, "white", 5)

    assert last["version"] == 2
    assert [(v["n"], v["version"], v["marked"]) for v in last["history"]] == [
        (1, 1, False), (2, 1, False), (3, 1, True), (4, 2, False), (5, 2, False)
    ]


def test_resolving_and_following_up_mark_a_version_and_an_answer_does_not(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    sid = sheet["id"]
    qid = _comment(desk, "add", sheet_id=sid, anchor=None, text="#question raw?").json()["sheet"]["comments"][0]["id"]
    _save(desk, fig, "blue", 2)
    back = _comment(desk, "reply", sheet_id=sid, comment_id=qid, author="agent", text="yes").json()["sheet"]
    assert [v["marked"] for v in back["history"]] == [True, False]
    assert back["comments"][0]["replies"][0]["version"] == 2
    back = _comment(desk, "reply", sheet_id=sid, comment_id=qid, author="user", text="sure?").json()["sheet"]
    assert [v["marked"] for v in back["history"]] == [True, True]
    _save(desk, fig, "green", 3)
    back = _comment(desk, "resolve", sheet_id=sid, comment_id=qid).json()["sheet"]
    assert [v["marked"] for v in back["history"]] == [True, True, True]
    assert back["comments"][0]["resolved_version"] == 3 and back["version"] == 3


def test_keep_makes_a_version_of_any_save_and_holds_it_past_the_cap(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    sid = sheet["id"]
    for i in range(3):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)
    layout = desk.state()["layout"]
    with desk.events() as stream:
        response = desk.post("/api/keep", {"sheet_id": sid, "save": 2})
        assert response.status == 200, response.text
        event = stream.await_event("sheet.changed")
    assert "layout" not in event and desk.state()["layout"] == layout
    [two] = [v for v in response.json()["sheet"]["history"] if v["n"] == 2]
    assert (two["version"], two["marked"], two["kept"]) == (1, True, True)
    assert response.json()["sheet"]["version"] == 2, "the latest is on the way to the next"
    assert desk.post("/api/keep", {"sheet_id": sid, "save": 2}).json()["sheet"]["version"] == 2, "once is enough"

    for i in range(3, 24):
        fig.write_text(SVG.format(color=f"#{i:06x}"))
        desk.publish(fig)
    desk.restart()

    [back] = desk.sheets()
    assert back["saves"][:2] == [2, 6] and back["version"] == 2
    assert desk.get(f"/api/content/main/{sid}/2").text == SVG.format(color="#000000")
    for save in (1, 999, True, "2"):
        assert desk.post("/api/keep", {"sheet_id": sid, "save": save}).status == 400
        assert _comment(desk, "add", sheet_id=sid, save=save, anchor=None, text="bad").status == 400
    assert desk.post("/api/keep", {"sheet_id": "ghost", "save": 2}).status == 400
    desk.post("/api/trash", {"sheet_id": sid})
    assert desk.post("/api/keep", {"sheet_id": sid, "save": 2}).status == 400


def test_a_sheet_from_when_every_save_was_a_version_keeps_its_numbers(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="old")
    for color in ("blue", "green"):
        fig.write_text(SVG.format(color=color))
        desk.publish(fig)
    desk.stop()
    index_path = desk.desk_dir / "sheets.json"
    index = _json.loads(index_path.read_text())
    [record] = index["sheets"]
    del record["marked"], record["working"], record["comments"][0]["given_version"]
    index_path.write_text(_json.dumps(index))
    desk.start()

    [back] = desk.sheets()
    assert back["version"] == 3 and [v["version"] for v in back["history"]] == [1, 2, 3]
    assert back["open_comments"] == 0, "it went with its own version then, and is not brought back"
    assert _save(desk, fig, "black", 4)["version"] == 4
    assert _save(desk, fig, "white", 5)["version"] == 4


def test_a_comment_no_agent_has_read_stays_open_however_often_it_is_saved(desk, figures):
    # The user was looking at the second save, and the third came as they wrote.
    fig, sheet = _sheet_with_svg(desk, figures)
    box = {"x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1}
    _save(desk, fig, "blue", 2)
    _save(desk, fig, "green", 3)
    back = _comment(desk, "add", sheet_id=sheet["id"], save=2, anchor=box, text="too thin").json()["sheet"]
    assert back["comments"][0]["save"] == 2 and back["comments"][0]["open_on"] == [2, 3]
    assert back["comments"][0]["version"] == 1 and back["version"] == 2
    assert _save(desk, fig, "black", 4)["open_comments"] == 1

    text = _feedback(desk, cwd=figures).stdout
    assert "v2 · 1 open comment" in text and "#1  on v1 — centre" in text

    after = _save(desk, fig, "white", 5)
    assert after["open_comments"] == 0, "the agent had read it, so this may be the answer"
    assert after["comments"][0]["open_on"] == [2, 3, 4]


def test_looking_round_the_desk_is_not_reading_the_comments(desk, figures, tmp_path):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker")
    assert "thicker" in _feedback(desk, "--all", cwd=figures).stdout
    assert desk.sheets()[0]["working"] is None and desk.sheets()[0]["comments"][0]["given_version"] is None

    assert "thicker" in _feedback(desk, "--json", cwd=figures).stdout
    [back] = desk.sheets()
    assert back["comments"][0]["given_version"] == 1
    assert (back["working"]["why"], back["working"]["count"]) == ("feedback", 1)
    desk.post("/api/done", {"sheet_id": sheet["id"]})
    _feedback(desk, cwd=figures)
    assert desk.sheets()[0]["working"] is None, "reading it a second time is not starting again"


def test_a_sheet_is_being_worked_on_from_a_save_until_the_agent_is_done(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    assert sheet["working"] is None, "it has only just been handed over"
    working = _save(desk, fig, "blue", 2)["working"]
    assert working["why"] == "saved" and 0 <= working["for"] < 5 and 290 < working["left"] <= 300

    desk.restart()
    assert desk.sheets()[0]["working"]["why"] == "saved"
    with desk.events() as stream:
        proc = _done(desk, "fit.svg", cwd=figures)
        event = stream.await_event("sheet.changed")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "fit.svg v1 — ready for the user"
    assert event["sheet"]["working"] is None and "layout" not in event
    assert desk.sheets()[0]["working"] is None


def test_done_takes_in_what_was_saved_the_moment_before(desk, figures):
    # `python plot.py && desk done fig.svg` is quicker than the watcher.
    fig, sheet = _sheet_with_svg(desk, figures)
    with desk.events() as stream:
        fig.write_text(SVG.format(color="blue"))
        [back] = desk.post("/api/done", {"path": str(fig)}).json()["sheets"]
        assert back["save"] == 2 and back["working"] is None
        _time.sleep(1.0)
        desk.post("/api/keep", {"sheet_id": sheet["id"], "save": 2})
        told = [stream.next_event()["type"] for _ in range(2)]
        assert told == ["sheet.saved", "sheet.changed"], "and the watcher had nothing to add"
    assert desk.sheets()[0]["working"] is None


def test_an_agent_that_never_says_it_is_done_is_not_waited_for_long(tmp_path, figures):
    from conftest import DeskServer

    desk = DeskServer(tmp_path / "quick", env={"DESK_WORKING_FOR": "1.5"})
    try:
        fig, sheet = _sheet_with_svg(desk, figures)
        assert _save(desk, fig, "blue", 2)["working"]
        desk.await_condition(lambda s: s["sheets"][0]["working"] is None, what="the work to lapse")
        _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker")
        assert _read(desk, sheet["id"])["working"]["left"] > 3, "it has to be read and acted on before a save"
    finally:
        desk.stop()


def test_done_reaches_every_desk_the_file_is_on_and_brings_nothing_back(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    desk.post("/api/desks", {"op": "create", "name": "paper"})
    desk.publish(fig)
    _save(desk, fig, "blue", 2)
    desk.post("/api/desks", {"op": "switch", "name": "main"})
    assert desk.sheets()[0]["working"]

    assert _done(desk, str(fig)).returncode == 0

    assert desk.sheets()[0]["working"] is None
    desk.post("/api/trash", {"sheet_id": sheet["id"]})
    desk.post("/api/desks", {"op": "switch", "name": "paper"})
    assert desk.sheets()[0]["working"] is None
    desk.post("/api/clear", {})
    proc = _done(desk, str(fig))
    assert proc.returncode != 0 and "is not a sheet on any desk" in proc.stderr
    assert desk.sheets() == []
    for body in ({}, {"path": "fit.svg"}, {"path": 3}, {"sheet_id": None}):
        assert desk.post("/api/done", body).status == 400


def test_done_goes_on_past_a_file_that_is_not_a_sheet(desk, figures):
    fig, _ = _sheet_with_svg(desk, figures)
    _save(desk, fig, "blue", 2)

    proc = _done(desk, str(figures / "helper.svg"), str(fig))

    assert proc.returncode != 0 and "helper.svg is not a sheet" in proc.stderr
    assert proc.stdout == f"{fig.name} v1 — ready for the user\n"
    assert desk.sheets()[0]["working"] is None


def test_done_speaks_of_the_desk_that_is_out(desk, figures):
    fig, _ = _sheet_with_svg(desk, figures)
    desk.post("/api/desks", {"op": "create", "name": "paper"})
    sheet = desk.publish(fig).json()["sheet"]
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker")

    assert "1 comment on it you have not read" in _done(desk, str(fig)).stdout


def test_a_file_that_changed_while_nobody_looked_is_not_being_worked_on(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    long_ago = _time.time() - 3600

    desk.post("/api/trash", {"sheet_id": sheet["id"]})
    fig.write_text(SVG.format(color="blue"))
    _os.utime(fig, (long_ago, long_ago))
    desk.post("/api/restore", {"sheet_id": sheet["id"]})
    desk.await_condition(at_save(fig, 2), what="the save made in the trash")
    assert desk.sheets()[0]["working"] is None

    desk.stop()
    fig.write_text(SVG.format(color="green"))
    _os.utime(fig, (long_ago, long_ago))
    desk.start()
    desk.await_condition(at_save(fig, 3), what="the save made while the desk was down")
    assert desk.sheets()[0]["working"] is None


def test_what_was_saved_before_a_comment_was_read_does_not_answer_it(desk, figures):
    # `python plot.py && desk feedback fig.svg` is quicker than the watcher.
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker")
    fig.write_text(SVG.format(color="blue"))

    read = _read(desk, sheet["id"])

    assert read["save"] == 2 and read["open_comments"] == 1
    assert read["working"]["why"] == "feedback"
    assert _save(desk, fig, "green", 3)["open_comments"] == 0


def test_a_follow_up_is_something_new_to_read(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    asked = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="#question log?").json()["sheet"]
    question = {"sheet_id": sheet["id"], "comment_id": asked["comments"][0]["id"]}
    _read(desk, sheet["id"])
    _comment(desk, "reply", author="agent", text="no", **question)
    assert "not read" not in _done(desk, str(fig)).stdout

    _comment(desk, "reply", author="user", text="then make it log", **question)

    assert "1 comment on it you have not read" in _done(desk, str(fig)).stdout
    assert _read(desk, sheet["id"])["working"]["why"] == "feedback"


def test_a_wait_names_the_desk_it_heard_from(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    desk.post("/api/desks", {"op": "create", "name": "paper"})
    desk.publish(fig)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="thicker")
    waiter = _Waiter(desk, path=str(fig))
    desk.post("/api/feedback", {"sheet_id": sheet["id"]})

    waiter.join()

    assert waiter.result.json()["desk"] == "paper"


def test_what_was_said_on_an_older_desk_is_a_version_here_too(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _save(desk, fig, "blue", 2)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="one")
    _save(desk, fig, "green", 3)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="two")
    desk.stop()
    index = desk.desk_dir / "sheets.json"
    index.write_text(re.sub(r'("marked":\s*\[\s*2),\s*3', r"\1", index.read_text()))
    assert re.search(r'"marked":\s*\[\s*2\s*\]', index.read_text())
    desk.start()

    assert [c["version"] for c in desk.sheets()[0]["comments"]] == [1, 2]


def test_done_says_when_the_user_wrote_something_meanwhile(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="read")
    _read(desk, sheet["id"])
    assert len(_done(desk, str(fig)).stdout.splitlines()) == 1
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="not read")

    lines = _done(desk, str(fig)).stdout.splitlines()

    assert lines[1] == f"1 comment on it you have not read — run: desk feedback {fig}"


def test_desk_done_never_starts_the_server(free_port, tmp_path):
    proc = run_desk("done", "fig.svg", cwd=tmp_path, port=free_port, data_dir=tmp_path / "data")
    assert proc.returncode != 0 and "not running" in proc.stderr
    assert not (tmp_path / "data").exists()


def test_a_sent_sheet_is_never_being_worked_on_here(desk):
    sent = desk.send("alice-mac", ALICE_PATH, SVG.format(color="red").encode()).json()["sheet"]
    _comment(desk, "add", sheet_id=sent["id"], anchor=None, text="thicker")
    assert _read(desk, sent["id"])["working"] is None
    again = desk.send("alice-mac", ALICE_PATH, SVG.format(color="blue").encode()).json()["sheet"]
    assert again["save"] == 2 and again["working"] is None


# --- 22: questions and answers ---------------------------------------------


def _answer(desk, *args, cwd=None):
    return run_desk("answer", *args, cwd=cwd, port=desk.port, data_dir=desk.data_dir)


def test_a_comment_that_starts_with_question_is_a_question_without_the_tag(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)

    resp = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="  #Question  why is this axis log?")
    assert resp.status == 200, resp.text
    [question] = resp.json()["sheet"]["comments"]
    assert question["kind"] == "question"
    assert question["text"] == "why is this axis log?"
    assert question["replies"] == []

    plain = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="the #question tag inside is just text")
    assert plain.json()["sheet"]["comments"][1]["kind"] == "comment"
    broken = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="#question:\nShift-Enter after the tag?")
    assert broken.json()["sheet"]["comments"][2]["kind"] == "question"
    assert broken.json()["sheet"]["comments"][2]["text"] == "Shift-Enter after the tag?"
    for text in ("#question", "#question   ", "#questions"):
        resp = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text=text)
        assert (resp.status == 400) == (text != "#questions"), text
    assert "needs some text after #question" in _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="#question").text


def test_a_question_outlives_every_save_until_resolved_and_a_comment_read_does_not(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    _comment(desk, "add", sheet_id=sheet["id"], anchor={"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}, text="#question is this the raw data?")
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="needs a title")
    assert desk.sheets()[0]["open_comments"] == 2
    _read(desk, sheet["id"])

    fig.write_text(SVG.format(color="blue"))
    with desk.events() as stream:
        desk.publish(fig)
        stream.await_event("sheet.saved")
    [back] = desk.sheets()
    assert back["version"] == 2
    assert back["open_comments"] == 1, "the question is still waiting; the comment was about v1"
    question, comment = back["comments"]
    assert question["version"] == 1 and question["resolved_at"] is None
    assert comment["version"] == 1 and comment["resolved_at"] is None

    response = _comment(desk, "resolve", sheet_id=sheet["id"], comment_id=question["id"], save=2)
    assert response.json()["sheet"]["open_comments"] == 0
    assert response.json()["sheet"]["comments"][0]["resolved_version"] == 2


def test_a_reply_goes_in_an_open_questions_thread_and_nowhere_else(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    sid = sheet["id"]
    qid = _comment(desk, "add", sheet_id=sid, anchor=None, text="#question why log?").json()["sheet"]["comments"][0]["id"]
    cid = _comment(desk, "add", sheet_id=sid, anchor=None, text="bigger font").json()["sheet"]["comments"][1]["id"]

    with desk.events() as stream:
        resp = _comment(desk, "reply", sheet_id=sid, comment_id=qid, author="agent", text="the values span 4 decades")
        event = stream.await_event("sheet.changed")
    assert resp.status == 200, resp.text
    [reply] = resp.json()["sheet"]["comments"][0]["replies"]
    assert reply["author"] == "agent" and reply["text"] == "the values span 4 decades" and reply["version"] == 1
    assert event["sheet"]["comments"][0]["replies"] == [reply]
    assert "layout" not in event

    follow = _comment(desk, "reply", sheet_id=sid, comment_id=qid, author="user", text="ok, say so in the caption")
    assert [r["author"] for r in follow.json()["sheet"]["comments"][0]["replies"]] == ["agent", "user"]

    for bad in (
        {"comment_id": cid, "author": "agent", "text": "no thread here"},
        {"comment_id": qid, "author": "bot", "text": "who?"},
        {"comment_id": qid, "author": "agent", "text": "   "},
        {"comment_id": "ghost", "author": "agent", "text": "nobody"},
        {"comment_id": qid, "author": "agent", "text": "stale", "save": 9},
    ):
        resp = _comment(desk, "reply", sheet_id=sid, **bad)
        assert resp.status == 400, bad
    assert "not a question" in _comment(desk, "reply", sheet_id=sid, comment_id=cid, author="agent", text="x").text

    _comment(desk, "resolve", sheet_id=sid, comment_id=qid)
    resp = _comment(desk, "reply", sheet_id=sid, comment_id=qid, author="agent", text="too late")
    assert resp.status == 400 and "resolved" in resp.text

    desk.restart()
    [back] = desk.sheets()
    assert [r["text"] for r in back["comments"][0]["replies"]] == ["the values span 4 decades", "ok, say so in the caption"]
    assert back["comments"][0]["kind"] == "question" and back["comments"][1]["replies"] == []


def test_a_damaged_reply_is_dropped_alone_and_a_legacy_comment_is_a_comment(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    qid = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="#question why?").json()["sheet"]["comments"][0]["id"]
    _comment(desk, "reply", sheet_id=sheet["id"], comment_id=qid, author="agent", text="because")
    desk.stop()
    index_path = desk.desk_dir / "sheets.json"
    index = _json.loads(index_path.read_text())
    [record] = index["sheets"]
    record["comments"][0]["replies"] += ["junk", {"author": "agent"}, {"author": "nobody", "text": "x", "version": 1}]
    record["comments"].append(
        {"id": "legacy", "version": 1, "anchor": None, "text": "from before", "created_at": 1, "resolved_at": None}
    )
    record["comments"].append(
        {"id": "odd", "kind": "poem", "version": 1, "anchor": None, "text": "odd kind", "created_at": 1,
         "resolved_at": None, "replies": [{"author": "agent", "text": "no thread", "version": 1}]}
    )
    index_path.write_text(_json.dumps(index))
    desk.start()

    question, legacy, odd = desk.sheets()[0]["comments"]
    assert [r["text"] for r in question["replies"]] == ["because"]
    assert legacy["kind"] == "comment" and legacy["replies"] == []
    assert odd["kind"] == "comment" and odd["replies"] == [], "only a question has a thread"


def test_desk_feedback_reports_questions_with_their_thread_across_versions(desk, figures):
    raster = figures / "raster.png"
    raster.write_bytes(png(100, 100))
    sid = desk.publish(raster).json()["sheet"]["id"]
    _comment(desk, "add", sheet_id=sid, anchor={"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}, text="#question what is the unit?")
    _comment(desk, "add", sheet_id=sid, anchor=None, text="on v1 only")
    _read(desk, sid)
    raster.write_bytes(png(200, 300))
    desk.publish(raster)
    _comment(desk, "add", sheet_id=sid, anchor=None, text="on v2")

    proc = _feedback(desk, cwd=figures)
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "v2 · 1 open comment · 1 open question · 200×300 px" in out
    assert "#1  question on v1 — lower right" in out
    assert "pixels on v2: x 100–200, y 150–300 (of 200×300)" in out
    assert "pixels on v1: x 50–100, y 50–100" in out
    assert "      what is the unit?\n" in out
    assert f'(unanswered — run: desk answer {raster} 1 "...")' in out
    assert "on v1 only" not in out
    assert "on v2" in out
    _comment(desk, "resolve", sheet_id=sid, comment_id=desk.sheets()[0]["comments"][2]["id"])
    assert "v2 · 1 open question · 200×300 px" in _feedback(desk, cwd=figures).stdout, "no zero term for comments"
    _comment(desk, "add", sheet_id=sid, anchor=None, text="on v2 again")

    answered = _answer(desk, str(raster), "1", "millivolts, from the amplifier", cwd=figures)
    assert answered.returncode == 0, answered.stderr
    assert "answered question #1 on raster.png v2 — 1 reply in its thread" in answered.stdout
    _comment(desk, "reply", sheet_id=sid, comment_id=desk.sheets()[0]["comments"][0]["id"], author="user", text="then say\nmV")

    proc = _feedback(desk, cwd=figures)
    out = proc.stdout
    assert "      ↳ you on v2: millivolts, from the amplifier\n" in out
    assert "      ↳ user on v2: then say\n        mV\n" in out
    assert "unanswered" in out, "the user had the last word, so it waits on the agent again"

    data = _json.loads(_feedback(desk, "--json", cwd=figures).stdout)
    [sheet] = data["sheets"]
    question = sheet["comments"][0]
    assert question["kind"] == "question"
    assert [(r["author"], r["text"]) for r in question["replies"]] == [
        ("agent", "millivolts, from the amplifier"), ("user", "then say\nmV")
    ]
    assert sheet["comments"][1]["kind"] == "comment" and sheet["comments"][1]["replies"] == []


def test_an_answer_finds_its_question_though_another_comment_went(desk, figures):
    # The agent read "#2" in a report, and the user has been busy since.
    fig, sheet = _sheet_with_svg(desk, figures)
    for text in ("a title", "#question is this raw?", "#question which animal?"):
        comments = _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text=text).json()["sheet"]["comments"]
    _comment(desk, "remove", sheet_id=sheet["id"], comment_id=comments[0]["id"])
    _comment(desk, "remove", sheet_id=sheet["id"], comment_id=comments[2]["id"])
    _comment(desk, "add", sheet_id=sheet["id"], anchor=None, text="#question which mouse?")
    desk.restart()

    assert _answer(desk, str(fig), "2", "Yes.", cwd=figures).returncode == 0
    assert _answer(desk, str(fig), "3", "Number 7.", cwd=figures).returncode != 0, "that one was removed"

    raw, mouse = desk.sheets()[0]["comments"]
    assert (raw["number"], [r["text"] for r in raw["replies"]]) == (2, ["Yes."])
    assert (mouse["number"], mouse["replies"]) == (4, [])


def test_desk_answer_refuses_what_is_not_an_open_question(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    sid = sheet["id"]
    _comment(desk, "add", sheet_id=sid, anchor=None, text="bigger font")
    qid = _comment(desk, "add", sheet_id=sid, anchor=None, text="#question done?").json()["sheet"]["comments"][1]["id"]
    _comment(desk, "resolve", sheet_id=sid, comment_id=qid)

    plain = _answer(desk, str(fig), "1", "sure", cwd=figures)
    assert plain.returncode != 0 and "is a comment, not a question" in plain.stderr
    done = _answer(desk, str(fig), "2", "yes", cwd=figures)
    assert done.returncode != 0 and "is resolved" in done.stderr
    missing = _answer(desk, str(fig), "9", "hello?", cwd=figures)
    assert missing.returncode != 0 and "no comment #9" in missing.stderr
    blank = _answer(desk, str(fig), "2", "  ", cwd=figures)
    assert blank.returncode != 0 and "needs some text" in blank.stderr
    elsewhere = _answer(desk, str(figures / "nope.svg"), "1", "x", cwd=figures)
    assert elsewhere.returncode != 0 and "is not a sheet on the desk" in elsewhere.stderr
    assert desk.sheets()[0]["comments"][1]["replies"] == []


def test_desk_answer_never_starts_the_server(free_port, tmp_path):
    proc = run_desk("answer", "fig.svg", "1", "x", cwd=tmp_path, port=free_port, data_dir=tmp_path / "data")
    assert proc.returncode != 0
    assert "not running" in proc.stderr
    assert not (tmp_path / "data").exists()


def test_a_lone_question_from_an_older_version_still_lets_the_user_press_feedback(desk, figures):
    fig, sheet = _sheet_with_svg(desk, figures)
    sid = sheet["id"]
    _comment(desk, "add", sheet_id=sid, anchor=None, text="#question which seed was this?")
    fig.write_text(SVG.format(color="blue"))
    with desk.events() as stream:
        desk.publish(fig)
        stream.await_event("sheet.saved")
    assert desk.sheets()[0]["version"] == 2

    resp = desk.post("/api/feedback", {"sheet_id": sid})
    assert resp.status == 200, resp.text
    assert resp.json()["sheet"]["open_comments"] == 1

    qid = desk.sheets()[0]["comments"][0]["id"]
    _comment(desk, "resolve", sheet_id=sid, comment_id=qid, save=2)
    assert desk.post("/api/feedback", {"sheet_id": sid}).status == 400
