import "@testing-library/jest-dom";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

// Ensure a clean, working localStorage implementation even under Node 25+ experimental webstorage
const _memStorage: Record<string, string> = {};
const storageMock: Storage = {
  get length() {
    return Object.keys(_memStorage).length;
  },
  clear() {
    Object.keys(_memStorage).forEach((k) => delete _memStorage[k]);
  },
  getItem(key: string) {
    return Object.prototype.hasOwnProperty.call(_memStorage, key) ? _memStorage[key] : null;
  },
  key(index: number) {
    return Object.keys(_memStorage)[index] ?? null;
  },
  removeItem(key: string) {
    delete _memStorage[key];
  },
  setItem(key: string, value: string) {
    _memStorage[key] = String(value);
  },
};

Object.defineProperty(globalThis, "localStorage", { value: storageMock, configurable: true, writable: true });
Object.defineProperty(window, "localStorage", { value: storageMock, configurable: true, writable: true });

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

if (!window.matchMedia) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}
