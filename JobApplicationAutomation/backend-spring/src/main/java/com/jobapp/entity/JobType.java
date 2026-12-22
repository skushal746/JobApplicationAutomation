package com.jobapp.entity;

/**
 * The applicant tracking system a job posting lives on.
 * Each value maps to one automation adapter that knows how to fill that site's
 * forms.
 */
public enum JobType {
    WORKDAY,
    DIGICERT,
    AKAMAI_ORACLECLOUD,
    /** Okta's own careers site (www.okta.com/company/careers), no hiring platform. */
    OKTA
}
