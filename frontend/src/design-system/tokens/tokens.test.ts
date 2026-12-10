/**
 * The color pairs of the palette "Graphite" meet the contrast that the visual refresh design lists
 * for them (UI-30, WCAG 2.2 AA): 4.5:1 for text, and 3:1 for the border of a control.
 */
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

/** The test runs in `frontend/`, where Vitest starts (CSS imports are empty in tests). */
const tokens = readFileSync("src/design-system/tokens/tokens.css", "utf8");

/**
 * Read a color role of tokens.css.
 *
 * @param role - The role, such as `text-muted`.
 * @returns The hex value.
 */
function readColor(role: string): string {
  const match = new RegExp(`--color-${role}: (#[0-9a-f]{6});`).exec(tokens);
  if (match?.[1] === undefined) {
    throw new Error(`tokens.css has no color ${role}.`);
  }
  return match[1];
}

/**
 * Compute the relative luminance of a color (WCAG 2.2).
 *
 * @param hex - The color, as `#rrggbb`.
 * @returns The luminance, from 0 to 1.
 */
function luminance(hex: string): number {
  const channels = [1, 3, 5].map((start) => {
    const value = Number.parseInt(hex.slice(start, start + 2), 16) / 255;
    return value <= 0.039_28 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  const [red = 0, green = 0, blue = 0] = channels;
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/**
 * Compute the contrast ratio of two colors (WCAG 2.2).
 *
 * @param first - One color.
 * @param second - The other color.
 * @returns The ratio, from 1 to 21.
 */
function contrast(first: string, second: string): number {
  const [lighter, darker] = [luminance(first), luminance(second)].sort((a, b) => b - a);
  return ((lighter ?? 0) + 0.05) / ((darker ?? 0) + 0.05);
}

describe("the palette Graphite (visual refresh design, Palette)", () => {
  it("holds the values of the design", () => {
    expect({
      background: readColor("background"),
      border: readColor("border"),
      borderStrong: readColor("border-strong"),
      text: readColor("text"),
      textMuted: readColor("text-muted"),
      primary: readColor("primary"),
      info: readColor("info"),
      infoSubtle: readColor("info-subtle"),
      ai: readColor("ai"),
      aiSubtle: readColor("ai-subtle"),
    }).toEqual({
      background: "#f5f6f8",
      border: "#e4e7ec",
      borderStrong: "#6b7280",
      text: "#111827",
      textMuted: "#4b5563",
      primary: "#1f2937",
      info: "#0e6390",
      infoSubtle: "#eef6fb",
      ai: "#3f4a85",
      aiSubtle: "#eff1f8",
    });
  });

  it.each([
    ["text", "surface", 4.5],
    ["text", "background", 4.5],
    ["text-muted", "surface", 4.5],
    ["text-muted", "background", 4.5],
    ["primary", "surface", 4.5],
    ["primary-foreground", "primary", 4.5],
    ["focus-ring", "surface", 3],
    ["info", "surface", 4.5],
    ["info", "info-subtle", 4.5],
    ["ai", "surface", 4.5],
    ["ai", "ai-subtle", 4.5],
    ["success", "success-subtle", 4.5],
    ["warning", "warning-subtle", 4.5],
    ["danger", "danger-subtle", 4.5],
    ["border-strong", "surface", 3],
    ["border-strong", "background", 3],
  ] as const)(
    "shows %s on %s with a contrast of at least %s:1",
    (foreground, background, least) => {
      expect(contrast(readColor(foreground), readColor(background))).toBeGreaterThanOrEqual(least);
    },
  );
});
