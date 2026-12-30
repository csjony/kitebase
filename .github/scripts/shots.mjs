// Plays the demo page on a desktop and a phone, fails if it doesn't show what it should, has an
// accessibility fault or logs an error, and saves the README's pictures.
import { chromium } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";
import { mkdirSync } from "node:fs";

const [url, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const check = (ok, what) => { if (!ok) throw new Error(what); };

for (const [name, options] of [
  ["desktop", { viewport: { width: 1280, height: 860 } }],
  ["phone", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
]) {
  const context = await browser.newContext(options);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  const asked = (who, q) => page.waitForFunction(([w, x]) => document.body.dataset.asked === `${w}|${x}`, [who, q], { timeout: 60_000 });
  const shot = async (n) => { if (name === "desktop") { await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(500); await page.screenshot({ path: `${out}/${n}.png` }); } };
  const audit = async (where) => {
    const { violations } = await new AxeBuilder({ page }).analyze();
    check(!violations.length, `${name}, ${where}: ${violations.map((v) => `${v.id} (${v.nodes[0].target})`).join(", ")}`);
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    check(over <= 0, `${name}, ${where}: the page is ${over}px too wide`);
  };

  // An answer is there before the database is.
  await page.goto(url);
  await asked("support-assistant", "hybrid|Who has to approve a 15% discount?");
  await page.locator(".page").getByText("From 10% to 20% needs the sales manager").waitFor();
  check((await page.locator(".bay.shut").count()) === 2, "the support assistant should have two closed shelves");
  await audit("first answer");
  await shot("answer");

  // The HR assistant finds "annual leave" from "vacation days".
  await page.getByRole("radio", { name: /HR assistant/ }).click();
  await page.locator("#tries").getByRole("button", { name: "How many vacation days do I get a year?" }).click();
  await asked("people-ops", "hybrid|How many vacation days do I get a year?");
  await page.locator(".blk.hot").getByText("25 days of annual leave").waitFor();
  await shot("leave");

  // The engineering bot asks the same and never sees that shelf, even by name.
  await page.getByRole("radio", { name: /Engineering bot/ }).click();
  await asked("eng-bot", "hybrid|How many vacation days do I get a year?");
  check(!(await page.locator("#hits").innerText()).includes("leave.md"), "a closed document reached the engineering bot");
  await shot("closed");
  await page.getByRole("button", { name: "Try to read it anyway", exact: true }).click();
  await page.getByText("No readable document at 'leave.md'").waitFor();
  await audit("closed shelf");
  if (name === "desktop") await page.locator("#found").screenshot({ path: `${out}/refused.png` });

  // A question of the visitor's own runs on the database in the browser.
  await page.getByRole("radio", { name: /Your own laptop/ }).click();
  await page.getByLabel("Question", { exact: true }).fill("do I need a doctor's note when I'm ill");
  await page.keyboard.press("Enter");
  await asked("local", "hybrid|do I need a doctor's note when I'm ill");
  await page.locator(".hit").first().getByText("Sick leave").waitFor();
  await shot("own-words");
  await page.getByRole("radio", { name: "Exact words only" }).click();
  await asked("local", "keyword|do I need a doctor's note when I'm ill");
  await page.getByText("What went over the wire").click();
  await page.getByText("This search ran just now in your browser").waitFor();
  await audit("own question");

  // Any square of the score board asks its question.
  await page.getByRole("button", { name: /^Test 5:/ }).click();
  await page.locator(".hit").first().getByText("Expenses", { exact: false }).first().waitFor();
  if (name === "desktop") await page.locator("#scores").screenshot({ path: `${out}/scores.png` });

  check(!errors.length, `${name}: ${errors.join("; ")}`);
  await context.close();
}
await browser.close();
console.log("The page works on a desktop and a phone.");
