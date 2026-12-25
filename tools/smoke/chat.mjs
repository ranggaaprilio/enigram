// Asks one question in Chat of a running stack and checks that the answer cites code.
// Not in CI: it needs the stack, an LLM key and an indexed repository (README.md).
import { chromium } from 'playwright-core'

const {
  SMOKE_URL = 'http://localhost:3000',
  SMOKE_WORKSPACE = 'default',
  SMOKE_QUESTION = 'What does the tracking endpoint answer when a page view is sent for a website that does not exist?',
  SMOKE_USER,
  SMOKE_PASSWORD,
  SMOKE_CHANNEL = 'msedge',
} = process.env
const ANSWER_MS = 120_000
// path:start-end@sha, as the API writes it (apps/api/src/enigram/domain/code.py CITATION).
const CITATION = /[^\s`]+:\d+(?:-\d+)?@[0-9a-f]{7,40}/g

const browser = await chromium.launch({ channel: SMOKE_CHANNEL })
try {
  const page = await browser.newPage()
  await page.goto(`${SMOKE_URL}/w/${SMOKE_WORKSPACE}/chat`)

  const message = page.getByLabel('Message', { exact: true })
  const signIn = page.getByRole('link', { name: 'Sign in' })
  await message.or(signIn).first().waitFor()
  if (await signIn.isVisible()) {
    if (!SMOKE_USER || !SMOKE_PASSWORD) {
      throw new Error('the stack asks to sign in: set SMOKE_USER and SMOKE_PASSWORD')
    }
    await signIn.click()
    await page.locator('#username').fill(SMOKE_USER) // Keycloak's form
    await page.locator('#password').fill(SMOKE_PASSWORD)
    await page.locator('#kc-login').click()
    await message.waitFor()
  }

  const started = Date.now()
  await message.fill(SMOKE_QUESTION)
  await page.getByRole('button', { name: 'Send' }).click()

  const answer = page.getByLabel('Conversation').locator('.markdown')
  const alert = page.locator('main').getByRole('alert')
  await answer.or(alert).first().waitFor({ timeout: ANSWER_MS })
  if (!(await answer.count())) throw new Error(`no answer: ${await alert.first().innerText()}`)

  const cited = (await answer.innerText()).match(CITATION) ?? []
  if (!cited.length) throw new Error(`the answer cites no code: ${page.url()}`)

  // A citation opens the code it points at.
  const citation = answer.getByRole('button', { name: /:\d+(-\d+)?@/ }).first()
  const text = await citation.innerText()
  await citation.click()
  const line = page.locator('[data-cited] > span').first()
  await line.waitFor()
  const start = text.match(/:(\d+)/)[1]
  if ((await line.innerText()) !== start) throw new Error(`${text} opened another line`)
  const secs = ((Date.now() - started) / 1000).toFixed(1)
  console.log(`ok: ${cited.length} citation(s) in ${secs} s, ${page.url()}`)
} catch (e) {
  console.error(`failed: ${e.message}`)
  process.exitCode = 1
} finally {
  await browser.close()
}
