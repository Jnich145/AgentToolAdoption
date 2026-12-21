import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch();
try {
  for (let width of [1340, 390, 768, 860]) {
    const page = await browser.newPage({
      viewport: { width, height: width > 900 ? 860 : 850 },
      offline: true,
    });
    const problems = [];
    page.on("pageerror", (e) => problems.push(e.message));
    page.on("request", (req) => {
      if (!req.url().startsWith("file:")) problems.push(req.url());
    });
    await page.goto(new URL("../study/report.html", import.meta.url).href);

    assert.equal(await page.locator(".triplet button").count(), 108);
    assert.equal(await page.locator("article").count(), 3);
    assert.equal(await page.locator("#matched tr").count(), 4);
    const check = async () =>
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth > innerWidth,
        ),
        false,
        "Horizontal overflow on " + width,
      );
    await check();
    await page.locator("#metric").selectOption("used");
    assert.equal(await page.locator(".triplet .hit").count(), 16);
    await page.getByRole("button", { name: "More calls" }).click();
    assert.match(await page.locator("#insight").textContent(), /1,735/);
    await page.locator("article").last().locator("summary").nth(1).click();
    assert.match(
      await page.locator("details[open] pre").first().textContent(),
      /No matching/,
    );
    await page.getByRole("button", { name: "Missing evidence" }).click();
    assert.match(
      await page.locator("article").nth(1).textContent(),
      /Rejected request/,
    );
    await page.getByRole("button", { name: "Next comparison" }).click();
    await page.locator("#case").selectOption("P3");
    await page.locator("#seed").selectOption("315");
    assert.equal(
      await page.locator("#compare .result").first().textContent(),
      "lagoon",
    );
    await page.locator("#metric").selectOption("grounded");
    assert.equal(await page.locator(".triplet .hit").count(), 69);
    await page.locator(".triplet button").first().click();
    assert.equal(await page.locator("#case").inputValue(), "F1");
    await page.locator("summary").filter({ hasText: "Source files" }).click();
    assert.match(
      await page.locator("#source").textContent(),
      /HOLD_MINUTES = 23/,
    );
    await check();
    await page.locator("#metric").selectOption("references");
    assert.equal(await page.locator(".triplet .hit").count(), 74);
    await page.locator("#metric").selectOption("correct");
    assert.equal(await page.locator(".triplet .hit").count(), 95);
    const [d] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#export").click(),
    ]);
    assert.equal(d.suggestedFilename(), "tool-adoption-results.json");
    assert.deepEqual(problems, []);
    console.log(width, "passed all tests, offline");
    await page.close();
  }
} finally {
  await browser.close();
}
