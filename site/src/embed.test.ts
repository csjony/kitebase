import { describe, expect, it } from "vitest";
import fixture from "./embed.fixture.json";
import { embed, fnv1a, tsquery } from "./embed";

describe("the browser embedder matches Python", () => {
  it("hashes like Python", () => {
    expect(fnv1a("")).toBe(0x811c9dc5);
    expect(fnv1a("a")).toBe(0xe40c292c);
    expect(fnv1a("foobar")).toBe(0xbf9cf968);
  });
  it.each(fixture.map((f) => [f.text, f.vector] as const))("embeds %j identically", (text, vector) => {
    const got = embed(text);
    expect(got.length).toBe(vector.length);
    expect(Math.max(...got.map((x, i) => Math.abs(x - vector[i]!)))).toBeLessThan(1e-12);
  });
  it("builds the same OR query", () => {
    expect(tsquery("Who approves a 15% discount? (sales) & more!")).toBe("approves | 15 | discount | sales | more");
    expect(tsquery("money back")).toBe("money | back | refund");
  });
});
