import { describe, expect, it } from "vitest";

import { formatCharacterCount, yesNo } from "@/features/console/model/developer-judge";

describe("formatCharacterCount (ESC-05)", () => {
  it.each([
    [0, "0 characters"],
    [1, "1 character"],
    [212, "212 characters"],
    [1500, "1,500 characters"],
  ])("formats %i as %s", (count, text) => {
    expect(formatCharacterCount(count)).toBe(text);
  });
});

describe("yesNo", () => {
  it("names a flag in words", () => {
    expect(yesNo(true)).toBe("Yes");
    expect(yesNo(false)).toBe("No");
  });
});
