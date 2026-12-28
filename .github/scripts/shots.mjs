// README screenshots, failing if the page doesn't show what it should.
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [url, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));

await page.goto(url);
await page.getByText("Try asking").waitFor({ timeout: 120_000 });
await page.getByRole("button", { name: "How many vacation days do I get a year?" }).click();
await page.getByRole("button", { name: /^leave\.md#L/ }).first().waitFor();
await page.getByText("25 days of annual leave").first().waitFor();
await page.screenshot({ path: `${out}/search.png` });

// A token that reads only engineering: the leave policy disappears from results.
await page.selectOption("#client", "eng-bot");
await page.getByText("spaces: engineering").first().waitFor();
await page.screenshot({ path: `${out}/permissions.png` });

await page.selectOption("#client", "local");
await page.fill("#q", "next_cursor");
await page.press("#q", "Enter");
await page.getByRole("button", { name: /^api-style\.md#L/ }).first().waitFor();
await page.getByRole("radio", { name: "keyword" }).click();
await page.getByText("keyword · ").first().waitFor();
await page.screenshot({ path: `${out}/keyword.png` });

await page.getByRole("tab", { name: "Evals" }).click();
await page.getByText("Gate: passed").waitFor();
await page.screenshot({ path: `${out}/evals.png` });

await page.getByRole("tab", { name: "Connect an assistant" }).click();
await page.getByText("claude mcp add kitebase").waitFor();
await page.screenshot({ path: `${out}/connect.png` });

if (errors.length) { console.error(errors); process.exit(1); }
await browser.close();
