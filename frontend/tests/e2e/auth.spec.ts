import { expect, test } from '@playwright/test'

test('public sign-up and login pages do not pretend unconfigured OAuth is available', async ({ page }) => {
  await page.route('**/api/auth/status', route => route.fulfill({json:{enabled:false,provider:'google'},headers:{'Access-Control-Allow-Origin':'http://127.0.0.1:'+(process.env.NEWSRANK_TEST_PORT||'5176'),'Access-Control-Allow-Credentials':'true'}}))
  await page.goto('/')
  await page.getByRole('link', {name:'Sign up',exact:true}).click()
  await expect(page).toHaveURL(/\/signup$/)
  await expect(page.getByRole('heading', {level:1})).toContainText('Make it')
  await expect(page.getByRole('button', {name:'Sign up with Google'})).toBeDisabled()
  await expect(page.getByRole('status')).toContainText('not configured')
  await page.getByRole('link', {name:'Log in',exact:true}).click()
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('button', {name:'Continue with Google'})).toBeDisabled()
  await expect(page.getByRole('link', {name:'Continue as a guest'})).toHaveAttribute('href','/reader')
})
