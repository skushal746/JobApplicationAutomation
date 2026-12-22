// Mirrors the backend's JobType and JobEntryStatus enums.
export type JobType = 'WORKDAY' | 'DIGICERT' | 'AKAMAI_ORACLECLOUD' | 'OKTA'
export type JobEntryStatus = 'PENDING' | 'IN_PROGRESS' | 'NEEDS_REVIEW' | 'SUBMITTED' | 'FAILED'

export interface JobEntry {
  id: number
  userId: number
  url: string
  jobType: JobType
  status: JobEntryStatus
  createdAt: string
  updatedAt: string | null
}

export type WorkerState = 'IDLE' | 'RUNNING' | 'STOPPED'

export interface WorkerStatus {
  runRequested: boolean
  runRequestedAt: string | null
  state: WorkerState | null
  lastSeenAt: string | null
  online: boolean
}

export interface ApplicantProfile {
  /** Email used to sign in to the employer's candidate site. */
  email: string
  /** Absolute path to the resume file to upload. */
  resumePath?: string
  /** Visible form label → value. Labels must match the site's wording exactly. */
  fields: Record<string, string>
}
