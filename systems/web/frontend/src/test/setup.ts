import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, vi } from "vitest";
import { cleanup, configure } from "@testing-library/react";
import { FakeWebSocket } from "./fakeSocket";
import { FakeChart } from "./fakeKlinecharts";

// Screens load several things one after another; a slow machine must not turn that into a flaky failure.
configure({ asyncUtilTimeout: 3000 });

// The chart library needs a canvas, which jsdom lacks: every test gets the recording stand-in.
vi.mock("klinecharts", async () => await import("./fakeKlinecharts"));

beforeEach(() => {
  FakeWebSocket.reset();
  FakeChart.reset();
  vi.stubGlobal("WebSocket", FakeWebSocket);
  // jsdom has no layout, so nothing ever resizes: an inert observer is all the chart needs.
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

// The shell's status bar fetches prices and account figures on every page. Left in, it would use up the calls a page test stages and
// repeat the figures the page is asserting on. Its own test (layout/StatusBar.test.tsx) puts it back.
vi.mock("../layout/StatusBar", () => ({ StatusBar: () => null }));
