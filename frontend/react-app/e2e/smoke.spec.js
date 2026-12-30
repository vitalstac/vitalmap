import { test, expect } from '@playwright/test';

test('VitalMap lädt fehlerfrei, rendert Chat & Karte und liefert eine Agent-Antwort', async ({ page }) => {
  const consoleErrors = [];
  const failedRequests = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });

  page.on('response', (res) => {
    if (res.status() >= 400) {
      failedRequests.push(`${res.status()} ${res.url()}`);
    }
  });

  // 1. Anwendung laden
  await page.goto('/');
  await expect(page).toHaveTitle(/VitalMap/i);

  // 2. Chat- und Kartenansicht prüfen
  const chatInput = page.getByPlaceholder(/Frage stellen/i);
  await expect(chatInput).toBeVisible();

  const mapCanvas = page.locator('canvas').first();
  await expect(mapCanvas).toBeVisible();

  // 3. Beispielabfrage über den Chat absenden
  await chatInput.fill('Hausärzte in Münster?');
  await page.getByRole('button', { name: /Senden/i }).click();

  // Warten auf eine sichtbare Antwort vom Agenten
  const agentReply = page.getByText(/KI-generiert/i).first();
  await expect(agentReply).toBeVisible({ timeout: 30_000 });

  // 4. Keine Konsolen- oder Netzwerkfehler
  expect(consoleErrors, `Konsolenfehler: ${consoleErrors.join('\n')}`).toEqual([]);
  expect(failedRequests, `Fehlgeschlagene Requests: ${failedRequests.join('\n')}`).toEqual([]);
});