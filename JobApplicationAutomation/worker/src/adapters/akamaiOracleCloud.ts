import type { Page } from 'playwright-core'
import { config } from '../config'
import { fillKnownFields, keepSessionAlive, listEmptyFields, uploadResume } from '../formFill'
import { log } from '../log'
import type { ApplicantProfile } from '../types'
import type { Adapter, ApplyOutcome } from './types'

/*
 * Akamai's careers site (job type AKAMAI_ORACLECLOUD), hosted on Oracle Recruiting
 * Cloud's "Candidate Experience":
 *   https://<tenant>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/<site>/job/<id>
 *
 * The flow was checked on another site built on the same Oracle platform, up to the
 * email screen: an "APPLY NOW" button, an email field, a terms checkbox, a NEXT button,
 * hidden CAPTCHA widgets and a honeypot field. The screens after the emailed code have
 * not been seen yet, so filling past sign-in is label-driven and stops for you whenever
 * it is unsure.
 *
 * Flow (see apply below):
 *   1. Check the URL      2. Open the posting      3. Click Apply
 *   4. Sign in (you agree to the terms and enter the code)
 *   5. Fill each step and click Next, stopping before Submit
 */

// ─── Everything specific to the site's pages ───────────────────────────────────

const URLS = {
  applicationForm: /\/job\/[^/]+\/apply(\/|$|\?)/i,
  emailScreen: /\/apply\/email/i,
  codeScreen: /\/apply\/(pin|code|verif)/i,
  confirmation: /\/(confirmation|thank)/i,
}

const SELECTORS = {
  // Matched by name: the label "Email Address" also matches a second element on the page.
  emailInput: 'input[name="primary-email"]',
  codeInput: 'input[autocomplete="one-time-code"]',
}

const BUTTONS = {
  declineCookies: /^decline$/i,
  apply: /^apply( now)?$/i,
  next: /^(next|continue|save and continue)$/i,
  submit: /^submit( application)?$/i,
}

const SUBMITTED_TEXT =
  /thank you for (your application|applying)|application (has been |was )?(successfully )?submitted|you('ve| have) (successfully )?applied/i

const MAX_FORM_STEPS = 15
const SIGN_IN_POLL_MS = 2_000

// ─── The flow ──────────────────────────────────────────────────────────────────

export const akamaiOracleCloudAdapter: Adapter = {
  name: 'Akamai (Oracle Recruiting Cloud)',

  async apply({ page, entry, profile }) {
    // 1. Check the URL before opening anything.
    if (!isCandidateExperienceUrl(entry.url)) {
      return failed('URL is not an Akamai Candidate Experience job page on oraclecloud.com')
    }

    // 2. Open the job posting.
    await openPosting(page, entry.url)

    // 3. Click Apply to open the application.
    const applyError = await clickApply(page)
    if (applyError) return failed(applyError)

    // 4. Sign in, unless a saved session from an earlier run skips it.
    if (await onSignInScreens(page)) {
      const signedIn = await signIn(page, profile.email)
      if (!signedIn) return failed('Sign-in was not completed in time')
      log.info('Signed in')
    }

    // Never treat the job description or any other page as the application form.
    if (!URLS.applicationForm.test(page.url())) {
      return failed(`Expected the application form but ended up at ${page.url()}`)
    }

    // 5. Fill the form step by step, stopping before Submit.
    return fillApplication(page, profile)
  },

  async isSubmitted(page) {
    if (URLS.confirmation.test(page.url())) return true
    const text = await page.locator('body').innerText().catch(() => '')
    return SUBMITTED_TEXT.test(text)
  },
}

// ─── Step 1: check the URL ─────────────────────────────────────────────────────

function isCandidateExperienceUrl(url: string): boolean {
  try {
    const { hostname, pathname } = new URL(url)
    return hostname.endsWith('.oraclecloud.com') && /\/CandidateExperience\//i.test(pathname)
  } catch {
    return false
  }
}

// ─── Step 2: open the posting ──────────────────────────────────────────────────

async function openPosting(page: Page, url: string) {
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60_000 })
  await settle(page)
  // Decline optional cookies; only strictly necessary ones remain.
  const decline = page.getByRole('button', { name: BUTTONS.declineCookies })
  if (await decline.isVisible().catch(() => false)) await decline.click().catch(() => {})
}

// ─── Step 3: click Apply ───────────────────────────────────────────────────────

/** Returns a failure reason, or null once the application is open. */
async function clickApply(page: Page): Promise<string | null> {
  if (URLS.applicationForm.test(page.url())) return null // the link went straight to the form

  const apply = page
    .getByRole('button', { name: BUTTONS.apply })
    .or(page.getByRole('link', { name: BUTTONS.apply }))
    .first()
  if (!(await apply.isVisible().catch(() => false))) return 'No Apply button; the posting may be closed'

  await apply.click()
  // The site navigates client-side, so wait for the address to change rather than for a page load.
  const opened = await page.waitForURL(URLS.applicationForm, { timeout: 30_000 }).then(() => true, () => false)
  if (!opened) return 'Clicking Apply did not open the application'

  await settle(page)
  return null
}

// ─── Step 4: sign in ───────────────────────────────────────────────────────────

async function onSignInScreens(page: Page): Promise<boolean> {
  const url = page.url()
  if (URLS.emailScreen.test(url) || URLS.codeScreen.test(url)) return true
  if (await isVisible(page, SELECTORS.emailInput)) return true
  return isVisible(page, SELECTORS.codeInput)
}

/**
 * Fills your email, then waits while you tick the terms, click NEXT and enter the
 * emailed code. Returns true once the page has moved past the sign-in screens.
 */
async function signIn(page: Page, email: string): Promise<boolean> {
  const emailInput = page.locator(SELECTORS.emailInput).first()
  if (await emailInput.isVisible().catch(() => false)) {
    if ((await emailInput.inputValue()) === '') await emailInput.fill(email)
    log.info(`Entered ${email}`)
  } else {
    log.warn('Email field not found; enter your email in the browser yourself')
  }

  log.action(
    `In the Chrome window: tick "I agree with the terms and conditions", click NEXT, ` +
      `and enter the code sent to ${email}. Solve a CAPTCHA if one appears. ` +
      `Waiting up to ${config.signInTimeoutMs / 60_000} minutes.`,
  )

  const deadline = Date.now() + config.signInTimeoutMs
  while (Date.now() < deadline) {
    if (page.isClosed()) return false
    await keepSessionAlive(page)
    if (!(await onSignInScreens(page))) {
      // Check again once the page settles, so a screen change mid-load isn't mistaken for success.
      await settle(page)
      if (!(await onSignInScreens(page))) return true
    }
    await page.waitForTimeout(SIGN_IN_POLL_MS)
  }
  return false
}

// ─── Step 5: fill the form ─────────────────────────────────────────────────────

/**
 * On each step: fill known fields, upload the resume once, log what is still empty,
 * then click Next. Stops at the Submit button, or as soon as a step can't move on.
 */
async function fillApplication(page: Page, profile: ApplicantProfile): Promise<ApplyOutcome> {
  let resumeUploaded = false

  for (let step = 1; step <= MAX_FORM_STEPS; step++) {
    await keepSessionAlive(page)

    const filled = await fillKnownFields(page, profile.fields)
    if (filled.length) log.info(`Step ${step}: filled ${filled.join(', ')}`)

    if (profile.resumePath && !resumeUploaded) {
      resumeUploaded = await uploadResume(page, profile.resumePath)
      if (resumeUploaded) {
        log.info(`Step ${step}: uploaded resume`)
        await settle(page) // the site may read the resume and pre-fill fields
        await fillKnownFields(page, profile.fields)
      }
    }

    const empty = await listEmptyFields(page)
    if (empty.length) log.warn(`Step ${step}: still empty: ${empty.join(', ')}`)

    const submit = page.getByRole('button', { name: BUTTONS.submit }).first()
    if (await submit.isVisible().catch(() => false)) {
      return ready('Reached the final Submit button')
    }

    const next = page.getByRole('button', { name: BUTTONS.next }).first()
    if (!(await next.isVisible().catch(() => false)) || !(await next.isEnabled().catch(() => false))) {
      return ready('No Next or Submit button found; finish the remaining steps by hand')
    }

    const before = await stepSignature(page)
    await next.click()
    await settle(page)
    if ((await stepSignature(page)) === before) {
      return ready(`Step ${step} did not advance; some fields need your input`)
    }
  }
  return ready(`Stopped after ${MAX_FORM_STEPS} steps`)
}

/** A cheap fingerprint of the current step, to tell whether Next actually moved on. */
async function stepSignature(page: Page): Promise<string> {
  const headings = await page.locator('h1, h2, h3').allInnerTexts().catch(() => [])
  const inputs = await page.locator('input:visible, textarea:visible, select:visible').count().catch(() => 0)
  return `${page.url()}|${headings.join('|').slice(0, 300)}|${inputs}`
}

// ─── Helpers ───────────────────────────────────────────────────────────────────

function failed(reason: string): ApplyOutcome {
  return { kind: 'failed', reason }
}

function ready(note: string): ApplyOutcome {
  return { kind: 'ready', note }
}

async function isVisible(page: Page, selector: string) {
  return page.locator(selector).first().isVisible().catch(() => false)
}

/** Waits for the single-page app to finish loading after a navigation or click. */
async function settle(page: Page) {
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})
  await page.waitForTimeout(1_000)
}
