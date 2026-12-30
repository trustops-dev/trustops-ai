/** Typed failures so screens can show an explicit state instead of a broken page. */

/** The API rejected the token (401). The user must sign in again. */
export class SessionExpiredError extends Error {
  constructor() {
    super("The session is no longer valid.");
    this.name = "SessionExpiredError";
  }
}

/** The API refused the request for this account (403). */
export class AccessDeniedError extends Error {
  constructor() {
    super("This account cannot open this resource.");
    this.name = "AccessDeniedError";
  }
}

/** The requested resource does not exist (404). */
export class NotFoundError extends Error {
  constructor(resource: string) {
    super(`${resource} was not found.`);
    this.name = "NotFoundError";
  }
}

/** The API could not be reached, timed out, or answered with a server error. */
export class ApiUnavailableError extends Error {
  readonly status: number | null;
  constructor(status: number | null = null) {
    super(status ? `The API answered with status ${status}.` : "The API could not be reached.");
    this.name = "ApiUnavailableError";
    this.status = status;
  }
}

/** The API answered, but the body is not a shape the dashboard can read. */
export class MalformedResponseError extends Error {
  constructor(what: string) {
    super(`The API returned ${what} that could not be read.`);
    this.name = "MalformedResponseError";
  }
}
