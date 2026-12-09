// Standalone fallback when the collaborative preview cannot capture its page.
// Reuse an installed Chrome; no user profile, account, or native app is modified.
import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';

const target = process.env.TRAIN_PREVIEW_URL || 'http://127.0.0.1:3880';
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const errors = [];
const report = [];
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${target}/carriage.html`);
  await page.waitForFunction(() => window.trainViewer?.ready, { timeout: 45000 });
  await page.waitForFunction(() => Number(getComputedStyle(document.querySelector('#loading')).opacity) === 0);
  const initial = await page.evaluate(() => window.trainViewer.snapshot());
  assert.equal(initial.seats, 16);
  assert.equal(initial.shellContainsSeats, false);
  assert.equal(initial.seatGeometryShared, true);
  await page.screenshot({ path: '.work/viewer-interior.png' });
  report.push('Initial interior renders with sixteen separate linked seats.');

  for (const preset of ['Aisle', 'Reverse_Bay', 'Seat_Detail', 'Window_Bay']) {
    await page.locator('[data-camera="' + preset + '"]').click();
    await page.waitForFunction((name) => window.trainViewer.snapshot().camera === name, preset);
  }
  await page.locator('[data-mode="seat"]').click();
  await page.waitForFunction(() => window.trainViewer.snapshot().mode === 'seat');
  assert.equal(await page.evaluate(() => window.trainViewer.train.visible), false);
  await page.screenshot({ path: '.work/viewer-seat.png' });
  await page.locator('[data-mode="cutaway"]').click();
  await page.waitForFunction(() => window.trainViewer.snapshot().mode === 'cutaway');
  const cutaway = await page.evaluate(() => ['Roof_Clerestory', 'Wall_Right', 'Compartment_Partitions'].map((n) => window.trainViewer.train.getObjectByName(n).visible));
  assert.deepEqual(cutaway, [false, false, false]);
  await page.screenshot({ path: '.work/viewer-cutaway.png' });
  report.push('Four camera presets, isolated seat, and cutaway modes work.');

  await page.locator('[data-mode="interior"]').click();
  for (const [id, name, group] of [
    ['seats-visible', 'Seat modules', 'Seats_Modular'],
    ['roof-visible', 'Ceiling & clerestory', 'Roof_Clerestory'],
    ['wall-visible', 'Near wall', 'Wall_Right'],
    ['partitions-visible', 'Compartment dividers', 'Compartment_Partitions'],
  ]) {
    await page.getByText(name, { exact: true }).click();
    assert.equal(await page.evaluate((n) => window.trainViewer.train.getObjectByName(n).visible, group), false);
    await page.getByText(name, { exact: true }).click();
    assert.equal(await page.locator('#' + id).isChecked(), true);
  }
  await page.getByText('Wireframe', { exact: true }).click();
  assert.equal(await page.locator('#wireframe').isChecked(), true);
  await page.getByText('Wireframe', { exact: true }).click();
  await page.locator('#exposure').focus();
  await page.keyboard.press('ArrowRight');
  assert.ok(Number(await page.locator('#exposure').inputValue()) > 1);
  await page.keyboard.press('ArrowLeft');
  report.push('Seat/shell visibility controls, wireframe and daylight complete a full toggle cycle.');

  await page.getByRole('button', { name: 'Preview Olive velvet texture', exact: true }).click();
  assert.equal(await page.locator('#material-dialog').evaluate((el) => el.open), true);
  assert.ok(await page.locator('#material-preview').evaluate((el) => el.complete && el.naturalWidth > 0));
  await page.getByRole('button', { name: 'Close material preview' }).click();
  await page.locator('#render-gallery').click();
  await page.waitForFunction(() => [...document.querySelectorAll('.render-grid img')].every((el) => el.complete && el.naturalWidth > 0));
  await page.getByRole('button', { name: 'Close rendered views' }).click();
  report.push('Generated texture previews and the actual model-render gallery load.');

  for (const mode of ['seat', 'cutaway', 'interior', 'cutaway', 'seat', 'interior']) {
    await page.locator('[data-mode="' + mode + '"]').click();
  }
  assert.equal(await page.locator('#seats-visible').isChecked(), true);
  const before = await page.evaluate(() => window.trainViewer.camera.position.toArray());
  const rect = await page.locator('#canvas').boundingBox();
  await page.mouse.move(rect.x + rect.width * 0.65, rect.y + rect.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(rect.x + rect.width * 0.72, rect.y + rect.height * 0.56, { steps: 10 });
  await page.mouse.up();
  const after = await page.evaluate(() => window.trainViewer.camera.position.toArray());
  assert.notDeepEqual(after, before);
  await page.locator('#reset-camera').click();
  report.push('Rapid mode switches and a real pointer orbit leave the assembly usable.');

  for (const file of ['train-interior.blend', 'train-interior.glb', 'carriage-shell.glb', 'seat-module.glb', 'seat-module.obj', 'seat-module.mtl', 'modular-seat-obj.zip']) {
    const response = await page.request.head(target + '/models/' + file);
    assert.equal(response.status(), 200, file);
    assert.ok(!response.headers()['content-type']?.includes('text/html'), file + ' served the app fallback');
  }
  report.push('Every model download resolves to an asset, including the packaged OBJ textures.');

  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.locator('[data-mode="seat"]').click();
  await page.screenshot({ path: '.work/viewer-mobile.png', fullPage: true });
  report.push('Mobile view has no horizontal overflow; the model modes remain accessible.');
  assert.deepEqual(errors, []);
  await fs.writeFile('.work/browser-verification.json', JSON.stringify({ errors, initial, checks: report }, null, 2) + '\n');
  console.log(JSON.stringify({ passed: report.length, errors, checks: report }, null, 2));
} finally {
  await browser.close();
}
