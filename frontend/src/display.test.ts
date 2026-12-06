import { describe, expect, it } from "vitest";
import { categoryLabel, formatPercent, formatTimestamp, guardrailExplanation, guardrailLabel, pageCount, statusLabel } from "./display";

describe("display helpers", () => {
  it("uses the backend's lifecycle vocabulary", () => {
    expect(statusLabel("awaiting_human")).toBe("AWAITING HUMAN");
    expect(statusLabel("new")).toBe("NEW");
  });
  it("labels every guardrail outcome, and an unchecked ticket is never PASSED", () => {
    expect(guardrailLabel("requires_human_review")).toBe("REVIEW REQUIRED");
    expect(guardrailLabel("blocked_restricted_content")).toBe("BLOCKED");
    expect(guardrailLabel(null)).toBe("NOT CHECKED");
    for (const s of ["passed", "requires_human_review", "ungrounded", "blocked_restricted_content", null] as const) {
      expect(guardrailExplanation(s).length > 20).toBe(true);
    }
  });
  it("formats categories", () => {
    expect(categoryLabel("vpn")).toBe("VPN");
    expect(categoryLabel("security")).toBe("Security");
    expect(categoryLabel(null)).toBe("-");
  });
  it("shows null as 'not measured', never as 0%", () => {
    expect(formatPercent(null)).toBe("not measured");
    expect(formatPercent(0)).toBe("0.0%");
    expect(formatPercent(0.857)).toBe("85.7%");
  });
  it("passes an unparseable timestamp through instead of 'Invalid Date'", () => expect(formatTimestamp("nope")).toBe("nope"));
  it("computes page counts", () => {
    expect(pageCount(0, 50)).toBe(1);
    expect(pageCount(51, 50)).toBe(2);
  });
});
