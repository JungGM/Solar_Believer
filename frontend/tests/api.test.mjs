import assert from "node:assert/strict";
import test from "node:test";
import { getJson, requestJson } from "../src/api.js";

test("uses the visiting computer's HTTPS origin without newer AbortSignal helpers", async (t) => {
  t.mock.method(AbortSignal, "timeout", () => { throw new Error("unsupported"); });
  t.mock.method(AbortSignal, "any", () => { throw new Error("unsupported"); });
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "/api/v1/workspace/plants");
    assert.equal(options.signal.aborted, false);
    return Response.json({ plants: [{ id: "plant:a" }] });
  });
  assert.deepEqual(await getJson("workspace/plants"), { plants: [{ id: "plant:a" }] });
});

test("times out even when the caller supplies a cancellation signal", async (t) => {
  t.mock.method(globalThis, "fetch", (_, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
  }));
  await assert.rejects(requestJson("collection", { signal: new AbortController().signal }, 5), /서버 응답이 지연/);
});

test("preserves caller cancellation", async (t) => {
  const controller = new AbortController();
  t.mock.method(globalThis, "fetch", (_, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
  }));
  const pending = getJson("workspace/plants", controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
});

test("preserves server validation details", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json({ detail: "입력 자료 없음" }, { status: 422 }));
  await assert.rejects(requestJson("prediction-lab/experiments"), /입력 자료 없음/);
});

test("reports a proxy HTML error using its HTTP status", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response("<html>Gateway timeout</html>", { status: 504 }));
  await assert.rejects(getJson("collection"), /HTTP 504/);
});

test("preserves the delete method and accepts empty responses", async (t) => {
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(options.method, "DELETE");
    assert.equal(options.headers["Content-Type"], "application/json");
    return new Response(null, { status: 204 });
  });
  assert.equal(await requestJson("model-analysis/models/Ver1_2?revision=1", { method: "DELETE" }), null);
});
