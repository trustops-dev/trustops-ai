/** Where a server component sends the user when the API rejects their token. */
export const expiredSessionPath = (returnTo: string): string =>
  `/auth/expire?next=${encodeURIComponent(returnTo)}`;
