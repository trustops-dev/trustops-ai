"use client";

import { useActionState, useState } from "react";
import {
  INITIAL_LOGIN_STATE,
  validateEmail,
  validatePassword,
  type LoginFieldErrors,
  type LoginState,
} from "./validation";

type LoginFormProps = {
  action: (previous: LoginState, formData: FormData) => Promise<LoginState>;
  next: string;
  /** Why the user is here, for example an ended session. */
  notice?: string;
};

/**
 * Email and password only: no registration and no "forgot password" link.
 * Validation runs on blur, clears the moment the user fixes a field, and the
 * server repeats it, so the form also works before the script loads.
 */
export const LoginForm = ({ action, next, notice }: LoginFormProps) => {
  const [state, formAction, isPending] = useActionState(action, INITIAL_LOGIN_STATE);
  const [touched, setTouched] = useState<LoginFieldErrors>({});

  const emailError = touched.email ?? state.fieldErrors?.email;
  const passwordError = touched.password ?? state.fieldErrors?.password;

  const checkOnBlur = (field: "email" | "password", value: string) => {
    const message = field === "email" ? validateEmail(value) : validatePassword(value);
    setTouched((current) => ({ ...current, [field]: message }));
  };

  const clearOnChange = (field: "email" | "password") => {
    setTouched((current) => ({ ...current, [field]: undefined }));
  };

  return (
    <form action={formAction} className="login-form" noValidate>
      <input type="hidden" name="next" value={next} />

      {notice ? (
        <p className="notice notice--info" role="status">
          {notice}
        </p>
      ) : null}

      {state.error ? (
        <p className="notice notice--error" role="alert">
          {state.error}
        </p>
      ) : null}

      <div className="field">
        <label htmlFor="login-email">Email</label>
        <input
          id="login-email"
          name="email"
          type="email"
          autoComplete="username"
          defaultValue={state.email}
          aria-invalid={emailError ? true : undefined}
          aria-describedby={emailError ? "login-email-error" : undefined}
          onBlur={(event) => checkOnBlur("email", event.currentTarget.value)}
          onChange={() => clearOnChange("email")}
        />
        {emailError ? (
          <p id="login-email-error" className="field__error">
            {emailError}
          </p>
        ) : null}
      </div>

      <div className="field">
        <label htmlFor="login-password">Password</label>
        <input
          id="login-password"
          name="password"
          type="password"
          autoComplete="current-password"
          aria-invalid={passwordError ? true : undefined}
          aria-describedby={passwordError ? "login-password-error" : undefined}
          onBlur={(event) => checkOnBlur("password", event.currentTarget.value)}
          onChange={() => clearOnChange("password")}
        />
        {passwordError ? (
          <p id="login-password-error" className="field__error">
            {passwordError}
          </p>
        ) : null}
      </div>

      <button type="submit" className="button button--primary" disabled={isPending}>
        {isPending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
};
