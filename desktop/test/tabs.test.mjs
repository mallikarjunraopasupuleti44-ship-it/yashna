import test from "node:test";
import assert from "node:assert/strict";
import { TabManager } from "../src/tabs.ts";
function setup() {
  const tabs = new TabManager(
    (id) => ({
      state: {
        id,
        title: "",
        url: "",
        loading: false,
        back: false,
        forward: false,
        error: "",
      },
      visible: false,
      closed: 0,
      show(value) {
        this.visible = value;
      },
      dispose() {
        this.closed++;
      },
    }),
    () => {},
  );
  tabs.create();
  return tabs;
}
test("stable IDs survive switching, movement and background state changes", () => {
  const tabs = setup(),
    one = tabs.get(tabs.active);
  tabs.create();
  const two = tabs.get(tabs.active);
  assert.notEqual(one.state.id, two.state.id);
  assert.equal(one.visible, false);
  one.state.url = "https://example.test";
  one.state.error = "Page stopped";
  tabs.move(two.state.id, -1);
  assert.deepEqual(
    tabs.states().map((t) => t.id),
    [two.state.id, one.state.id],
  );
  assert.equal(tabs.active, two.state.id);
  assert.equal(two.state.error, "");
  tabs.cycle();
  assert.equal(tabs.active, one.state.id);
  assert.equal(one.visible, true);
  assert.equal(two.visible, false);
});
test("closing drops references, chooses adjacent tab and replaces the final tab", () => {
  const tabs = setup(),
    one = tabs.get(tabs.active);
  tabs.create();
  const two = tabs.get(tabs.active);
  tabs.create();
  const three = tabs.get(tabs.active);
  tabs.close(one.state.id);
  assert.equal(tabs.active, three.state.id);
  tabs.close(three.state.id);
  assert.equal(tabs.active, two.state.id);
  tabs.close(two.state.id);
  assert.equal(tabs.states().length, 1);
  for (const t of [one, two, three]) {
    assert.equal(t.closed, 1);
    assert.throws(() => tabs.get(t.state.id));
  }
  const last = tabs.get(tabs.active);
  tabs.dispose();
  tabs.dispose();
  assert.equal(last.closed, 1);
  assert.deepEqual(tabs.states(), []);
  assert.throws(() => tabs.create());
});
