import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";
import { openRunSocket } from "../src/lib/runSocket.ts";

let sockets;
class FakeSocket {
  sent = [];
  constructor(url) {
    this.url = url;
    sockets.push(this);
  }
  send(data) {
    this.sent.push(data);
  }
  close() {}
}

let downs;
const open = () =>
  openRunSocket("ws://x/ws", "the-id", {
    onOpen() {},
    onEvent() {},
    onDown: (willRetry) => downs.push(willRetry),
  });
const message = (type) => ({ data: JSON.stringify({ type, data: {} }) });

beforeEach(() => {
  sockets = [];
  downs = [];
  globalThis.WebSocket = FakeSocket;
  mock.timers.reset();
  mock.timers.enable({ apis: ["setTimeout"] });
});

test("does not reconnect after completion, even if the close looks abnormal", () => {
  open();
  sockets[0].onopen();
  sockets[0].onmessage(message("complete"));
  sockets[0].onclose({ code: 1006 });
  mock.timers.tick(120000);
  assert.equal(sockets.length, 1);
  assert.deepEqual(downs, [false]);
});

test("does not reconnect after a normal close or a refusal", () => {
  for (const code of [1000, 1008]) {
    sockets = [];
    open();
    sockets[0].onclose({ code });
    mock.timers.tick(120000);
    assert.equal(sockets.length, 1);
  }
});

test("an agent error is not treated as the end of the run", () => {
  open();
  sockets[0].onmessage(message("error"));
  sockets[0].onclose({ code: 1006 });
  mock.timers.tick(1000);
  assert.equal(sockets.length, 2);
});

test("reconnects after drops with backoff, up to the cap", () => {
  open();
  for (const delay of [1000, 2000, 4000, 8000, 16000, 30000]) {
    const n = sockets.length;
    sockets.at(-1).onopen(); // opening alone must not reset the cap
    sockets.at(-1).onclose({ code: 1006 });
    mock.timers.tick(delay - 1);
    assert.equal(sockets.length, n);
    mock.timers.tick(1);
    assert.equal(sockets.length, n + 1);
  }
  sockets.at(-1).onclose({ code: 1006 });
  mock.timers.tick(120000);
  assert.equal(sockets.length, 7);
  assert.equal(downs.at(-1), false);
});

test("disconnecting cancels a pending reconnect", () => {
  const stop = open();
  sockets[0].onclose({ code: 1006 });
  stop();
  mock.timers.tick(120000);
  assert.equal(sockets.length, 1);
});

test("sends the ID as the first message, not in the URL", () => {
  open();
  sockets[0].onopen();
  assert.deepEqual(sockets[0].sent, ['{"client_id":"the-id"}']);
  assert.ok(!sockets[0].url.includes("the-id"));
});
