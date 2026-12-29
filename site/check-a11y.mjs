import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { preview } from 'astro';

function parseRgb(str) {
  const m = String(str).match(/\d+/g);
  assert.ok(m && m.length >= 3, 'invalid rgb color: ' + str);
  return m.slice(0, 3).map(Number);
}

function relLuminance([r, g, b]) {
  const lin = [r, g, b].map((v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}

function contrastRatio(rgbA, rgbB) {
  const l1 = relLuminance(rgbA);
  const l2 = relLuminance(rgbB);
  const [hi, lo] = l1 >= l2 ? [l1, l2] : [l2, l1];
  return (hi + 0.05) / (lo + 0.05);
}

const HANDBOOK_PATHS = [
  'handbook/',
  'handbook/conventions/',
  'handbook/getting-started/',
  'handbook/known-defects/',
  'handbook/verify-and-certificate/',
];

const server = await preview({ server: { host: '127.0.0.1', port: 0 } });
let browser;
try {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ['--disable-gpu'],
  });
  const base = 'http://127.0.0.1:' + server.port + '/record-index/';

  // --- Mobile 320x700 light-mode pass ---
  const page = await browser.newPage({ viewport: { width: 320, height: 700 }, colorScheme: 'light' });
  for (const path of ['', ...HANDBOOK_PATHS]) {
    assert.equal((await page.goto(base + path)).status(), 200);
    assert.equal(await page.locator('h1').count(), 1);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320, path);
    if (path) {
      const ratio = await page.evaluate(() => {
        const root = document.documentElement;
        const probe = document.createElement('a');
        root.append(probe);
        const luminance = (name) => {
          probe.style.color = 'var(--sl-color-' + name + ')';
          const [r, g, b] = getComputedStyle(probe).color.match(/\d+/g).map((v) => {
            const c = v / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        return (luminance('bg') + 0.05) / (luminance('text-accent') + 0.05);
      });
      assert.ok(ratio >= 4.5, path + ' contrast ' + ratio);

      // WCAG 2.2 SC 2.1.1: every Markdown table must sit inside a focusable .st-table-wrap
      const tableCheck = await page.evaluate(() => {
        const tables = [...document.querySelectorAll('.sl-markdown-content table')];
        return tables.map((tbl) => {
          const parent = tbl.parentElement;
          const pStyle = parent ? getComputedStyle(parent) : null;
          const tStyle = getComputedStyle(tbl);
          const thScopes = [...tbl.querySelectorAll('thead th')].map((th) => th.getAttribute('scope'));
          return {
            wrapped: Boolean(parent && parent.classList.contains('st-table-wrap')),
            tabindex: parent?.getAttribute('tabindex'),
            role: parent?.getAttribute('role'),
            ariaLabel: parent?.getAttribute('aria-label'),
            parentOverflowX: pStyle?.overflowX,
            tableOverflowX: tStyle.overflowX,
            tableDisplay: tStyle.display,
            thScopes,
          };
        });
      });
      for (const t of tableCheck) {
        assert.equal(t.wrapped, true, path + ' unwrapped table');
        assert.equal(t.tabindex, '0', path + ' table wrapper missing tabindex=0');
        assert.ok(t.role === 'group' || t.role === 'region', path + ' table wrapper missing role');
        assert.ok(t.ariaLabel && t.ariaLabel.length > 0, path + ' table wrapper missing aria-label');
        assert.equal(t.parentOverflowX, 'auto', path + ' wrapper overflow-x != auto');
        assert.equal(t.tableOverflowX, 'visible', path + ' inner table overflow-x != visible');
        assert.equal(t.tableDisplay, 'table', path + ' inner table display != table');
        for (const sc of t.thScopes) {
          assert.equal(sc, 'col', path + ' thead th missing scope=col');
        }
      }

      // Mobile search button keeps accessible name "Search"
      const mobileSearchLabel = await page.locator('site-search button[data-open-modal]').getAttribute('aria-label');
      assert.equal(mobileSearchLabel, 'Search', path + ' mobile search aria-label');
      console.log(path, '320px ok', ratio.toFixed(2), 'tables=' + tableCheck.length);
      continue;
    }
    for (const selector of ['[data-copy-card] pre', 'div:has(> table)']) {
      const regions = page.locator(selector);
      assert.ok(await regions.count());
      for (const region of await regions.all()) {
        assert.equal(await region.getAttribute('tabindex'), '0');
        assert.ok(await region.getAttribute('aria-label'));
        assert.equal(await region.evaluate((el) => getComputedStyle(el).overflowX), 'auto');
      }
    }
    await page.keyboard.press('Tab');
    const footer = page.locator('footer a').first();
    await footer.focus({ timeout: 3000 });
    assert.equal(await footer.evaluate((el) => getComputedStyle(el).outlineColor), 'rgb(221, 214, 254)');
    assert.equal(await page.locator('#links a').first().evaluate((el) => getComputedStyle(el).borderColor), 'rgb(113, 113, 122)');
  }
  await page.close();

  // --- Desktop 1280x800 light-mode pass (WCAG 2.5.3 Label in Name + SC 1.4.11 Search Borders) ---
  const desktop = await browser.newPage({ viewport: { width: 1280, height: 800 }, colorScheme: 'light' });
  for (const path of HANDBOOK_PATHS) {
    assert.equal((await desktop.goto(base + path)).status(), 200);
    const searchInfo = await desktop.evaluate(() => {
      const btn = document.querySelector('site-search button[data-open-modal]');
      if (!btn) return null;
      const cs = getComputedStyle(btn);
      const header = document.querySelector('header');
      const headerBg = header ? getComputedStyle(header).backgroundColor : 'rgb(255, 255, 255)';
      const kbdCount = btn.querySelectorAll('kbd').length;
      return {
        ariaLabel: (btn.getAttribute('aria-label') || '').trim(),
        visibleText: (btn.innerText || '').replace(/\s+/g, ' ').trim(),
        borderColor: cs.borderTopColor,
        bgColor: cs.backgroundColor,
        headerBg,
        kbdCount,
      };
    });
    assert.ok(searchInfo, path + ' missing search button');
    assert.equal(searchInfo.kbdCount, 0, path + ' search button still renders <kbd> inside button');
    assert.ok(
      searchInfo.ariaLabel.toLowerCase().includes(searchInfo.visibleText.toLowerCase()),
      `${path} label-in-name mismatch: aria-label="${searchInfo.ariaLabel}" vs visible="${searchInfo.visibleText}"`,
    );
    assert.equal(searchInfo.borderColor, 'rgb(113, 113, 122)', path + ' light search button border color');
    const borderRgb = parseRgb(searchInfo.borderColor);
    const btnBgRgb = parseRgb(searchInfo.bgColor);
    const hdrBgRgb = parseRgb(searchInfo.headerBg);
    const vsBtn = contrastRatio(borderRgb, btnBgRgb);
    const vsHdr = contrastRatio(borderRgb, hdrBgRgb);
    assert.ok(vsBtn >= 3.0, `${path} search border vs button bg ${vsBtn.toFixed(2)} < 3.0`);
    assert.ok(vsHdr >= 3.0, `${path} search border vs header bg ${vsHdr.toFixed(2)} < 3.0`);

    if (path === 'handbook/') {
      // Open search modal and verify unfocused input border contrast >= 3.0:1
      await desktop.locator('site-search button[data-open-modal]').click();
      const input = desktop.locator('#starlight__search .pagefind-ui__search-input');
      await input.waitFor({ state: 'visible', timeout: 5000 });
      await desktop.evaluate(() => {
        const el = document.querySelector('#starlight__search .pagefind-ui__search-input');
        if (el instanceof HTMLElement) el.blur();
      });
      const inputInfo = await desktop.evaluate(() => {
        const el = document.querySelector('#starlight__search .pagefind-ui__search-input');
        const dlg = document.querySelector('site-search dialog');
        const cs = getComputedStyle(el);
        const dcs = getComputedStyle(dlg);
        return {
          borderColor: cs.borderTopColor,
          bgColor: cs.backgroundColor,
          dlgBgColor: dcs.backgroundColor,
        };
      });
      assert.equal(inputInfo.borderColor, 'rgb(113, 113, 122)', 'unfocused search input border color');
      const inBorder = parseRgb(inputInfo.borderColor);
      const inBg = parseRgb(inputInfo.bgColor);
      const dlgBg = parseRgb(inputInfo.dlgBgColor);
      const vsInBg = contrastRatio(inBorder, inBg);
      const vsDlgBg = contrastRatio(inBorder, dlgBg);
      assert.ok(vsInBg >= 3.0, `search input border vs input bg ${vsInBg.toFixed(2)} < 3.0`);
      assert.ok(vsDlgBg >= 3.0, `search input border vs dialog bg ${vsDlgBg.toFixed(2)} < 3.0`);
      console.log(
        path,
        '1280px search ok',
        `btn=${vsBtn.toFixed(2)}:1/${vsHdr.toFixed(2)}:1`,
        `input=${vsInBg.toFixed(2)}:1/${vsDlgBg.toFixed(2)}:1`,
      );
      await desktop.keyboard.press('Escape');
    } else {
      console.log(path, '1280px search ok', `btn=${vsBtn.toFixed(2)}:1/${vsHdr.toFixed(2)}:1`);
    }
  }
  await desktop.close();
} finally {
  await browser?.close();
  await server.stop();
}
