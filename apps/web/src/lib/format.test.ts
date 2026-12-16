import { describe, expect, it } from "vitest";
import { fmt, ordinal } from "./format";

describe("fmt.top", () => {
  it("never rounds the very top of the list to zero", () => {
    expect(fmt.top(1, 1_296_739)).toBe("top 0.01%");
    expect(fmt.top(500, 1_296_739)).toBe("top 0.04%");
    expect(fmt.top(12_968, 1_296_739)).toBe("top 1%");
    expect(fmt.top(64_841, 1_296_739)).toBe("top 5%");
  });
});

describe("ordinal", () => {
  it("uses the right suffix, including the teens", () => {
    expect(ordinal(1)).toBe("1st");
    expect(ordinal(22)).toBe("22nd");
    expect(ordinal(93)).toBe("93rd");
    expect(ordinal(11.5)).toBe("11th");
    expect(ordinal(99.99)).toBe("100th");
  });
});

describe("fmt.oneIn", () => {
  it("states a tiny base rate as one in N", () => {
    expect(fmt.oneIn(62 / 1_259_128)).toBe("1 in 20,300");
  });
});
