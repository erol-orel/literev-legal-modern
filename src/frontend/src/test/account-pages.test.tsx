import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { safeNext } from "@/api/auth";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { AccountPage } from "@/pages/account-page";
import { ConfirmEmailPage } from "@/pages/confirm-email-page";
import { LoginPage } from "@/pages/login-page";
import { PasswordResetKeyPage } from "@/pages/password-reset-key-page";
import { PasswordResetPage } from "@/pages/password-reset-page";
import { SignupPage } from "@/pages/signup-page";
import { fetchBody, fetchCalls, mockFetch, type MockReply } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/accounts/",
}));

const BASE = "/_allauth/browser/v1/";

type Reply = MockReply | ((init: RequestInit | undefined) => MockReply);

/**
 * allauth's API, answered from `METHOD path` keys (paths after the base).
 * A list answers in turn, then repeats its last reply.
 */
function allauth(replies: Record<string, Reply | Reply[]>) {
  const queues = new Map(
    Object.entries(replies).map(([key, value]) => [
      key,
      Array.isArray(value) ? [...value] : [value],
    ]),
  );
  return mockFetch((url, init) => {
    const key = `${init?.method ?? "GET"} ${url.replace(BASE, "")}`;
    const queue = queues.get(key);
    if (!queue || queue.length === 0) {
      return { status: 599, body: { detail: `Unexpected ${key}` } };
    }
    const reply = queue.length > 1 ? queue.shift()! : queue[0]!;
    return typeof reply === "function" ? reply(init) : reply;
  });
}

const ok = (data?: unknown, meta?: unknown): MockReply => ({
  status: 200,
  body: { status: 200, data, meta },
});

const refused = (
  status: number,
  errors: { message: string; code: string; param?: string }[],
): MockReply => ({ status, body: { status, errors } });

const flows = (
  status: number,
  list: { id: string; is_pending?: boolean }[],
  isAuthenticated: boolean,
): MockReply => ({
  status,
  body: { status, data: { flows: list }, meta: { is_authenticated: isAuthenticated } },
});

const USER = {
  id: 7,
  display: "avocate",
  email: "avocate@example.ch",
  username: "avocate",
  has_usable_password: true,
};

function headersOf(fn: ReturnType<typeof mockFetch>, index: number) {
  return fn.mock.calls[index]?.[1]?.headers as Record<string, string>;
}

function renderPage(page: ReactElement, entry: string, path?: string) {
  return render(
    <ThemeProvider>
      <TestProviders initialEntry={entry} path={path}>
        {page}
      </TestProviders>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: false, email: "" },
    auth: { signupOpen: true },
  });
  vi.mocked(assignLocation).mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("safeNext", () => {
  it.each([
    ["/dossiers/12/", "/dossiers/12/"],
    ["/project/3/selection/4/?page=2#top", "/project/3/selection/4/?page=2#top"],
    ["/admin/", "/admin/"],
    [null, "/dossiers/"],
    ["", "/dossiers/"],
    ["https://evil.example/", "/dossiers/"],
    ["//evil.example/", "/dossiers/"],
    ["/\\evil.example/", "/dossiers/"],
    ["/\t/evil.example/", "/dossiers/"],
    ["javascript:alert(1)", "/dossiers/"],
    ["/accounts/login/?next=/dossiers/", "/dossiers/"],
  ])("keeps %j on this site: %j", (next, expected) => {
    expect(safeNext(next)).toBe(expected);
  });
});

describe("LoginPage", () => {
  it("signs in with a username and opens the page asked for", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "POST auth/login": ok({ user: USER }, { is_authenticated: true }),
    });
    renderPage(<LoginPage />, "/accounts/login/?next=%2Fdossiers%2F12%2F");

    await user.type(screen.getByLabelText("E-mail ou nom d’utilisateur"), "avocate");
    await user.type(screen.getByLabelText("Mot de passe"), "secret-pass");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    await waitFor(() =>
      expect(assignLocation).toHaveBeenCalledWith("/dossiers/12/"),
    );
    expect(fetchCalls(fetchMock)).toEqual([`POST ${BASE}auth/login`]);
    expect(fetchBody(fetchMock, 0)).toEqual({
      username: "avocate",
      password: "secret-pass",
    });
  });

  it("shows why a sign-in failed and stays on the page", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "POST auth/login": refused(400, [
        {
          message: "The email address and/or password you specified are not correct.",
          code: "email_password_mismatch",
          param: "password",
        },
      ]),
    });
    renderPage(<LoginPage />, "/accounts/login/");

    await user.type(screen.getByLabelText("E-mail ou nom d’utilisateur"), "avocate@example.ch");
    await user.type(screen.getByLabelText("Mot de passe"), "wrong");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(
      await screen.findByText(
        "The email address and/or password you specified are not correct.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe")).toHaveAttribute("aria-invalid", "true");
    expect(fetchBody(fetchMock, 0)).toEqual({
      email: "avocate@example.ch",
      password: "wrong",
    });
    expect(assignLocation).not.toHaveBeenCalled();
  });

  it("asks for the authenticator code of an account with two-factor authentication", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "POST auth/login": flows(
        401,
        [{ id: "login" }, { id: "mfa_authenticate", is_pending: true }],
        false,
      ),
      "POST auth/2fa/authenticate": [
        refused(400, [{ message: "Incorrect code.", code: "incorrect_code", param: "code" }]),
        ok({ user: USER }, { is_authenticated: true }),
      ],
    });
    renderPage(<LoginPage />, "/accounts/login/?next=https%3A%2F%2Fevil.example%2F");

    await user.type(screen.getByLabelText("E-mail ou nom d’utilisateur"), "avocate");
    await user.type(screen.getByLabelText("Mot de passe"), "secret-pass");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(
      await screen.findByRole("heading", { name: "Authentification à deux facteurs" }),
    ).toBeInTheDocument();
    const code = screen.getByLabelText("Code d’authentification");
    await user.type(code, "000 000");
    await user.click(screen.getByRole("button", { name: "Vérifier et se connecter" }));
    expect(await screen.findByText("Incorrect code.")).toBeInTheDocument();
    expect(assignLocation).not.toHaveBeenCalled();

    await user.clear(code);
    await user.type(code, "123 456");
    await user.click(screen.getByRole("button", { name: "Vérifier et se connecter" }));

    // `next` pointed at another site: the dossier list opens instead.
    await waitFor(() => expect(assignLocation).toHaveBeenCalledWith("/dossiers/"));
    expect(fetchBody(fetchMock, 2)).toEqual({ code: "123456" });
  });

  it("says when the e-mail address must be confirmed first", async () => {
    const user = userEvent.setup();
    allauth({
      "POST auth/login": flows(
        401,
        [{ id: "login" }, { id: "verify_email", is_pending: true }],
        false,
      ),
    });
    renderPage(<LoginPage />, "/accounts/login/");

    await user.type(screen.getByLabelText("E-mail ou nom d’utilisateur"), "avocate");
    await user.type(screen.getByLabelText("Mot de passe"), "secret-pass");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(
      await screen.findByRole("heading", { name: "Confirmez votre adresse e-mail" }),
    ).toBeInTheDocument();
  });

  it("sends a signed-in visitor straight on", () => {
    __setAppContextForTests({ user: { isAuthenticated: true, email: "a@b.ch" } });
    renderPage(<LoginPage />, "/accounts/login/?next=%2Fcoverage%2F");
    expect(assignLocation).toHaveBeenCalledWith("/coverage/");
  });

  it("links to sign-up only while it is open", () => {
    const { unmount } = renderPage(<LoginPage />, "/accounts/login/");
    expect(screen.getByRole("link", { name: "Créer un compte" })).toHaveAttribute(
      "href",
      "/accounts/signup/",
    );
    expect(screen.getByRole("link", { name: "Mot de passe oublié ?" })).toHaveAttribute(
      "href",
      "/accounts/password/reset/",
    );
    unmount();

    __setAppContextForTests({ auth: { signupOpen: false } });
    renderPage(<LoginPage />, "/accounts/login/");
    expect(screen.queryByRole("link", { name: "Créer un compte" })).toBeNull();
  });
});

describe("SignupPage", () => {
  async function fillIn(user: ReturnType<typeof userEvent.setup>, confirm: string) {
    await user.type(screen.getByLabelText("E-mail"), "new@example.ch");
    await user.type(screen.getByLabelText("Nom d’utilisateur"), "newlawyer");
    await user.type(screen.getByLabelText("Mot de passe"), "Xx-123456789!");
    await user.type(screen.getByLabelText("Mot de passe (confirmation)"), confirm);
    await user.type(screen.getByLabelText("Code d’inscription"), "wrong-code");
  }

  it("says sign-up is closed when the deployment has no sign-up code", () => {
    __setAppContextForTests({ auth: { signupOpen: false } });
    renderPage(<SignupPage />, "/accounts/signup/");
    expect(
      screen.getByRole("heading", { name: "Les inscriptions sont fermées" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Code d’inscription")).toBeNull();
  });

  it("checks the two passwords, then the code, then creates the account", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "POST auth/signup": [
        refused(400, [
          { message: "This sign-up code is not valid.", code: "invalid", param: "secret_code" },
        ]),
        ok({ user: USER }, { is_authenticated: true }),
      ],
    });
    renderPage(<SignupPage />, "/accounts/signup/");

    await fillIn(user, "something-else");
    await user.click(screen.getByRole("button", { name: "Créer le compte" }));
    expect(screen.getByText("Les deux mots de passe ne correspondent pas.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();

    await user.clear(screen.getByLabelText("Mot de passe (confirmation)"));
    await user.type(screen.getByLabelText("Mot de passe (confirmation)"), "Xx-123456789!");
    await user.click(screen.getByRole("button", { name: "Créer le compte" }));
    expect(
      await screen.findByText("This sign-up code is not valid."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Code d’inscription")).toHaveAttribute("aria-invalid", "true");
    expect(fetchBody(fetchMock, 0)).toEqual({
      email: "new@example.ch",
      username: "newlawyer",
      password: "Xx-123456789!",
      secret_code: "wrong-code",
    });

    await user.click(screen.getByRole("button", { name: "Créer le compte" }));
    await waitFor(() => expect(assignLocation).toHaveBeenCalledWith("/dossiers/"));
  });

  it("asks to confirm the e-mail address when the deployment requires it", async () => {
    const user = userEvent.setup();
    allauth({
      "POST auth/signup": flows(
        401,
        [{ id: "verify_email", is_pending: true }],
        false,
      ),
    });
    renderPage(<SignupPage />, "/accounts/signup/");
    await fillIn(user, "Xx-123456789!");
    await user.click(screen.getByRole("button", { name: "Créer le compte" }));
    expect(
      await screen.findByRole("heading", { name: "Confirmez votre adresse e-mail" }),
    ).toBeInTheDocument();
    expect(screen.getByText("new@example.ch")).toBeInTheDocument();
    expect(assignLocation).not.toHaveBeenCalled();
  });
});

describe("Password reset", () => {
  it("e-mails a reset link", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({ "POST auth/password/request": ok() });
    renderPage(<PasswordResetPage />, "/accounts/password/reset/");

    await user.type(screen.getByLabelText("E-mail"), "avocate@example.ch ");
    await user.click(screen.getByRole("button", { name: "Envoyer le lien" }));

    expect(
      await screen.findByRole("heading", { name: "Consultez vos e-mails" }),
    ).toBeInTheDocument();
    expect(fetchBody(fetchMock, 0)).toEqual({ email: "avocate@example.ch" });
  });

  it("says when a reset link no longer works", async () => {
    allauth({
      "GET auth/password/reset": refused(400, [
        { message: "The password reset token was invalid.", code: "invalid_password_reset", param: "key" },
      ]),
    });
    renderPage(
      <PasswordResetKeyPage />,
      "/accounts/password/reset/key/6-abc-def/",
      "/accounts/password/reset/key/:key",
    );
    expect(
      await screen.findByRole("heading", { name: "Ce lien a expiré" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Envoyer un nouveau lien" })).toHaveAttribute(
      "href",
      "/accounts/password/reset/",
    );
  });

  it("sets a new password from the link", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "GET auth/password/reset": ok({ user: USER }),
      "POST auth/password/reset": [
        refused(400, [
          { message: "This password is too common.", code: "password_too_common", param: "password" },
        ]),
        flows(401, [{ id: "login" }], false),
      ],
    });
    renderPage(
      <PasswordResetKeyPage />,
      "/accounts/password/reset/key/6-abc-def/",
      "/accounts/password/reset/key/:key",
    );

    expect(await screen.findByText("avocate@example.ch")).toBeInTheDocument();
    expect(headersOf(fetchMock, 0)["X-Password-Reset-Key"]).toBe("6-abc-def");
    await user.type(screen.getByLabelText("Nouveau mot de passe"), "password");
    await user.type(screen.getByLabelText("Nouveau mot de passe (confirmation)"), "password");
    await user.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(await screen.findByText("This password is too common.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(
      await screen.findByRole("heading", { name: "Votre mot de passe a été modifié" }),
    ).toBeInTheDocument();
    expect(fetchBody(fetchMock, 2)).toEqual({ key: "6-abc-def", password: "password" });
  });
});

describe("ConfirmEmailPage", () => {
  it("confirms the address of the link with a click", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "GET auth/email/verify": ok({ email: "avocate@example.ch", user: USER }),
      "POST auth/email/verify": flows(401, [{ id: "login" }], false),
    });
    renderPage(
      <ConfirmEmailPage />,
      "/accounts/confirm-email/Ng%3A1xaofj%3AgHSx/",
      "/accounts/confirm-email/:key",
    );

    expect(await screen.findByText("avocate@example.ch")).toBeInTheDocument();
    expect(headersOf(fetchMock, 0)["X-Email-Verification-Key"]).toBe(
      "Ng:1xaofj:gHSx",
    );
    await user.click(screen.getByRole("button", { name: "Confirmer" }));
    expect(
      await screen.findByRole("heading", { name: "Adresse e-mail confirmée" }),
    ).toBeInTheDocument();
    expect(fetchBody(fetchMock, 1)).toEqual({ key: "Ng:1xaofj:gHSx" });
    expect(screen.getByRole("link", { name: "Se connecter" })).toHaveAttribute(
      "href",
      "/accounts/login/",
    );
  });

  it("says when the link is invalid", async () => {
    allauth({
      "GET auth/email/verify": refused(400, [
        { message: "Invalid or expired key.", code: "invalid_or_expired_key", param: "key" },
      ]),
    });
    renderPage(
      <ConfirmEmailPage />,
      "/accounts/confirm-email/bad/",
      "/accounts/confirm-email/:key",
    );
    expect(
      await screen.findByRole("heading", { name: "Ce lien a expiré" }),
    ).toBeInTheDocument();
  });
});

describe("AccountPage", () => {
  const EMAILS = [
    { email: "avocate@example.ch", verified: true, primary: true },
    { email: "old@example.ch", verified: false, primary: false },
  ];
  const TOTP_ON = [
    { type: "totp", created_at: 1796711124, last_used_at: null },
    {
      type: "recovery_codes",
      created_at: 1796711124,
      last_used_at: null,
      total_code_count: 10,
      unused_code_count: 10,
    },
  ];
  const CODES = { total_code_count: 10, unused_code_count: 10, unused_codes: ["48697142", "43406701"] };
  const signedIn = { is_authenticated: true };

  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "avocate@example.ch" },
    });
  });

  it("lists the e-mail addresses and the two-factor state", async () => {
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok([]),
    });
    renderPage(<AccountPage />, "/accounts/");

    const email = await screen.findByRole("region", { name: "Adresses e-mail" });
    const rows = await within(email).findAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("Principale")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Non confirmée")).toBeInTheDocument();
    expect(
      within(rows[1]!).getByRole("button", { name: "Renvoyer le lien" }),
    ).toBeInTheDocument();
    const twoFactor = screen.getByRole("region", { name: /Authentification à deux facteurs/ });
    expect(await within(twoFactor).findByText("Désactivée")).toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe actuel")).toBeInTheDocument();
  });

  it("sets up the authenticator app, asking for the password again", async () => {
    const user = userEvent.setup();
    const reauth = flows(
      401,
      [{ id: "reauthenticate" }, { id: "reauthenticate_by_code" }],
      true,
    );
    const fetchMock = allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": [ok([]), ok(TOTP_ON)],
      "GET account/authenticators/totp": {
        status: 404,
        body: {
          status: 404,
          meta: {
            secret: "XR4N7CND3YHBRONRHGGDOHFEMSGOCE2A", // gitleaks:allow (a test TOTP seed)
            totp_url:
              "otpauth://totp/avocate%40example.ch?secret=XR4N7CND3YHBRONRHGGDOHFEMSGOCE2A&issuer=LiteRev%20Legal",
          },
        },
      },
      "POST account/authenticators/totp": [reauth, ok({ type: "totp" })],
      "POST auth/reauthenticate": [
        refused(400, [{ message: "Incorrect password.", code: "incorrect_password", param: "password" }]),
        ok({ user: USER }, signedIn),
      ],
      "GET account/authenticators/recovery-codes": ok(CODES),
    });
    renderPage(<AccountPage />, "/accounts/");

    await user.click(
      await screen.findByRole("button", { name: "Configurer l’authentification à deux facteurs" }),
    );
    expect(
      await screen.findByRole("img", { name: /Code QR pour ajouter LiteRev Legal à une application d’authentification/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("XR4N 7CND 3YHB RONR HGGD OHFE MSGO CE2A")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Code à 6 chiffres"), "123456");
    await user.click(screen.getByRole("button", { name: "Activer" }));

    const dialog = await screen.findByRole("dialog", { name: "Confirmez votre identité" });
    await user.type(within(dialog).getByLabelText("Mot de passe"), "wrong");
    await user.click(within(dialog).getByRole("button", { name: "Confirmer" }));
    expect(await within(dialog).findByText("Incorrect password.")).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText("Mot de passe"));
    await user.type(within(dialog).getByLabelText("Mot de passe"), "secret-pass");
    await user.click(within(dialog).getByRole("button", { name: "Confirmer" }));

    expect(
      await screen.findByText("Enregistrez vos codes de récupération"),
    ).toBeInTheDocument();
    const codes = screen.getByRole("list", { name: "Codes de récupération" });
    expect(within(codes).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "48697142",
      "43406701",
    ]);
    expect(await screen.findByText("Activée")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();

    const calls = fetchCalls(fetchMock);
    const activations = calls.filter(
      (call) => call === `POST ${BASE}account/authenticators/totp`,
    );
    // Refused for want of a recent password, then retried after it.
    expect(activations).toHaveLength(2);
    expect(calls.indexOf(`POST ${BASE}auth/reauthenticate`)).toBeLessThan(
      calls.lastIndexOf(`POST ${BASE}account/authenticators/totp`),
    );
  });

  it("explains why two-factor cannot be set up before the address is confirmed", async () => {
    const user = userEvent.setup();
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok([]),
      "GET account/authenticators/totp": refused(409, [
        {
          message:
            "You cannot activate two-factor authentication until you have verified your email address.",
          code: "unverified_email",
        },
      ]),
    });
    renderPage(<AccountPage />, "/accounts/");
    await user.click(
      await screen.findByRole("button", { name: "Configurer l’authentification à deux facteurs" }),
    );
    expect(
      await screen.findByText(
        "You cannot activate two-factor authentication until you have verified your email address.",
      ),
    ).toBeInTheDocument();
  });

  it("does nothing when the password prompt is closed", async () => {
    const user = userEvent.setup();
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok(TOTP_ON),
      "DELETE account/authenticators/totp": flows(401, [{ id: "reauthenticate" }], true),
    });
    renderPage(<AccountPage />, "/accounts/");

    await user.click(await screen.findByRole("button", { name: "Désactiver" }));
    const confirm = await screen.findByRole("dialog", {
      name: "Désactiver l’authentification à deux facteurs ?",
    });
    await user.click(within(confirm).getByRole("button", { name: "Désactiver" }));
    const prompt = await screen.findByRole("dialog", { name: "Confirmez votre identité" });
    await user.click(within(prompt).getByRole("button", { name: "Annuler" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("Activée")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("changes the password", async () => {
    const user = userEvent.setup();
    const fetchMock = allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok([]),
      "POST account/password/change": [
        refused(400, [
          { message: "Please type your current password.", code: "enter_current_password", param: "current_password" },
        ]),
        ok({ user: USER }, signedIn),
      ],
    });
    renderPage(<AccountPage />, "/accounts/");

    await user.type(await screen.findByLabelText("Mot de passe actuel"), "wrong");
    await user.type(screen.getByLabelText("Nouveau mot de passe"), "Yy-123456789!");
    await user.type(screen.getByLabelText("Nouveau mot de passe (confirmation)"), "Yy-123456789!");
    await user.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(
      await screen.findByText("Please type your current password."),
    ).toBeInTheDocument();

    await user.clear(screen.getByLabelText("Mot de passe actuel"));
    await user.type(screen.getByLabelText("Mot de passe actuel"), "Xx-123456789!");
    await user.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(await screen.findByText("Mot de passe modifié")).toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe actuel")).toHaveValue("");
    expect(
      fetchBody(fetchMock, fetchMock.mock.calls.length - 1),
    ).toEqual({ current_password: "Xx-123456789!", new_password: "Yy-123456789!" });
  });

  it("adds an address and shows why one cannot be added", async () => {
    const user = userEvent.setup();
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok([]),
      "POST account/email": [
        refused(400, [
          {
            message: "You cannot add an email address to an account protected by two-factor authentication.",
            code: "add_email_blocked",
            param: "email",
          },
        ]),
        ok([...EMAILS, { email: "new@example.ch", verified: false, primary: false }]),
      ],
    });
    renderPage(<AccountPage />, "/accounts/");

    const field = await screen.findByLabelText("Ajouter une adresse");
    await user.type(field, "new@example.ch");
    await user.click(screen.getByRole("button", { name: "Ajouter" }));
    expect(
      await screen.findByText(
        "You cannot add an email address to an account protected by two-factor authentication.",
      ),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ajouter" }));
    expect(await screen.findByText("new@example.ch")).toBeInTheDocument();
    expect(field).toHaveValue("");
  });

  it("says why two-factor cannot be set up while an address is unconfirmed", async () => {
    const user = userEvent.setup();
    const message =
      "You cannot activate two-factor authentication until you have verified your email address.";
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok(EMAILS),
      "GET account/authenticators": ok([]),
      "GET account/authenticators/totp": refused(409, [
        { message, code: "unverified_email" },
      ]),
    });
    renderPage(<AccountPage />, "/accounts/");

    await user.click(
      await screen.findByRole("button", { name: "Configurer l’authentification à deux facteurs" }),
    );
    const twoFactor = screen.getByRole("region", { name: /Authentification à deux facteurs/ });
    expect(await within(twoFactor).findByText(message)).toBeInTheDocument();
    expect(within(twoFactor).queryByLabelText("Code à 6 chiffres")).not.toBeInTheDocument();
  });

  it("says when the account has no address yet", async () => {
    allauth({
      "GET auth/session": ok({ user: USER, methods: [] }, signedIn),
      "GET account/email": ok([]),
      "GET account/authenticators": ok([]),
    });
    renderPage(<AccountPage />, "/accounts/");

    const email = await screen.findByRole("region", { name: "Adresses e-mail" });
    expect(
      await within(email).findByText(/Aucune adresse sur ce compte pour l’instant\. Ajoutez-en une ci-dessous, puis ouvrez le lien envoyé pour la confirmer\./),
    ).toBeInTheDocument();
    expect(within(email).queryByRole("list")).not.toBeInTheDocument();
  });

  it("sends a signed-out visitor to the sign-in page", async () => {
    allauth({
      "GET auth/session": flows(401, [{ id: "login" }], false),
      "GET account/email": flows(401, [{ id: "login" }], false),
      "GET account/authenticators": flows(401, [{ id: "login" }], false),
    });
    renderPage(<AccountPage />, "/accounts/");
    await waitFor(() =>
      expect(assignLocation).toHaveBeenCalledWith(
        "/accounts/login/?next=%2Faccounts%2F",
      ),
    );
  });
});
