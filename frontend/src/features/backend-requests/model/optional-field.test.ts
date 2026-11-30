import { describe, expect, it } from "vitest";

import { optionalField } from "@/features/backend-requests/model/optional-field";

describe("optionalField", () => {
  it("leaves the property out when the value is undefined, as exactOptionalPropertyTypes needs", () => {
    expect(optionalField("traceId", undefined)).toStrictEqual({});
  });

  it.each([
    ["a text", "4bf92f3577b34da6a3ce929d0e0e4736"],
    ["an empty text", ""],
    ["0", 0],
    ["false", false],
    ["null", null],
  ])("keeps the property when the value is %s", (_case, value) => {
    expect(optionalField("value", value)).toStrictEqual({ value });
  });
});
