/* Screenshot + responsive checks for the About page at mobile/desktop widths.
   Uses the puppeteer-core already present in documentation/node_modules.
   Run from documentation/:  node shot_about.js */
const puppeteer = require("puppeteer-core");
const path = require("path");

const CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const OUT = path.join(__dirname, "build");
const URL = "http://127.0.0.1:5000/about";

const SIZES = [
  { name: "mobile", width: 390, height: 844, isMobile: true, hasTouch: true, dsf: 2 },
  { name: "tablet", width: 768, height: 1024, isMobile: true, hasTouch: true, dsf: 2 },
  { name: "desktop", width: 1280, height: 900, isMobile: false, hasTouch: false, dsf: 1 },
];

(async () => {
  const browser = await puppeteer.launch({
    executablePath: CHROME,
    headless: "new",
    args: ["--no-sandbox", "--disable-gpu"],
  });

  for (const s of SIZES) {
    const page = await browser.newPage();
    await page.setViewport({
      width: s.width,
      height: s.height,
      deviceScaleFactor: s.dsf,
      isMobile: s.isMobile,
      hasTouch: s.hasTouch,
    });
    await page.goto(URL, { waitUntil: "networkidle0", timeout: 30000 });

    // horizontal overflow check (nothing may stick out sideways)
    const overflow = await page.evaluate(() => ({
      scrollW: document.documentElement.scrollWidth,
      innerW: window.innerWidth,
      // navbar collapsed to hamburger below 992px (Bootstrap lg breakpoint)
      hamburgerVisible:
        !!document.querySelector(".navbar-toggler") &&
        getComputedStyle(document.querySelector(".navbar-toggler")).display !== "none",
      // card columns actually used by the step grid
      stepCols: getComputedStyle(document.querySelector(".card-row")).gridTemplateColumns
        .split(" ").length,
      credits:
        document.querySelector(".about-credits")?.textContent?.trim() ?? null,
      aboutLinkInNav:
        !!document.querySelector('.navbar a[href="/about"]'),
    }));

    await page.screenshot({
      path: path.join(OUT, `about_${s.name}.png`),
      fullPage: true,
    });

    const ok = overflow.scrollW <= overflow.innerW;
    console.log(
      `${s.name} ${s.width}px -> scrollW=${overflow.scrollW} innerW=${overflow.innerW} ` +
        `overflow=${ok ? "OK" : "FAIL"} hamburger=${overflow.hamburgerVisible} ` +
        `cols=${overflow.stepCols} navAbout=${overflow.aboutLinkInNav} ` +
        `credits=${JSON.stringify(overflow.credits)}`
    );
    await page.close();
  }

  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
