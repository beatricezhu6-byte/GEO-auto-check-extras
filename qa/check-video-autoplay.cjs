const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  page.on('response', (response) => {
    if (/geo-product-demo-v4\.(mp4|webm)/.test(response.url())) {
      console.log('media-response', response.status(), response.url(), response.headers()['content-type']);
    }
  });
  page.on('requestfailed', (request) => {
    if (/geo-product-demo-v4\.(mp4|webm)/.test(request.url())) {
      console.log('media-failed', request.url(), request.failure());
    }
  });

  await page.goto('https://geo.example.com/?v=autoplay-fix-1', {
    waitUntil: 'domcontentloaded',
    timeout: 30000,
  });
  await page.waitForTimeout(700);

  const before = await page.locator('video.geo-hero-demo').evaluate((video) => ({
    currentTime: video.currentTime,
    paused: video.paused,
    readyState: video.readyState,
  }));
  await page.waitForTimeout(1800);
  const after = await page.locator('video.geo-hero-demo').evaluate((video) => ({
    currentTime: video.currentTime,
    paused: video.paused,
    readyState: video.readyState,
    networkState: video.networkState,
    currentSrc: video.currentSrc,
    error: video.error && { code: video.error.code, message: video.error.message },
    mp4: video.canPlayType('video/mp4'),
    webm: video.canPlayType('video/webm'),
    fallback: video.closest('.product-preview')?.classList.contains('is-video-stalled'),
  }));

  console.log(JSON.stringify({ before, after }, null, 2));
  if (after.paused || after.currentTime <= before.currentTime + 0.1) process.exitCode = 1;
  await browser.close();
})();
