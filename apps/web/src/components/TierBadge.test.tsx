import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TierBadge } from "./TierBadge";

describe("TierBadge", () => {
  it("always carries a text label, never color alone", () => {
    render(<TierBadge tier="high" />);
    expect(screen.getByText("High")).toBeInTheDocument();
  });
  it("shows a dash without a tier", () => {
    render(<TierBadge tier={null} />);
    expect(screen.getByText("-")).toBeInTheDocument();
  });
});
