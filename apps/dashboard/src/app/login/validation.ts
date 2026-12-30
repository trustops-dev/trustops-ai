/** Sign-in form validation, shared by the browser (blur-first) and the server action. */

export type LoginFieldErrors = {
  email?: string;
  password?: string;
};

export type LoginState = {
  email: string;
  /** Form-level error from the server, for example rejected credentials. */
  error: string | null;
  fieldErrors?: LoginFieldErrors;
};

export const INITIAL_LOGIN_STATE: LoginState = { email: "", error: null };

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const validateEmail = (email: string): string | undefined => {
  if (!email.trim()) return "Enter your email address.";
  if (!EMAIL_PATTERN.test(email.trim())) return "Enter an email address like name@company.com.";
  return undefined;
};

export const validatePassword = (password: string): string | undefined =>
  password.length === 0 ? "Enter your password." : undefined;

/** Returns undefined when both fields are acceptable. */
export const validateCredentials = (email: string, password: string): LoginFieldErrors | undefined => {
  const errors: LoginFieldErrors = {};
  const emailError = validateEmail(email);
  const passwordError = validatePassword(password);
  if (emailError) errors.email = emailError;
  if (passwordError) errors.password = passwordError;
  return Object.keys(errors).length > 0 ? errors : undefined;
};
