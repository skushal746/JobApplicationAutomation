import type { Page } from 'playwright-core'
import { fillKnownFields, listEmptyFields } from '../formFill'
import { log } from '../log'
import type { Adapter } from './types'

/*
 * Okta's own careers site (job type OKTA), no third-party hiring platform:
 *   https://www.okta.com/company/careers/<team>/<role-slug>-<id>/
 *
 * The application is a single form on the right of the posting, with no sign-in.
 * Seen on the live site (read-only): First Name, Last Name, Email, Phone; Resume and
 * Cover Letter, each with "Upload PDF" / "Paste"; LinkedIn Profile, Website; Yes/No
 * dropdowns about work authorization, visa sponsorship, relationships at Okta, outside
 * business activities and past Okta employment; two consent checkboxes; a reCAPTCHA
 * checkbox; and "Submit Application".
 *
 * Flow (see apply below):
 *   1. Check the URL      2. Open the posting      3. Fill the form
 *   4. Upload the resume  5. Stop: you tick the consents, solve the reCAPTCHA and submit
 */

// ─── Everything specific to the site's pages ───────────────────────────────────

const SELECTORS = {
  form: 'form#okta-careers-job-form',
  email: 'form#okta-careers-job-form input[name="email"]',
  resumePdfOption: 'form#okta-careers-job-form #edit-resume-format-upload-pdf',
  resumeFile: 'form#okta-careers-job-form input[name="files[resume]"]',
  // Set by the site once the resume upload has finished on its server.
  resumeUploadedId: 'form#okta-careers-job-form input[name="resume[fids]"]',
  cookieReject: '#onetrust-reject-all-handler',
  cookieClose: '#onetrust-close-btn-handler',
}

const SUBMITTED_TEXT =
  /thank you for (applying|your application|your interest)|application (has been |was )?(successfully )?(received|submitted)/i

const RESUME_UPLOAD_TIMEOUT_MS = 60_000

// ─── The flow ──────────────────────────────────────────────────────────────────

export const oktaAdapter: Adapter = {
  name: 'Okta careers site',

  async apply({ page, entry, profile }) {
    // 1. Check the URL before opening anything.
    if (!isOktaCareersUrl(entry.url)) {
      return { kind: 'failed', reason: 'URL is not an Okta careers job page (www.okta.com/company/careers/...)' }
    }

    // 2. Open the posting.
    await openPosting(page, entry.url)
    const form = page.locator(SELECTORS.form)
    if (!(await form.isVisible().catch(() => false))) {
      return { kind: 'failed', reason: 'No application form on the page; the posting may be closed' }
    }
    await form.scrollIntoViewIfNeeded().catch(() => {})

    // 3. Fill the form: email from the profile, everything else by label from profile.json.
    await fillEmail(page, profile.email)
    const filled = await fillKnownFields(page, profile.fields)
    if (filled.length) log.info(`Filled ${filled.join(', ')}`)

    // 4. Upload the resume.
    if (profile.resumePath) {
      const uploadError = await uploadResume(page, profile.resumePath)
      if (uploadError) log.warn(uploadError)
    }

    const empty = await listEmptyFields(page)
    if (empty.length) log.warn(`Still empty: ${empty.join(', ')}`)

    // 5. Stop here. The consents, the reCAPTCHA and Submit Application are yours.
    log.action(
      'In the Chrome window: answer anything left empty, tick the consent boxes you agree to, ' +
        'complete the reCAPTCHA, and click "Submit Application".',
    )
    return { kind: 'ready', note: 'Form filled; consents, reCAPTCHA and Submit are left for you' }
  },

  async isSubmitted(page) {
    if (/\/(thank|confirmation|success)/i.test(page.url())) return true
    const text = await page.locator('body').innerText().catch(() => '')
    return SUBMITTED_TEXT.test(text)
  },
}

// ─── Step 1: check the URL ─────────────────────────────────────────────────────

function isOktaCareersUrl(url: string): boolean {
  try {
    const { hostname, pathname } = new URL(url)
    return (hostname === 'www.okta.com' || hostname === 'okta.com') && /^\/company\/careers\/.+/i.test(pathname)
  } catch {
    return false
  }
}

// ─── Step 2: open the posting ──────────────────────────────────────────────────

async function openPosting(page: Page, url: string) {
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60_000 })
  await settle(page)
  // Reject optional cookies if offered, otherwise just close the banner.
  for (const selector of [SELECTORS.cookieReject, SELECTORS.cookieClose]) {
    const button = page.locator(selector).first()
    if (await button.isVisible().catch(() => false)) {
      await button.click().catch(() => {})
      break
    }
  }
}

// ─── Step 3: fill the form ─────────────────────────────────────────────────────

async function fillEmail(page: Page, email: string) {
  const input = page.locator(SELECTORS.email).first()
  if (!(await input.isVisible().catch(() => false))) {
    log.warn('Email field not found; enter your email in the browser yourself')
    return
  }
  if ((await input.inputValue()) === '') await input.fill(email)
  log.info(`Entered ${email}`)
}

// ─── Step 4: upload the resume ─────────────────────────────────────────────────

/** Returns a problem to report, or null once the site has accepted the file. */
async function uploadResume(page: Page, resumePath: string): Promise<string | null> {
  if (!/\.pdf$/i.test(resumePath)) return 'Okta only accepts a PDF resume; upload it yourself'

  // "Upload PDF" is the default, but make sure the file input is the one showing.
  const pdfOption = page.locator(SELECTORS.resumePdfOption)
  if (await pdfOption.isVisible().catch(() => false)) await pdfOption.check().catch(() => {})

  const input = page.locator(SELECTORS.resumeFile)
  if ((await input.count()) === 0) return 'Resume upload field not found; upload it yourself'
  await input.setInputFiles(resumePath)

  // The site uploads the file as soon as it is chosen, then records its ID in a hidden field.
  const uploaded = await page
    .waitForFunction(
      selector => (document.querySelector(selector) as HTMLInputElement | null)?.value !== '',
      SELECTORS.resumeUploadedId,
      { timeout: RESUME_UPLOAD_TIMEOUT_MS },
    )
    .then(() => true, () => false)
  if (!uploaded) return 'The resume upload did not finish; check the Resume field in the browser'

  log.info('Uploaded resume')
  return null
}

// ─── Helpers ───────────────────────────────────────────────────────────────────

/** Waits for the page to finish loading after a navigation. */
async function settle(page: Page) {
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})
  await page.waitForTimeout(1_000)
}
