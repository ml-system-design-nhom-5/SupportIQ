import { describe, expect, it } from "vitest";

import type { RequestFailure } from "@/features/backend-requests/model/request-failure";
import { classifyWriteFailure } from "@/features/backend-requests/model/write-failure";

/** A `502` with a Problem Details body of `422`: the write may have happened. */
const refusalWith502: RequestFailure = {
  kind: "problem",
  status: 502,
  problemType: "invalid_request",
};

/** A `504` with a Problem Details body of `404`: the write may have happened. */
const notFoundWith504: RequestFailure = { kind: "problem", status: 504, problemType: "not_found" };

describe("classifyWriteFailure", () => {
  it("answers a 422 with refused before it checks whether the write may have happened", () => {
    expect(classifyWriteFailure(refusalWith502, ["not_found"])).toBe("refused");
  });

  it("answers a handled category with itself before it checks whether the write may have happened", () => {
    expect(classifyWriteFailure(notFoundWith504, ["not_found"])).toBe("not_found");
  });

  it("answers a category that the form does not handle with outcome_unknown when the write may have happened", () => {
    expect(classifyWriteFailure(notFoundWith504, ["permission_denied"])).toBe("outcome_unknown");
  });
});
