"""Dashboard refresh preserves active controls using mocked data and generated audio."""

import io
import wave
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import expect


@pytest.fixture
def favorites_dashboard(page, application):
    data = {
        "items": [
            {"id": "first", "target_identifier": "200", "reported_busy_percent": 10},
            {"id": "second", "target_identifier": "300", "reported_busy_percent": 20},
        ]
    }
    commands = []
    page.route("**/api/v1/nodes/*/favorites", lambda route: route.fulfill(json=data))
    page.route(
        "**/api/v1/node/status",
        lambda route: route.fulfill(json={"connections": [], "ami_connected": True}),
    )

    def command(route):
        commands.append((route.request.url, route.request.post_data_json))
        route.fulfill(json={"pending_confirmation": False})

    page.route("**/ui/node/*/command", command)
    page.goto(application[0] + "/")
    page.evaluate("async () => { await loadFavorites(); activatePanel('favorites'); }")
    return data, commands


def test_favorite_menu_focus_selection_and_dismissal_survive_refresh(page, favorites_dashboard):
    data, commands = favorites_dashboard
    toggle = page.get_by_role("button", name="Choose connection mode for node 200")
    option = page.locator('.favorite-connect-option[data-target="200"]').filter(
        has_text="Monitor local"
    )
    toggle.click()
    for busy in (31, 47):
        next(item for item in data["items"] if item["target_identifier"] == "200")[
            "reported_busy_percent"
        ] = busy
        data["items"].reverse()
        page.evaluate("async () => { await loadFavorites(); await loadNodeStatus(); }")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(toggle if busy == 31 else option).to_be_focused()
        expect(page.locator("#favorites")).to_contain_text(f"{busy}%")
        option.focus()
    home = page.locator("#desktop").get_attribute("data-controlled-node")
    option.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    page.wait_for_function("() => document.querySelector('#control-result').textContent.includes('sent')")
    assert len(commands) == 1
    assert commands[0][0].endswith(f"/ui/node/{home}/command")
    assert commands[0][1] == {
        "name": "Connect local monitor", "target": "200", "confirmed": True
    }

    for dismissal in ("escape", "outside", "toggle"):
        toggle.click()
        if dismissal == "escape":
            toggle.press("Escape")
        elif dismissal == "outside":
            page.locator("#favorites td strong").first.click()
        else:
            toggle.click()
        page.evaluate("loadFavorites()")
        expect(toggle).to_have_attribute("aria-expanded", "false")
    assert len(commands) == 1


@pytest.mark.parametrize("panel_id", ["functions", "favorites"])
def test_closed_panel_stays_closed_after_workspace_navigation(page, application, panel_id):
    origin, _ = application
    page_errors = []
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.goto(origin + "/")
    panel = page.locator(f'.win[data-win="{panel_id}"]')
    toggle = page.locator(f'#windows-submenu input[data-toggle-win="{panel_id}"]')
    expect(toggle).to_be_checked()

    page.get_by_role("button", name="Open menu").click()
    page.locator('[data-submenu="view-submenu"]').click()
    page.locator('[data-submenu="windows-submenu"]').click()
    toggle.uncheck()
    expect(panel).to_be_hidden()
    assert panel_id in page.evaluate(
        "JSON.parse(localStorage.getItem('dashboard-dock-state')).hidden"
    )

    page.get_by_role("link", name="Archive", exact=True).click()
    page.get_by_role("link", name="Dashboard", exact=True).click()

    dashboard_script = page.locator('script[src*="dashboard.js"]').get_attribute("src")
    dashboard_style = page.locator('link[href*="dashboard.css"]').get_attribute("href")
    assert parse_qs(urlparse(dashboard_script).query)["v"] == parse_qs(
        urlparse(dashboard_style).query
    )["v"]
    assert page.evaluate("typeof syncWindowMenuCheckboxes") == "function"
    assert not page_errors, page_errors
    restored = page.evaluate("JSON.parse(localStorage.getItem('dashboard-dock-state'))")
    assert panel_id in restored["hidden"]
    assert panel_id not in page.evaluate(
        "JSON.stringify(JSON.parse(localStorage.getItem('dashboard-dock-state')).tree)"
    )
    expect(toggle).not_to_be_checked()


def test_floating_functions_position_survives_workspace_navigation(page, application):
    origin, _ = application
    page.goto(origin + "/")
    page.evaluate("undockPanel('functions')")
    page.evaluate("state.floating.functions.left=145;state.floating.functions.top=0;const win=document.querySelector('.win[data-win=\"functions\"]');win.style.left='145px';win.style.top='0px';persist()")
    seeded = page.evaluate("JSON.parse(localStorage.getItem('dashboard-dock-state')).floating.functions")
    assert seeded["left"] == 145 and seeded["top"] == 0
    page.reload()
    saved = page.evaluate("JSON.parse(localStorage.getItem('dashboard-dock-state')).floating.functions")
    assert saved["left"] == 145 and saved["top"] == 0

    page.get_by_role("link", name="Archive", exact=True).click()
    page.get_by_role("link", name="Dashboard", exact=True).click()

    restored = page.evaluate("JSON.parse(localStorage.getItem('dashboard-dock-state')).floating.functions")
    assert restored["left"] == saved["left"]
    assert restored["top"] == saved["top"]
    expect(page.locator('.win[data-win="functions"]')).to_be_visible()
    expect(page.locator('.win[data-win="functions"]')).to_have_count(1)
    expect(page.locator('.win[data-win="functions"]')).to_have_css("left", "145px")
    expect(page.locator('.win[data-win="functions"]')).to_have_css("top", "0px")
    expect(page.locator("#toggle-functions")).to_be_checked()


@pytest.mark.parametrize("change", ["removed", "target", "home", "connected"])
def test_favorite_refresh_discards_invalid_menu(page, favorites_dashboard, change):
    data, commands = favorites_dashboard
    page.get_by_role("button", name="Choose connection mode for node 200").click()
    option = page.locator('.favorite-connect-option[data-target="200"]').first
    option.focus()
    if change == "removed":
        data["items"].pop(0)
    elif change == "target":
        data["items"][0]["target_identifier"] = "400"
    elif change == "home":
        page.locator("#desktop").evaluate("node => { node.dataset.controlledNode = '999'; }")
    else:
        page.evaluate("renderNodeSnapshot({connections: [{identifier: '200', keyed: true}]})")
    page.evaluate("loadFavorites()")
    expect(page.locator('.favorite-connect-options:not([hidden])')).to_have_count(0)
    expect(page.locator('.favorite-connect-toggle[aria-expanded="true"]')).to_have_count(0)
    assert commands == []
    if change == "connected":
        disconnect = page.locator('.favorite-connect[data-target="200"]')
        expect(disconnect).to_have_text("Disconnect")
        expect(disconnect.locator("xpath=ancestor::tr")).to_have_class("favorite-row talking")
        page.evaluate("renderNodeSnapshot({connections: []})")
        expect(page.get_by_role("button", name="Choose connection mode for node 200")).to_have_attribute(
            "aria-expanded", "false"
        )


@pytest.fixture
def playback_dashboard(page, application):
    # Long, valid media served entirely within the browser fixture; no archive writes.
    media = {}
    for name, duration in (("first", 60), ("second", 3), ("new", 60)):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 8000 * duration)
        media[f"{name}.wav"] = buffer.getvalue()
    page.route(
        "**/refresh-audio/*.wav",
        lambda route: route.fulfill(
            body=media[route.request.url.rsplit("/", 1)[1]], content_type="audio/wav"
        ),
    )
    items = [
        {
            "source_path": f"{name}.wav", "audio_url": f"/refresh-audio/{name}.wav",
            "source_id": "fixture-root",
            "status": "completed", "callsigns": [],
            "transcript": {"display_text": f"Transcript {name}"},
        }
        for name in ("first", "second", "new")
    ]
    data = {"items": items[:2]}
    page.route("**/api/v1/recordings?*", lambda route: route.fulfill(json=data))
    page.goto(application[0] + "/")
    page.evaluate("async () => { await loadJobs(); activatePanel('transcripts'); }")
    page.evaluate("""() => {
        window.mediaEvents = [];
        for (const type of ['loadstart', 'play', 'pause', 'ended', 'error']) {
            player.addEventListener(type, () => mediaEvents.push(type));
        }
    }""")
    return data, items


def playback_button(page, name):
    return page.locator(f'[data-source-path="{name}.wav"] button').first


@pytest.mark.parametrize("width", [640, 260])
def test_transcript_action_spacing_survives_states_and_refresh(page, playback_dashboard, width):
    _, items = playback_dashboard
    for index, item in enumerate(items):
        item["id"] = f"spacing-{index}"
    items[1]["audio_url"] = None
    items[1]["status"] = "processing"
    page.evaluate("async () => { await loadJobs(); undockPanel('transcripts'); }")
    panel = page.locator('[data-win="transcripts"]')
    panel.evaluate("(node, width) => node.style.width = width + 'px'", width)

    def assert_spacing():
        cards = page.locator("#recordings .recording")
        assert cards.count() == 2
        for card in cards.all():
            play, retry = card.locator("button.play-button").all()
            first, second = play.bounding_box(), retry.bounding_box()
            bounds = card.bounding_box()
            assert first and second and bounds
            if second["y"] == first["y"]:
                assert second["x"] - first["x"] - first["width"] == pytest.approx(8)
            else:
                assert width == 260
                assert second["x"] == pytest.approx(first["x"])
                assert second["y"] - first["y"] - first["height"] == pytest.approx(8)
            if width == 260 and play.text_content() == "▶ Play audio":
                assert second["y"] > first["y"]
            for button in (first, second):
                assert button["x"] >= bounds["x"]
                assert button["x"] + button["width"] <= bounds["x"] + bounds["width"]

    assert_spacing()
    expect(playback_button(page, "second")).to_be_disabled()
    expect(page.locator('[data-source-path="second.wav"]').get_by_role(
        "button", name="Re-transcribe", exact=True
    )).to_be_disabled()
    first = playback_button(page, "first")
    first.click()
    expect(first).to_have_text("❚❚ Playing")
    assert_spacing()
    items[0]["transcript"]["display_text"] += " refreshed"
    page.evaluate("loadJobs()")
    expect(first).to_have_text("❚❚ Playing")
    expect(page.locator("#recordings")).to_contain_text("refreshed")
    assert_spacing()

    queued = []
    page.route("**/ui/ingestion/jobs/spacing-0/retry", lambda route: queued.append(route))
    retry = page.locator('[data-source-path="first.wav"]').get_by_role(
        "button", name="Re-transcribe", exact=True
    )
    retry.click()
    busy = page.get_by_role("button", name="Queuing…", exact=True)
    expect(busy).to_be_disabled()
    assert_spacing()
    items[0]["status"] = "pending"
    queued[0].fulfill(status=202, json={"id": "spacing-0", "status": "pending"})
    expect(retry).to_be_disabled()
    assert_spacing()


def test_playback_refresh_reorder_filter_pause_switch_and_end(page, playback_dashboard):
    data, items = playback_dashboard
    first = playback_button(page, "first")
    second = playback_button(page, "second")
    first.click()
    page.wait_for_function("() => !player.paused && player.currentTime > 0.1")
    expect(first).to_have_text("❚❚ Playing")
    before = page.evaluate("({time: player.currentTime, src: player.src, events: [...mediaEvents]})")
    for order in ([items[2], items[1], items[0]], [items[0], items[2], items[1]]):
        data["items"] = order
        # Assignment of an ingestion job must not change the root/path identity.
        items[0]["id"] = "ingested-first"
        items[0]["transcript"]["display_text"] += " updated"
        page.evaluate("loadJobs()")
        expect(first).to_have_text("❚❚ Playing")
        expect(first).to_have_attribute("aria-label", "Pause first.wav")
        expect(second).to_have_text("▶ Play audio")
        expect(page.locator('[data-source-path="first.wav"]')).to_contain_text(
            items[0]["transcript"]["display_text"]
        )
    # Filtering the playing recording out must not transfer state to another card.
    data["items"] = [items[1]]
    page.evaluate("loadJobs()")
    expect(first).to_have_count(0)
    expect(second).to_have_text("▶ Play audio")
    data["items"] = []
    page.evaluate("loadJobs()")
    expect(page.locator("#recordings")).to_contain_text("No recordings match")
    data["items"] = [items[1], items[0]]
    # Existing playback remains controllable even if refreshed source availability changes.
    items[0]["audio_url"] = None
    page.evaluate("loadJobs()")
    expect(first).to_have_text("❚❚ Playing")
    expect(first).to_be_enabled()
    page.wait_for_function("time => player.currentTime > time + 0.2", arg=before["time"])
    assert page.evaluate("player.src") == before["src"]
    assert page.evaluate("mediaEvents") == before["events"]
    first.click()
    page.wait_for_function("() => player.paused")
    expect(first).to_have_text("▶ Play audio")
    expect(first).to_be_disabled()

    items[0]["audio_url"] = "/refresh-audio/first.wav"
    page.evaluate("loadJobs()")
    first.click()
    expect(first).to_have_text("❚❚ Playing")
    page.evaluate("loadJobs()")
    second.click()
    expect(first).to_have_text("▶ Play audio")
    expect(second).to_have_text("❚❚ Playing")
    page.wait_for_function("() => player.currentSrc.endsWith('/second.wav') && player.readyState >= 2")
    page.evaluate("loadJobs()")
    # The shorter second fixture naturally ends on the replacement control.
    page.wait_for_function("() => player.ended")
    expect(second).to_have_text("▶ Play audio")
    page.evaluate("loadJobs()")
    expect(second).to_have_text("▶ Play audio")


def test_playback_error_clears_refreshed_control(page, playback_dashboard):
    first = playback_button(page, "first")
    first.click()
    page.wait_for_function("() => !player.paused && player.currentTime > 0")
    page.evaluate("loadJobs()")
    page.route(
        "**/refresh-audio/broken.wav",
        lambda route: route.fulfill(body=b"invalid wave", content_type="audio/wav"),
    )
    page.evaluate("player.src = '/refresh-audio/broken.wav'; player.load()")
    page.wait_for_function("() => player.error !== null")
    expect(first).to_have_text("▶ Play audio")
    page.evaluate("loadJobs()")
    expect(first).to_have_text("▶ Play audio")


def test_rejected_old_play_request_does_not_clear_new_playback(page, playback_dashboard):
    page.evaluate("""() => {
        const originalPlay = player.play.bind(player);
        player.play = () => {
            player.play = originalPlay;
            return new Promise((resolve, reject) => { window.rejectOldPlay = reject; });
        };
    }""")
    playback_button(page, "first").click()
    page.evaluate("loadJobs()")
    second = playback_button(page, "second")
    second.click()
    page.wait_for_function("() => !player.paused && player.currentTime > 0")
    page.evaluate("loadJobs()")
    page.evaluate("rejectOldPlay(new DOMException('Interrupted', 'AbortError'))")
    expect(second).to_have_text("❚❚ Playing")
    expect(playback_button(page, "first")).to_have_text("▶ Play audio")


def test_rejected_current_play_request_clears_refreshed_control(page, playback_dashboard):
    page.evaluate("""() => {
        player.play = () => new Promise((resolve, reject) => { window.rejectPlay = reject; });
    }""")
    first = playback_button(page, "first")
    first.click()
    page.evaluate("loadJobs()")
    page.evaluate("rejectPlay(new DOMException('Playback denied', 'NotAllowedError'))")
    expect(first).to_have_text("▶ Play audio")
    expect(first).to_have_attribute("aria-label", "Play first.wav")


def test_duplicate_filenames_in_distinct_roots_do_not_share_playback(page, playback_dashboard):
    data, items = playback_dashboard
    items[0]["source_path"] = items[1]["source_path"] = "same.wav"
    items[0]["source_id"] = "root-one"
    items[1]["source_id"] = "root-two"
    page.evaluate("loadJobs()")
    first = page.locator('.recording').filter(has_text="Transcript first").locator('button').first
    second = page.locator('.recording').filter(has_text="Transcript second").locator('button').first
    first.click()
    page.wait_for_function("() => !player.paused && player.currentTime > 0")
    data["items"] = [items[1], items[0]]
    page.evaluate("loadJobs()")
    expect(first).to_have_text("❚❚ Playing")
    expect(second).to_have_text("▶ Play audio")
    data["items"] = [items[1]]
    page.evaluate("loadJobs()")
    expect(second).to_have_text("▶ Play audio")
    data["items"] = [items[1], items[0]]
    page.evaluate("loadJobs()")
    expect(first).to_have_text("❚❚ Playing")
    second.click()
    page.wait_for_function("() => !player.paused && player.currentSrc.endsWith('/second.wav')")
    expect(first).to_have_text("▶ Play audio")
    expect(second).to_have_text("❚❚ Playing")


@pytest.mark.parametrize("terminal", ["ended", "error"])
def test_terminal_playback_restarts_with_one_click_after_refresh(page, playback_dashboard, terminal):
    first = playback_button(page, "first")
    first.click()
    page.wait_for_function("() => !player.paused && player.currentTime > 0")
    # Exercise the terminal-but-unpaused state which differs between media backends.
    page.evaluate("""terminal => {
        player.pause();
        Object.defineProperty(player, 'paused', {configurable: true, value: false});
        Object.defineProperty(player, terminal, {configurable: true, value: terminal === 'ended' ? true : {code: 3}});
        const play = player.play.bind(player);
        window.restartCalls = 0;
        player.play = () => {
            restartCalls++;
            delete player.paused; delete player[terminal];
            return play();
        };
    }""", terminal)
    page.evaluate("loadJobs()")
    expect(first).to_have_text("▶ Play audio")
    first.click()
    assert page.evaluate("restartCalls") == 1
    page.wait_for_function("() => !player.paused && player.currentTime > 0")
    expect(first).to_have_text("❚❚ Playing")


@pytest.mark.parametrize("source_id", ["root-two", "missing-root", None])
def test_last_heard_reveals_only_the_intended_root(page, playback_dashboard, source_id):
    data, items = playback_dashboard
    items[0]["source_path"] = items[1]["source_path"] = "same.wav"
    items[0]["source_id"], items[1]["source_id"] = "root-one", "root-two"
    page.route("**/api/v1/callsigns/last-heard?*", lambda route: route.fulfill(json={
        "configured": False, "total": 1,
        "items": [{"callsign": "KM7GHS", "source_path": "same.wav", "source_id": source_id}],
    }))
    # Install the response before navigation so the initial load cannot overwrite it.
    page.reload()
    page.evaluate("async () => { await loadJobs(); await loadCallsigns(); activatePanel('callsigns'); }")
    page.evaluate("""() => {
        const reveal = revealTranscript;
        window.revealFinished = false;
        revealTranscript = async (...args) => { await reveal(...args); window.revealFinished = true; };
    }""")
    page.get_by_role("button", name="Show transcript", exact=True).click()
    page.wait_for_function("() => window.revealFinished")
    if source_id == "root-two":
        expect(page.locator('.recording.linked-highlight')).to_have_count(1)
        expect(page.locator('.recording.linked-highlight')).to_have_attribute("data-source-id", "root-two")
        # Reordering must not affect the target either.
        data["items"].reverse()
        page.evaluate("async () => { await loadJobs(); activatePanel('callsigns'); }")
        page.get_by_role("button", name="Show transcript", exact=True).click()
        expect(page.locator('.recording.linked-highlight')).to_have_attribute("data-source-id", "root-two")
    else:
        expect(page.locator('.recording.linked-highlight')).to_have_count(0)


def test_last_heard_reveals_requested_root_beyond_transcript_limit(page, playback_dashboard):
    data, items = playback_dashboard
    items[0]["source_path"] = items[1]["source_path"] = "same.wav"
    items[0]["source_id"], items[1]["source_id"] = "root-one", "root-two"
    data["items"] = [items[0]]

    def recordings(route):
        params = parse_qs(urlparse(route.request.url).query)
        if params.get("source_path") == ["same.wav"]:
            matches = [
                item for item in items
                if item["source_path"] == params["source_path"][0]
                and item["source_id"] == params.get("source_id", [None])[0]
            ]
        else:
            matches = data["items"]
        route.fulfill(json={"items": matches, "total": len(matches)})

    page.route("**/api/v1/recordings?*", recordings)
    page.route("**/api/v1/callsigns/last-heard?*", lambda route: route.fulfill(json={
        "configured": False, "total": 1,
        "items": [{"callsign": "KM7GHS", "source_path": "same.wav", "source_id": "root-two"}],
    }))
    page.evaluate("""() => localStorage.setItem(
        `repeater-scribe:preferences:v1:${document.body.dataset.preferenceScope}`,
        JSON.stringify({"dashboard.transcriptLimit": 1, "dashboard.lastHeardLimit": 25})
    )""")
    page.reload()
    page.evaluate("async () => { await loadJobs(); await loadCallsigns(); activatePanel('callsigns'); }")
    expect(page.locator("#recordings .recording")).to_have_count(1)
    page.get_by_role("button", name="Show transcript", exact=True).click()
    expect(page.locator('.recording.linked-highlight')).to_have_count(1)
    expect(page.locator('.recording.linked-highlight')).to_have_attribute("data-source-id", "root-two")
