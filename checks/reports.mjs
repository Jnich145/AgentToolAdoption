import { chromium } from "playwright";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const root = mkdtempSync(join(tmpdir(), "tool-adoption-"));
const browser = await chromium.launch();
try {
  for (const mode of ["scan", "compare"]) {
    const out = join(root, mode);
    const flags =
      mode === "scan"
        ? ["--available", "claude=Read", "--available", "claude=Edit"]
        : ["--max-regressions", "0", "--require-tool", "symbol"];
    const cmd = spawnSync("python3", [
      "-m",
      "tool_adoption",
      mode,
      "--demo",
      ...flags,
      "--out",
      out,
    ]);
    assert.equal(cmd.status, mode === "scan" ? 0 : 1, cmd.stderr.toString());
    for (const width of [390, 768, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 820 },
        offline: true,
      });
      const issues = [];
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:"))
          issues.push("Unexpected nonlocal request");
      });
      await page.goto(pathToFileURL(join(out, "index.html")).href);
      const check = async () =>
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      await check();
      if (mode === "scan") {
        assert.equal(await page.locator("tbody tr").count(), 6);
        assert.match(
          await page.locator("#readout").innerText(),
          /1 declared tool had no calls/,
        );
        await page.getByRole("button", { name: "Read", exact: true }).click();
        assert.equal(await page.locator("#callList .row").count(), 1);
        await page
          .locator("#legend button")
          .filter({ hasText: "Error" })
          .click();
        assert.equal(await page.locator("#pick option").count(), 2);
        await page.locator("#filters button").click();
        assert.match(
          await page.locator("#inspect h3").innerText(),
          /codex-exec/,
        );
      } else {
        assert.equal(
          (await page.locator("#verdict").innerText()).trim(),
          "CI FAIL",
        );
        assert.equal(await page.locator("#pick option").count(), 6);
        await page
          .locator("#legend button")
          .filter({ hasText: "Gain" })
          .click();
        assert.equal(await page.locator("#pick option").count(), 3);
        await page.locator("#filter").fill("symbol");
        assert.equal(await page.locator("tbody tr").count(), 1);
        await page.getByRole("button", { name: "symbol", exact: true }).click();
        assert.equal(await page.locator("#pick option").count(), 16);
        await page.locator("#outcome").selectOption("both_pass");
        assert.match(
          await page.locator("#inspect").innerText(),
          /Change in effort/,
        );
      }
      await check();
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.locator("#download").click(),
      ]);
      assert.deepEqual(
        JSON.parse(readFileSync(await file.path())),
        JSON.parse(readFileSync(join(out, "report.json"))),
      );
      assert.deepEqual(issues, []);
      await page.close();
    }
    console.log(mode, "passed at 390, 768 and 1280px");
  }
} finally {
  await browser.close();
  rmSync(root, { recursive: true, force: true });
}
