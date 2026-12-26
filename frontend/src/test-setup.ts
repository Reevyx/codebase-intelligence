import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ""; });
Element.prototype.scrollIntoView ??= () => {};  // jsdom no lo trae
