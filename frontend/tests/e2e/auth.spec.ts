import { expect, test } from '@playwright/test'

test('public sign-up and login pages do not pretend unconfigured OAuth is available', async ({ page }) => {
  await page.route('**/api/auth/status', route => route.fulfill({json:{enabled:false,provider:'google',password_enabled:false},headers:{'Access-Control-Allow-Origin':'http://127.0.0.1:'+(process.env.NEWSRANK_TEST_PORT||'5176'),'Access-Control-Allow-Credentials':'true'}}))
  await page.goto('/')
  await page.getByRole('link', {name:'Sign up',exact:true}).click()
  await expect(page).toHaveURL(/\/signup$/)
  await expect(page.getByRole('heading', {level:1})).toContainText('Make it')
  for (const name of ['Full name', 'Email address', 'Password', 'Confirm password']) {
    await expect(page.getByLabel(name, {exact:true})).toBeVisible()
  }
  await expect(page.getByRole('button', {name:'Create account', exact:true})).toBeDisabled()
  await expect(page.getByRole('button', {name:'Continue with Google'})).toBeDisabled()
  await expect(page.getByRole('status')).toContainText('not configured')
  await page.getByRole('link', {name:'Log in',exact:true}).click()
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByLabel('Email address', {exact:true})).toBeVisible()
  await expect(page.getByLabel('Password', {exact:true})).toBeVisible()
  await expect(page.getByLabel('Full name', {exact:true})).toHaveCount(0)
  if (process.env.VITE_PUBLIC_DEMO_MODE === 'true') {
    await expect(page.getByRole('button', {name:'Log in',exact:true})).toBeDisabled()
  } else {
    await expect(page.getByRole('button', {name:'Log in',exact:true})).toBeEnabled()
    await expect(page.getByText('Local development preview:', {exact:false})).toBeVisible()
  }
  await expect(page.getByRole('button', {name:'Continue with Google'})).toBeDisabled()
  await expect(page.getByRole('link', {name:'Continue as a guest'})).toHaveAttribute('href','/reader')
})


test('password forms work independently of Google and validate confirmation', async ({ page }) => {
  test.skip(process.env.VITE_PUBLIC_DEMO_MODE !== 'true', 'Run public-reader frontend mode')
  const headers = {'Access-Control-Allow-Origin':'http://127.0.0.1:'+(process.env.NEWSRANK_TEST_PORT||'5176'),'Access-Control-Allow-Credentials':'true','Access-Control-Allow-Methods':'GET, POST, OPTIONS','Access-Control-Allow-Headers':'Content-Type'}
  await page.route('**/api/auth/**', async route => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({status:204,headers})
    if (route.request().url().endsWith('/status')) return route.fulfill({json:{enabled:false,provider:'google',password_enabled:true},headers})
    if (route.request().url().endsWith('/register')) {
      const body = route.request().postDataJSON()
      expect(body.name).toBe('Synthetic Reader')
      expect(body.email).toBe('reader@example.org')
      expect(body.password).toBe(body.confirm_password)
      return route.fulfill({json:{ok:true},headers})
    }
    return route.fulfill({status:401,json:{detail:'Incorrect email or password'},headers})
  })
  await page.setViewportSize({width:390,height:844})
  await page.goto('/signup')
  await page.getByLabel('Full name',{exact:true}).fill('Synthetic Reader')
  await page.getByLabel('Email address',{exact:true}).fill('reader@example.org')
  await page.getByLabel('Password',{exact:true}).fill('synthetic passphrase 123')
  await page.getByLabel('Confirm password',{exact:true}).fill('wrong confirmation')
  const create = page.getByRole('button',{name:'Create account',exact:true})
  await expect(create).toBeEnabled()
  await expect(page.getByRole('button',{name:'Continue with Google'})).toBeDisabled()
  await page.getByRole('button',{name:'Show password',exact:true}).click()
  await expect(page.getByLabel('Password',{exact:true})).toHaveAttribute('type','text')
  await page.getByRole('button',{name:'Hide password',exact:true}).click()
  await create.click()
  await expect(page.getByRole('alert')).toHaveText('Passwords do not match.')
  await page.getByLabel('Confirm password',{exact:true}).fill('synthetic passphrase 123')
  await create.click()
  await expect(page).toHaveURL(/\/reader$/)
  await page.goto('/login')
  await page.getByLabel('Email address',{exact:true}).fill('reader@example.org')
  await page.getByLabel('Password',{exact:true}).fill('wrong passphrase')
  await page.getByRole('button',{name:'Log in',exact:true}).click()
  await expect(page.getByRole('alert')).toHaveText('Incorrect email or password.')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
})


test('empty login enters only the local demo Reader without an authentication request', async ({ page }) => {
  test.skip(process.env.VITE_PUBLIC_DEMO_MODE === 'true', 'Local development preview only')
  let loginPosts = 0
  await page.route('**/api/auth/**', route => {
    if (route.request().url().endsWith('/login')) loginPosts++
    return route.fulfill({json:{enabled:false,provider:'google',password_enabled:false},headers:{
      'Access-Control-Allow-Origin':'http://127.0.0.1:'+(process.env.NEWSRANK_TEST_PORT||'5176'),
      'Access-Control-Allow-Credentials':'true',
    }})
  })
  await page.goto('/')
  await page.getByRole('link', {name:'Log in',exact:true}).click()
  await expect(page).toHaveURL(/\/login$/)
  await page.getByLabel('Email address',{exact:true}).fill('reader@example.org')
  await page.getByRole('button',{name:'Log in',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('Leave both fields empty')
  await page.getByLabel('Email address',{exact:true}).fill('')
  await page.getByRole('button',{name:'Log in',exact:true}).click()
  await expect(page).toHaveURL(/\/reader$/)
  await expect(page.getByRole('navigation',{name:'Reader navigation'})).toBeVisible()
  expect(loginPosts).toBe(0)
})
