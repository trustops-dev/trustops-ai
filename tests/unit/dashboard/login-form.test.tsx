import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { LoginForm } from "../../../apps/dashboard/src/app/login/login-form";
import {
  validateCredentials,
  validateEmail,
  validatePassword,
  type LoginState,
} from "../../../apps/dashboard/src/app/login/validation";

const renderForm = (action = vi.fn(async (): Promise<LoginState> => ({ email: "", error: null }))) => {
  render(<LoginForm action={action} next="/traces" />);
  return action;
};

describe("LoginForm", () => {
  test("asks for an email and a password with visible labels, and nothing else", () => {
    renderForm();
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getAllByRole("textbox")).toHaveLength(1);
  });

  test("has no registration and no forgot-password link", () => {
    renderForm();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByText(/forgot|register|sign up|create account/i)).not.toBeInTheDocument();
  });

  test("lets the browser offer saved credentials", () => {
    renderForm();
    expect(screen.getByLabelText("Email")).toHaveAttribute("autocomplete", "username");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "current-password");
  });

  test("explains a blank email on blur and clears the message the moment the user types", () => {
    renderForm();
    const email = screen.getByLabelText("Email");
    fireEvent.blur(email);
    expect(screen.getByText("Enter your email address.")).toBeVisible();
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveAccessibleDescription("Enter your email address.");

    fireEvent.change(email, { target: { value: "a@b.co" } });
    expect(screen.queryByText("Enter your email address.")).not.toBeInTheDocument();
    expect(email).not.toHaveAttribute("aria-invalid");
  });

  test("explains a malformed email with an example, not blame", () => {
    renderForm();
    const email = screen.getByLabelText("Email");
    fireEvent.change(email, { target: { value: "not-an-email" } });
    fireEvent.blur(email);
    expect(screen.getByText("Enter an email address like name@company.com.")).toBeVisible();
  });

  test("explains a blank password on blur", () => {
    renderForm();
    fireEvent.blur(screen.getByLabelText("Password"));
    expect(screen.getByText("Enter your password.")).toBeVisible();
  });

  test("keeps the destination in a hidden field so sign-in returns the user to it", () => {
    const { container } = render(<LoginForm action={vi.fn()} next="/traces?application=enterprise-rag" />);
    expect(container.querySelector('input[name="next"]')).toHaveValue("/traces?application=enterprise-rag");
  });

  test("shows an ended-session notice politely, without an alert role", () => {
    render(<LoginForm action={vi.fn()} next="/traces" notice="Your session has ended. Sign in again to continue." />);
    expect(screen.getByRole("status")).toHaveTextContent("Your session has ended. Sign in again to continue.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("credential validation", () => {
  test("accepts a normal email and any non-empty password", () => {
    expect(validateCredentials("engineer@trustops.test", "x")).toBeUndefined();
  });

  test("reports each blank field separately", () => {
    expect(validateCredentials("", "")).toEqual({ email: "Enter your email address.", password: "Enter your password." });
    expect(validateEmail("  ")).toBe("Enter your email address.");
    expect(validatePassword("")).toBe("Enter your password.");
  });

  test("does not trim a password, so leading and trailing spaces remain part of it", () => {
    expect(validatePassword(" ")).toBeUndefined();
  });
});
