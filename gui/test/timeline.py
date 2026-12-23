# uv run --no-project --with playwright gui/test/timeline.py (Windows, installed Edge)
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""window.__TAURI__ = {
      core: {invoke: async () => ({models: [], downloads: [], charters: []})}, event: {listen() {}},
      webview: {getCurrentWebview: () => ({onDragDropEvent() {}})},
      window: {getCurrentWindow: () => ({onCloseRequested() {}})}
    };""")
    page.goto((Path(__file__).resolve().parents[1] / "ui/index.html").as_uri())
    page.evaluate("""() => {
      const chartAt = (beats, pos) => ({level: '12', bpms: [[0,0,120]], groups: beats.map(beat =>
        ({beat, time: beat/2, notes: [{kind: 'tap', pos, slides: []}]}))});
      enter({title: 'Test', first: 0, history: [], charts: {5: chartAt([2,6,9], '1')},
        takes: [{name: 'Take', first: 0, charts: {5: chartAt([2,3,4], '7')}}]}, 5);
    }""")
    main = page.locator("#ed-timeline").bounding_box()
    row = page.locator("#ed-tracks").bounding_box()["y"] + 20
    ruler = main["y"] + 12
    lanes = main["y"] + 100
    strip = main["y"] + 79

    def x(beat):
        return main["x"] + page.evaluate("b => timeline.x(b / 2)", beat)

    mouse = page.mouse
    mouse.click(x(2), ruler)
    page.keyboard.press("i")
    mouse.down()
    mouse.move(x(5), ruler, steps=4)
    mouse.up()
    page.keyboard.press("o")
    assert page.evaluate("ed.range") == [2, 5]
    mouse.move(x(5), row)
    mouse.down()
    mouse.move(x(4), row)
    mouse.up()
    assert page.evaluate("ed.range") == [2, 4]
    mouse.move(x(3), row)
    mouse.down()
    mouse.move(x(7), lanes)
    assert page.evaluate("timeline.drop.ranges") == [[6, 8]]
    assert page.evaluate("ed.undo.length") == 0
    mouse.up()
    assert page.evaluate("ed.chart.notes.map(n => [n.beat,n.pos])") == [[2, '1'], [6, '7'], [7, '7'], [9, '1']]
    page.keyboard.press("Control+z")
    assert page.evaluate("ed.chart.notes.map(n => n.beat)") == [2, 6, 9]
    page.evaluate("ed.chart.notes[1].dur = 1.5; ed.setRange(2,4)")
    mouse.move(x(3), row)
    mouse.down()
    mouse.move(x(7), lanes)
    assert page.evaluate("timeline.drop.blocked")
    mouse.up()
    assert page.evaluate("ed.undo.length") == 0
    page.keyboard.press("Escape")
    mouse.move(x(2), row)
    mouse.down()
    mouse.move(x(4), row, steps=4)
    mouse.move(x(4), lanes)
    assert page.evaluate("timeline.drop.ranges") == [[2, 4]]
    page.keyboard.press("Escape")
    mouse.up()
    assert page.evaluate("ed.undo.length") == 0
    page.keyboard.press("Enter")
    assert page.evaluate("ed.chart.notes.map(n => n.pos)") == ['7', '7', '1', '1']

    # the clip that Enter made: move, trim, razor, delete, save
    def pos():
        return page.evaluate("ed.chart.notes.map(n => [n.beat, n.pos])")

    def drag(a, b, y=strip):
        mouse.move(a, y)
        mouse.down()
        mouse.move(b, y, steps=4)
        mouse.up()

    drag(x(3), x(13))
    assert pos() == [[2, '1'], [6, '1'], [9, '1'], [12, '7'], [13, '7']]
    drag(x(14) - 2, x(15) - 2)
    assert pos()[-1] == [14, '7'], "trimming out brings back the rest of the take"
    page.keyboard.press("c")
    mouse.click(x(13), strip)
    page.keyboard.press("q")
    drag(x(14), x(17))
    assert pos() == [[2, '1'], [6, '1'], [9, '1'], [12, '7'], [16, '7'], [17, '7']]
    page.keyboard.press("Delete")
    assert pos() == [[2, '1'], [6, '1'], [9, '1'], [12, '7']]
    page.evaluate("ed.chart.notes[1].dur = 0")
    page.keyboard.press("c")
    mouse.click(x(8), lanes)
    page.keyboard.press("q")
    drag(x(9.5), x(10.5))
    assert pos() == [[2, '1'], [6, '1'], [10, '1']], "bare chart can be cut and moved, over another clip"
    page.keyboard.press("Alt+ArrowLeft")
    assert pos()[-1] == [9.75, '1']

    # several clips: snapping, picking, copying, rippling
    page.evaluate("""() => {
      const clip = (range, pos) => ({range, name: pos, recipe: null, notes: [0,1,2,3,4,5,6,7,8,9,10,11].map(b => newNote(pos, b))});
      ed.setRange(null);
      commit({}, {base: [newNote('1', 0), newNote('1', 12)], clips: [clip([2,4], '7'), clip([6.1,8], '8')]});
    }""")

    def clips():
        return page.evaluate("ed.chart.clips.map(c => c.range.map(b => +b.toFixed(3)))")

    drag(x(3), x(5) + 2)
    assert sorted(clips()) == [[4.1, 6.1], [6.1, 8]], "the end snaps to the other clip, off the grid"
    page.keyboard.press("Control+z")
    mouse.click(x(3), strip)
    page.keyboard.down("Shift")
    mouse.click(x(7), strip)
    page.keyboard.up("Shift")
    assert page.evaluate("ed.picked.length") == 2
    drag(x(3), x(4))
    assert clips() == [[3, 5], [7.1, 9]], "both move"
    page.keyboard.press("Control+c")
    page.evaluate("ed.seek(ed.first + 8)")
    page.keyboard.press("Control+v")
    assert clips()[2:] == [[16, 18], [20.1, 22]] and page.evaluate("ed.picked.length") == 2
    page.keyboard.press("Control+z")
    mouse.click(x(4), strip)
    page.keyboard.down("Control")
    drag(x(5) - 2, x(4) - 2)
    page.keyboard.up("Control")
    assert clips() == [[3, 4], [6.1, 8]] and pos()[-1] == [11, '1'], "ripple trim pulls everything after it"
    mouse.click(x(3.5), strip)
    page.keyboard.press("Shift+Delete")
    assert clips() == [[5.1, 7]] and pos()[-1] == [10, '1'] and pos()[0] == [0, '1']
    ranges = page.evaluate("ed.chart.clips.map(c => c.range)")
    count = len(pos())
    page.evaluate("""() => {
      const c = JSON.parse(JSON.stringify(ed.chart));
      enter({title: 'Test', first: 0, history: [], takes: [], layers: {5: {base: c.base, clips: c.clips}},
        charts: {5: {...c, groups: toGroups(c.notes, c.bpms)}}}, 5);
    }""")
    assert page.evaluate("ed.chart.clips.map(c => c.range)") == ranges and page.evaluate("ed.chart.notes.length") == count
    page.wait_for_timeout(100)
    if len(sys.argv) > 1:
        page.screenshot(path=sys.argv[1])
    assert not errors, errors
    browser.close()
