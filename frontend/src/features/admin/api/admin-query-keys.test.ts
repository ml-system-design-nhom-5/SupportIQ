import { describe, expect, it } from "vitest";

import { adminQueryKeys } from "@/features/admin/api/admin-query-keys";

describe("adminQueryKeys", () => {
  it("builds the key of the list under the feature's root key (TS-19)", () => {
    expect(adminQueryKeys.accounts()).toEqual(["admin", "accounts"]);
  });

  it("builds the key of the versions under the feature's root key (TS-19)", () => {
    expect(adminQueryKeys.versions()).toEqual(["admin", "versions"]);
  });
});
