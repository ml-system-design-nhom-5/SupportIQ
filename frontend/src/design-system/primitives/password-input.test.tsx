import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PasswordInput } from "@/design-system/primitives/password-input";
import { renderUi } from "@/test/render-app";

describe("PasswordInput", () => {
  it("shows the eye while hidden and the crossed eye while shown, with one fixed name (UI-46)", async () => {
    const { user } = renderUi(
      <PasswordInput autoComplete="current-password" aria-label="Password" />,
    );
    const toggle = screen.getByRole("button", { name: "Show password" });

    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(toggle.querySelector("svg")).toHaveClass("lucide-eye");

    await user.click(toggle);

    expect(screen.getByRole("button", { name: "Show password" })).toBe(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(toggle.querySelector("svg")).toHaveClass("lucide-eye-off");
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");
  });
});
