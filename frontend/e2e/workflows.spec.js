import { expect, test } from '@playwright/test'

const PASSWORD = process.env.PD_PASSWORD
test.skip(!PASSWORD, 'set PD_PASSWORD to the seeded demo password')

async function login(page, email) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Log out' })).toBeVisible()
}

test('assigned accountant sees only assigned clients, asks with citations and cache badge', async ({ page }) => {
  await login(page, 'priya@northwind.demo')
  const cards = page.locator('.card h3')
  await expect(cards).toContainText(['Cedar Fulfilment', 'Juniper Transit', 'OCR & Recovery Lab'])
  await expect(page.locator('.card h3', { hasText: 'Meridian' })).toHaveCount(0)

  await page.locator('.card', { hasText: 'Juniper Transit' }).getByRole('link', { name: 'Ask questions' }).click()
  await expect(page.getByTestId('active-context')).toContainText('Juniper Transit')
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  const q = 'Who supplied our steel stock, timber and safety shoes?'
  await page.getByLabel('Question').fill(q)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  const answer = page.getByTestId('answer').last()
  await expect(answer).toContainText('Northforge Steelworks')
  await expect(answer).toContainText('Cedarline Timber Company')
  await expect(answer).toContainText('Dockstep Industrial Footwear')

  // citation opens the original page with a highlight
  await answer.getByTestId('citation').first().click()
  await expect(page.getByRole('img', { name: /Page \d+/ })).toBeVisible()
  await expect(page.getByText('Cited passage')).toBeVisible()
  await page.getByRole('button', { name: 'Close' }).click()

  // repeat question -> cache HIT
  await page.getByLabel('Question').fill(q)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByTestId('cache-badge').last()).toHaveText('cache HIT')
})

test('inspection shows the timber reconciliation warning and handwriting', async ({ page }) => {
  await login(page, 'priya@northwind.demo')
  await page.locator('.card', { hasText: 'Juniper Transit' }).getByRole('link', { name: 'Documents' }).click()
  await page.getByRole('link', { name: '02_timber_handwritten_scan.pdf' }).click()
  await expect(page.getByTestId('invoice-warnings')).toContainText('difference 75.00')
  await page.getByRole('button', { name: /Warnings & review/ }).click()
  await expect(page.getByText(/Recheck freight - hold for review/).first()).toBeVisible()
})

test('unassigned accountant has no client and a direct link is denied', async ({ page, browser }) => {
  // find the Juniper URL as the owner, in a separate session
  const ownerCtx = await browser.newContext()
  const owner = await ownerCtx.newPage()
  await login(owner, 'owner@northwind.demo')
  await owner.locator('.card', { hasText: 'Juniper Transit' }).getByRole('link', { name: 'Documents' }).click()
  const juniperUrl = owner.url()
  await ownerCtx.close()

  await login(page, 'unassigned@northwind.demo')
  await expect(page.getByText('No client workspaces available')).toBeVisible()
  await page.goto(juniperUrl)
  await expect(page.getByText('You do not have access to this client workspace.').first()).toBeVisible()
  await expect(page.getByTestId('doc-row')).toHaveCount(0)
})

test('another firm cannot open a Juniper link', async ({ page, browser }) => {
  const ownerCtx = await browser.newContext()
  const owner = await ownerCtx.newPage()
  await login(owner, 'owner@northwind.demo')
  await owner.locator('.card', { hasText: 'Juniper Transit' }).getByRole('link', { name: 'Documents' }).click()
  const juniperUrl = owner.url()
  await ownerCtx.close()

  await login(page, 'owner@harbor.demo')
  await page.goto(juniperUrl)
  await expect(page.getByText('You do not have access to this client workspace.').first()).toBeVisible()
})
